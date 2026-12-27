import os
import re
import uuid
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_active_user, get_current_user_optional
from app.core.config import settings
from app.database.session import get_db
from app.models.models import (
    Property,
    PropertyDocument,
    PropertyImage,
    PropertyPublication,
    PropertySubmission,
    Seller,
    SubmissionMedia,
    User,
)

router = APIRouter(prefix="/api/uploads", tags=["Uploads"])

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".pdf", ".docx", ".doc", ".mp4", ".mov", ".webm"}
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm"}
ALLOWED_DOCUMENT_EXTENSIONS = ALLOWED_EXTENSIONS - ALLOWED_VIDEO_EXTENSIONS
ALLOWED_MIME = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "video/mp4",
    "video/quicktime",
    "video/webm",
}
EXTENSION_TO_MIME = {
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".png": {"image/png"},
    ".webp": {"image/webp"},
    ".pdf": {"application/pdf"},
    ".doc": {"application/msword"},
    ".docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    ".mp4": {"video/mp4"},
    ".mov": {"video/quicktime", "video/mp4"},
    ".webm": {"video/webm"},
}

SAFE_FILENAME_PATTERN = re.compile(r"^[a-zA-Z0-9_\-\.]+$")


def ensure_upload_dirs() -> tuple[str, str]:
    """
    Explicit storage directory initialization.
    Validates that public and private directories exist, are absolute,
    and do not overlap.
    """
    public_dir = os.path.realpath(os.path.abspath(settings.PUBLIC_UPLOAD_DIR))
    private_dir = os.path.realpath(os.path.abspath(settings.PRIVATE_UPLOAD_DIR))

    if public_dir == private_dir:
        raise ValueError("PUBLIC_UPLOAD_DIR and PRIVATE_UPLOAD_DIR cannot be the same directory")
    if public_dir.startswith(private_dir + os.sep) or private_dir.startswith(public_dir + os.sep):
        raise ValueError("PUBLIC_UPLOAD_DIR and PRIVATE_UPLOAD_DIR cannot overlap")

    os.makedirs(public_dir, exist_ok=True)
    os.makedirs(private_dir, exist_ok=True)
    return public_dir, private_dir


def _sanitize_document_stem(raw_name: Optional[str]) -> str:
    """Create a safe ASCII filename stem matching SAFE_FILENAME_PATTERN."""
    base = os.path.splitext(os.path.basename((raw_name or "").strip()))[0]
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", base).strip("_-")
    return cleaned[:60]


def store_validated_upload(
    file: UploadFile,
    private: bool,
    owner_id: str,
    display_name: Optional[str] = None,
    allow_video: bool = True,
) -> dict:
    """
    Validate extension, bounded streaming size, and server-side magic MIME type,
    then write the upload to the segregated public or private storage directory.
    """
    public_dir, private_dir = ensure_upload_dirs()
    upload_dir = private_dir if private else public_dir

    raw_filename = file.filename or ""
    ext = os.path.splitext(raw_filename)[1].lower()
    allowed_exts = ALLOWED_EXTENSIONS if allow_video else ALLOWED_DOCUMENT_EXTENSIONS
    is_video = ext in ALLOWED_VIDEO_EXTENSIONS

    if is_video and (private or not allow_video):
        try:
            file.file.close()
        except Exception:
            pass
        raise HTTPException(status_code=400, detail="Videos cannot be uploaded as private documents")

    if ext not in allowed_exts:
        try:
            file.file.close()
        except Exception:
            pass
        raise HTTPException(status_code=400, detail="Disallowed file format")

    if private:
        # Encode sanitized uploader id for reliable ownership verification on private downloads
        safe_owner_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", owner_id).strip("_") or "user"
        if display_name is not None:
            stem = _sanitize_document_stem(display_name) or _sanitize_document_stem(raw_filename)
            if stem:
                filename = f"{safe_owner_id}__{uuid.uuid4().hex[:12]}__{stem}{ext}"
            else:
                filename = f"{safe_owner_id}__{uuid.uuid4()}{ext}"
        else:
            filename = f"{safe_owner_id}__{uuid.uuid4()}{ext}"
    else:
        filename = f"{uuid.uuid4()}{ext}"

    dest_path = os.path.join(upload_dir, filename)
    max_size = (15 * 1024 * 1024) if is_video else (5 * 1024 * 1024)
    limit_label = "15 MiB" if is_video else "5 MiB"
    total = 0
    try:
        with open(dest_path, "wb") as out_file:
            while True:
                chunk = file.file.read(1024 * 1024)  # 1 MiB chunks
                if not chunk:
                    break
                total += len(chunk)
                if total > max_size:
                    out_file.close()
                    if os.path.exists(dest_path):
                        os.remove(dest_path)
                    raise HTTPException(status_code=400, detail=f"File size exceeds {limit_label} limit")
                out_file.write(chunk)
    finally:
        file.file.close()

    if total == 0:
        if os.path.exists(dest_path):
            os.remove(dest_path)
        raise HTTPException(status_code=400, detail="Empty files are not permitted")

    # Server-side MIME detection using python-magic (fail-closed)
    try:
        import magic
        mime_type = magic.from_file(dest_path, mime=True)
    except Exception:
        if os.path.exists(dest_path):
            os.remove(dest_path)
        raise HTTPException(status_code=400, detail="Unable to verify file MIME type")

    if mime_type not in ALLOWED_MIME:
        if os.path.exists(dest_path):
            os.remove(dest_path)
        raise HTTPException(status_code=400, detail="Disallowed MIME type")

    if mime_type not in EXTENSION_TO_MIME.get(ext, set()):
        if os.path.exists(dest_path):
            os.remove(dest_path)
        raise HTTPException(status_code=400, detail="MIME type does not match file extension")

    response = {
        "filename": file.filename,
        "storage_key": filename,
        "size": total,
        "mime": mime_type,
        "private": private,
    }
    response["url"] = f"/api/uploads/private/{filename}" if private else f"/uploads/{filename}"
    return response


def safe_resolve_private_file(filename: str) -> str:
    """Validate and canonicalize a filename strictly inside PRIVATE_UPLOAD_DIR."""
    if not filename or not SAFE_FILENAME_PATTERN.match(filename) or ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="Invalid filename format")

    _, private_dir = ensure_upload_dirs()
    canonical_private_dir = os.path.realpath(private_dir)
    target_path = os.path.join(private_dir, filename)
    canonical_target_path = os.path.realpath(target_path)

    if not (canonical_target_path == canonical_private_dir or canonical_target_path.startswith(canonical_private_dir + os.sep)):
        raise HTTPException(status_code=400, detail="Access denied: Invalid file path")

    if os.path.islink(target_path):
        raise HTTPException(status_code=400, detail="Access denied: Symlinks not permitted")

    return canonical_target_path


def safely_remove_private_file(db: Session, filename: str) -> bool:
    """Safely unlink an unreferenced private file from PRIVATE_UPLOAD_DIR."""
    if not filename or not SAFE_FILENAME_PATTERN.match(filename) or ".." in filename or "/" in filename or "\\" in filename:
        return False

    still_doc = db.query(PropertyDocument.id).filter(PropertyDocument.name == filename).first()
    if still_doc:
        return False

    still_media = (
        db.query(SubmissionMedia.id)
        .filter((SubmissionMedia.storage_key == filename) | (SubmissionMedia.thumbnail_key == filename))
        .first()
    )
    if still_media:
        return False

    try:
        canonical_target_path = safe_resolve_private_file(filename)
    except HTTPException:
        return False

    if os.path.isfile(canonical_target_path):
        os.remove(canonical_target_path)
        return True
    return False


def check_document_access(
    db: Session,
    entity_type: str,
    entity_id: str,
    current_user: User,
    not_found_on_missing: bool = False,
) -> None:
    """Enforce Admin and assigned-Agent permissions for PropertyDocument access."""
    if entity_type not in ("Property", "Seller"):
        if not_found_on_missing:
            raise HTTPException(status_code=400, detail="entity_type must be 'Property' or 'Seller'")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied: Invalid document entity type")

    entity = (
        db.query(Property).filter(Property.id == entity_id).first()
        if entity_type == "Property"
        else db.query(Seller).filter(Seller.id == entity_id).first()
    )
    if not entity:
        if not_found_on_missing:
            raise HTTPException(status_code=404, detail=f"{entity_type} not found")
        if getattr(current_user, "role", "") == "Admin":
            return
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied: Document entity not found")

    role = getattr(current_user, "role", "")
    if role == "Admin":
        return

    if role != "Agent":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Private documents are restricted to administrators and assigned advisors",
        )

    assigned_agent_id = getattr(entity, "assigned_agent_id", None)
    if assigned_agent_id != current_user.id:
        if assigned_agent_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: Private {entity_type.lower()} document is assigned to another advisor",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: Private {entity_type.lower()} document requires advisor assignment",
        )


@router.post("")
async def upload_file(
    file: UploadFile = File(...),
    private: bool = Query(False),
    current_user: User = Depends(get_current_active_user),
):
    """
    Upload a media file (up to 5 MiB) with strict server-side MIME detection.
    Public uploads receive a static URL. Private uploads are stored in an isolated
    directory and accessed only via the authenticated, authorized private download endpoint.
    """
    return store_validated_upload(file=file, private=private, owner_id=current_user.id, allow_video=True)


@router.get("/private/{filename}")
async def download_private_file(
    filename: str,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Download a private media file with strict authentication and database record authorization.
    Protects against path traversal, symlink attacks, and cross-agent document snooping.
    """
    canonical_target_path = safe_resolve_private_file(filename)

    if not os.path.exists(canonical_target_path):
        raise HTTPException(status_code=404, detail="File not found")

    # Database-backed authorization check: Admin has global access; Agents require verified record assignment
    is_admin = getattr(current_user, "role", "") == "Admin"
    if not is_admin:
        # 1. Check PropertyDocument records
        doc = db.query(PropertyDocument).filter(PropertyDocument.name == filename).first()
        if doc:
            check_document_access(db, doc.entity_type, doc.entity_id, current_user)

        # 2. Check SubmissionMedia records
        media = db.query(SubmissionMedia).filter(SubmissionMedia.storage_key == filename).first()
        if media:
            sub = media.submission
            assigned_id = getattr(sub, "assigned_agent_id", None)
            creator_id = getattr(sub, "created_by_user_id", None)
            uploader_id = media.uploaded_by
            allowed_ids = {uid for uid in (assigned_id, creator_id, uploader_id) if uid}
            if allowed_ids and current_user.id not in allowed_ids:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied: Submission media is assigned to another advisor",
                )

        # 3. Unattached / Staged private file check
        if not doc and not media:
            if "__" in filename:
                owner_id = filename.split("__", 1)[0]
                if owner_id != current_user.id:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Access denied: Cannot access another agent's private documents",
                    )
            else:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied: Unattached private document",
                )

    return FileResponse(canonical_target_path, filename=filename)


media_router = APIRouter(tags=["Media Delivery"])


@media_router.get("/uploads/{filename}")
@media_router.get("/api/uploads/public/{filename}")
async def serve_upload_file(
    filename: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    State-aware media serving endpoint:
    - Protects against directory traversal and symlinks.
    - If associated with a published Property (PropertyImage / PropertyPublication.is_published=True),
      serves publicly with cache headers.
    - If associated with an unpublished Property, requires authentication (Admin or assigned Agent).
    - If associated with a Submission (SubmissionMedia), requires authentication (Admin, assigned Agent, or creator Telecaller).
    - If unattached, requires an authenticated user.
    """
    if not SAFE_FILENAME_PATTERN.match(filename) or ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="Invalid filename format")

    public_dir, private_dir = ensure_upload_dirs()
    canonical_public_dir = os.path.realpath(public_dir)
    canonical_private_dir = os.path.realpath(private_dir)

    target_path = os.path.join(public_dir, filename)
    canonical_target_path = os.path.realpath(target_path)
    in_private_dir = False

    if not (canonical_target_path == canonical_public_dir or canonical_target_path.startswith(canonical_public_dir + os.sep)):
        raise HTTPException(status_code=400, detail="Access denied: Invalid file path")

    if os.path.islink(target_path):
        raise HTTPException(status_code=400, detail="Access denied: Symlinks not permitted")

    if not os.path.exists(canonical_target_path):
        # Fallback to private_dir for submission media stored in PRIVATE_UPLOAD_DIR
        priv_target = os.path.join(private_dir, filename)
        canonical_priv_target = os.path.realpath(priv_target)
        if not (canonical_priv_target == canonical_private_dir or canonical_priv_target.startswith(canonical_private_dir + os.sep)):
            raise HTTPException(status_code=400, detail="Access denied: Invalid file path")
        if os.path.islink(priv_target):
            raise HTTPException(status_code=400, detail="Access denied: Symlinks not permitted")
        if not os.path.exists(canonical_priv_target):
            raise HTTPException(status_code=404, detail="File not found")
        canonical_target_path = canonical_priv_target
        in_private_dir = True

    # 1. Check if associated with a Property via PropertyImage
    img = db.query(PropertyImage).filter(
        (PropertyImage.url == f"/uploads/{filename}")
        | (PropertyImage.url == filename)
        | (PropertyImage.url.endswith(f"/{filename}"))
    ).first()

    if img:
        prop = db.query(Property).filter(Property.id == img.property_id).first()
        pub = db.query(PropertyPublication).filter(
            PropertyPublication.property_id == img.property_id,
            PropertyPublication.is_published == True,
        ).first()

        if pub and pub.is_published:
            return FileResponse(
                canonical_target_path,
                filename=filename,
                headers={"Cache-Control": "public, max-age=86400, immutable"},
            )

        # Unpublished: requires authentication
        if not current_user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required to view unpublished property media",
            )
        if current_user.role == "Admin" or (prop and prop.assigned_agent_id == current_user.id):
            return FileResponse(
                canonical_target_path,
                filename=filename,
                headers={"Cache-Control": "private, no-cache, no-store, must-revalidate"},
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Unpublished media is assigned to another advisor",
        )

    # 2. Check if associated with a SubmissionMedia
    media = db.query(SubmissionMedia).filter(
        (SubmissionMedia.storage_key == filename) | (SubmissionMedia.thumbnail_key == filename)
    ).first()

    if media:
        # Check if submission was converted to a property that is published
        pub_img = (
            db.query(PropertyImage)
            .join(PropertyPublication, PropertyPublication.property_id == PropertyImage.property_id)
            .filter(
                (PropertyImage.url.endswith(filename))
                & (PropertyPublication.is_published == True)
            )
            .first()
        )
        if pub_img:
            return FileResponse(
                canonical_target_path,
                filename=filename,
                headers={"Cache-Control": "public, max-age=86400, immutable"},
            )

        # Submissions media not yet published: require authentication
        if not current_user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required to view submission media",
            )
        sub = db.query(PropertySubmission).filter(PropertySubmission.id == media.submission_id).first()
        if current_user.role == "Admin":
            return FileResponse(
                canonical_target_path,
                filename=filename,
                headers={"Cache-Control": "private, no-cache, no-store, must-revalidate"},
            )
        if sub:
            assigned_id = getattr(sub, "assigned_agent_id", None)
            creator_id = getattr(sub, "created_by_user_id", None)
            uploader_id = media.uploaded_by
            if current_user.id in {uid for uid in (assigned_id, creator_id, uploader_id) if uid}:
                return FileResponse(
                    canonical_target_path,
                    filename=filename,
                    headers={"Cache-Control": "private, no-cache, no-store, must-revalidate"},
                )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Submission media is not accessible",
        )

    # 3. Private PropertyDocuments and files inside PRIVATE_UPLOAD_DIR must NEVER be exposed publicly
    if in_private_dir or db.query(PropertyDocument.id).filter(PropertyDocument.name == filename).first():
        raise HTTPException(status_code=404, detail="File not found")

    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required to access unattached media",
        )

    return FileResponse(
        canonical_target_path,
        filename=filename,
        headers={"Cache-Control": "private, no-cache, no-store, must-revalidate"},
    )
