import os
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import and_, desc, or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_active_user
from app.api.routes.uploads import (
    check_document_access,
    safe_resolve_private_file,
    safely_remove_private_file,
    store_validated_upload,
)
from app.database.session import get_db
from app.models.models import Property, PropertyDocument, Seller, User
from app.schemas.schemas import PropertyDocumentResponse
from app.services.services import log_activity

router = APIRouter(prefix="/api/documents", tags=["Documents"])


def _require_document_role(current_user: User) -> None:
    """Restrict document endpoints strictly to Admin and Agent roles."""
    if getattr(current_user, "role", "") not in ("Admin", "Agent"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Private documents are restricted to administrators and assigned advisors",
        )


def delete_entity_documents(db: Session, entity_type: str, entity_id: str) -> List[str]:
    """Delete DB document rows for an entity and return their storage keys for post-commit file cleanup."""
    docs = (
        db.query(PropertyDocument)
        .filter(PropertyDocument.entity_type == entity_type, PropertyDocument.entity_id == entity_id)
        .all()
    )
    keys = [d.name for d in docs if d.name]
    for doc in docs:
        db.delete(doc)
    return keys


@router.get("", response_model=List[PropertyDocumentResponse])
def list_documents(
    entity_type: Optional[str] = Query(None),
    entity_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """List private documents visible to the current Admin or assigned Agent."""
    _require_document_role(current_user)

    if entity_type and entity_type not in ("Property", "Seller"):
        raise HTTPException(status_code=400, detail="entity_type must be 'Property' or 'Seller'")

    if entity_type and entity_id:
        check_document_access(db, entity_type, entity_id, current_user, not_found_on_missing=True)

    query = db.query(PropertyDocument)
    if entity_type:
        query = query.filter(PropertyDocument.entity_type == entity_type)
    if entity_id:
        query = query.filter(PropertyDocument.entity_id == entity_id)

    if current_user.role != "Admin":
        assigned_prop_ids = select(Property.id).where(Property.assigned_agent_id == current_user.id)
        assigned_seller_ids = select(Seller.id).where(Seller.assigned_agent_id == current_user.id)
        query = query.filter(
            or_(
                and_(PropertyDocument.entity_type == "Property", PropertyDocument.entity_id.in_(assigned_prop_ids)),
                and_(PropertyDocument.entity_type == "Seller", PropertyDocument.entity_id.in_(assigned_seller_ids)),
            )
        )

    return query.order_by(desc(PropertyDocument.uploaded_at)).all()


@router.post("", response_model=PropertyDocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_entity_document(
    entity_type: str = Form(...),
    entity_id: str = Form(...),
    doc_type: str = Form("Other"),
    display_name: Optional[str] = Form(None),
    notes: Optional[str] = Form(None),
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Upload a validated private document and persist its metadata in the database."""
    try:
        check_document_access(db, entity_type, entity_id, current_user, not_found_on_missing=True)
    except HTTPException:
        try:
            file.file.close()
        except Exception:
            pass
        raise

    stored = store_validated_upload(
        file=file,
        private=True,
        owner_id=current_user.id,
        display_name=display_name or file.filename or "document",
        allow_video=False,
    )

    doc = PropertyDocument(
        id=str(uuid.uuid4()),
        entity_type=entity_type,
        entity_id=entity_id,
        name=stored["storage_key"],
        doc_type=(doc_type or "Other").strip()[:50] or "Other",
        file_size=stored["size"],
        notes=notes.strip() if notes and notes.strip() else None,
    )

    try:
        db.add(doc)
        db.flush()
        log_activity(
            db,
            entity_type,
            entity_id,
            "Document Added",
            f"Attached document {doc.display_name} ({doc.doc_type})",
            current_user.id,
        )
        db.commit()
        db.refresh(doc)
        return doc
    except Exception:
        db.rollback()
        safely_remove_private_file(db, stored["storage_key"])
        raise


@router.get("/{doc_id}/download")
def download_document(
    doc_id: str,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Download a private document file after verifying entity assignment."""
    _require_document_role(current_user)

    doc = db.query(PropertyDocument).filter(PropertyDocument.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    check_document_access(db, doc.entity_type, doc.entity_id, current_user)

    canonical_path = safe_resolve_private_file(doc.name)
    if not os.path.isfile(canonical_path):
        raise HTTPException(status_code=404, detail="Document file not found on storage")

    return FileResponse(
        canonical_path,
        filename=doc.display_name,
        headers={"Cache-Control": "private, no-cache, no-store, must-revalidate"},
    )


@router.delete("/{doc_id}", response_model=dict)
def delete_document(
    doc_id: str,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Delete a private document record and safely remove its stored file if unreferenced."""
    _require_document_role(current_user)

    doc = db.query(PropertyDocument).filter(PropertyDocument.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    check_document_access(db, doc.entity_type, doc.entity_id, current_user)

    storage_key = doc.name
    display_label = doc.display_name
    entity_type = doc.entity_type
    entity_id = doc.entity_id

    db.delete(doc)
    log_activity(
        db,
        entity_type,
        entity_id,
        "Document Deleted",
        f"Removed document {display_label}",
        current_user.id,
    )
    db.commit()

    file_deleted = safely_remove_private_file(db, storage_key)
    return {"detail": "Document deleted successfully", "id": doc_id, "file_deleted": file_deleted}
