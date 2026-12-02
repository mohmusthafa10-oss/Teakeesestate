import io
import os
import re
import tarfile
import uuid
from pathlib import Path
from PIL import Image

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.models.models import (
    Property,
    PropertyImage,
    PropertyPublication,
    PropertySubmission,
    Seller,
    SubmissionMedia,
    SubmissionStatus,
    User,
)


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (10, 10), color="green")
    img.save(buf, format="PNG")
    return buf.getvalue()


def _create_user(db_session, role: str, email_prefix: str) -> tuple[User, dict]:
    user = User(
        name=f"{role} User",
        email=f"{email_prefix}_{uuid.uuid4().hex[:6]}@test.com",
        password_hash=get_password_hash("TestPass123!"),
        role=role,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    token = create_access_token(subject=user.id, extra_claims={"role": user.role, "email": user.email})
    return user, {"Authorization": f"Bearer {token}"}


def test_submission_media_stored_in_private_and_access_controlled(client, db_session):
    """
    1. Anonymous access to unapproved submission media is denied (401).
    2. Approved but unpublished media remains private (401).
    3. Published property media is publicly accessible (200), even from PRIVATE_UPLOAD_DIR.
    4. Unauthorized Agents cannot access another Agent's private media (403).
    5. Admin access works (200).
    """
    admin_user, admin_headers = _create_user(db_session, "Admin", "admin_media")
    agent1, agent1_headers = _create_user(db_session, "Agent", "agent1_media")
    agent2, agent2_headers = _create_user(db_session, "Agent", "agent2_media")

    # Submit via public endpoint
    png_bytes = _make_png_bytes()
    resp = client.post(
        "/api/public/property-submissions",
        data={
            "seller_name": "Test Seller",
            "mobile": "9876543210",
            "property_type": "House",
            "location": "Kalpetta",
            "description": "Nice house with garden",
        },
        files=[("files", ("house.png", io.BytesIO(png_bytes), "image/png"))],
    )
    assert resp.status_code == 200, resp.text
    ref = resp.json()["reference"]

    sub = db_session.query(PropertySubmission).filter(PropertySubmission.reference == ref).first()
    assert sub is not None
    sub.assigned_agent_id = agent1.id
    db_session.commit()

    media = db_session.query(SubmissionMedia).filter(SubmissionMedia.submission_id == sub.id).first()
    assert media is not None

    # Verify file is in PRIVATE_UPLOAD_DIR, NOT PUBLIC_UPLOAD_DIR
    priv_path = os.path.join(settings.PRIVATE_UPLOAD_DIR, media.storage_key)
    pub_path = os.path.join(settings.PUBLIC_UPLOAD_DIR, media.storage_key)
    assert os.path.exists(priv_path)
    assert not os.path.exists(pub_path)

    # 1. Anonymous access to unapproved submission media is denied
    anon_resp = client.get(f"/uploads/{media.storage_key}")
    assert anon_resp.status_code == 401

    # Unauthorized Agent2 cannot access
    agent2_resp = client.get(f"/uploads/{media.storage_key}", headers=agent2_headers)
    assert agent2_resp.status_code == 403

    # Assigned Agent1 and Admin can access
    assert client.get(f"/uploads/{media.storage_key}", headers=agent1_headers).status_code == 200
    assert client.get(f"/uploads/{media.storage_key}", headers=admin_headers).status_code == 200

    # 2. Approve submission -> still unpublished -> remains private
    sub.status = SubmissionStatus.APPROVED.value
    db_session.commit()
    assert client.get(f"/uploads/{media.storage_key}").status_code == 401

    # Convert to property (unpublished by default)
    conv_resp = client.post(f"/api/admin/property-submissions/{sub.id}/convert", headers=admin_headers)
    assert conv_resp.status_code == 200, conv_resp.text
    prop_id = conv_resp.json()["property_id"]

    # Still unpublished -> anonymous denied
    assert client.get(f"/uploads/{media.storage_key}").status_code == 401

    # 3. Publish property -> publicly accessible
    pub_rec = db_session.query(PropertyPublication).filter(PropertyPublication.property_id == prop_id).first()
    pub_rec.is_published = True
    db_session.commit()

    pub_resp = client.get(f"/uploads/{media.storage_key}")
    assert pub_resp.status_code == 200


def test_legacy_public_dir_media_url_compatibility(client, db_session):
    """Existing media URLs in PUBLIC_UPLOAD_DIR remain compatible."""
    filename = f"legacy_{uuid.uuid4().hex}.png"
    pub_path = os.path.join(settings.PUBLIC_UPLOAD_DIR, filename)
    os.makedirs(settings.PUBLIC_UPLOAD_DIR, exist_ok=True)
    with open(pub_path, "wb") as f:
        f.write(_make_png_bytes())

    seller = Seller(
        code=f"SLR{uuid.uuid4().hex[:4]}",
        name="Legacy Seller",
        phone="9998887776",
        relationship_with_property="Owner",
    )
    db_session.add(seller)
    db_session.flush()

    prop = Property(
        code=f"TAK{uuid.uuid4().hex[:4]}",
        title="Legacy Published Property",
        type="House",
        category="Residential",
        district="Wayanad",
        panchayath="Kalpetta",
        area_value=10,
        area_unit="Cents",
        expected_price=5000000,
        status="Active",
        seller_id=seller.id,
    )
    db_session.add(prop)
    db_session.flush()

    db_session.add(PropertyImage(property_id=prop.id, url=f"/uploads/{filename}", is_primary=True))
    db_session.add(PropertyPublication(property_id=prop.id, is_published=True))
    db_session.commit()

    resp = client.get(f"/uploads/{filename}")
    assert resp.status_code == 200


def test_public_submission_file_count_and_size_limits(client):
    """File count (>10) and file size (>5 MiB image) validation works."""
    png_bytes = _make_png_bytes()

    # >10 files rejected
    files_11 = [("files", (f"img_{i}.png", io.BytesIO(png_bytes), "image/png")) for i in range(11)]
    resp_count = client.post(
        "/api/public/property-submissions",
        data={
            "seller_name": "Limit Seller",
            "mobile": "9123456780",
            "property_type": "House",
            "location": "Sulthan Bathery",
            "description": "Testing file count limit",
        },
        files=files_11,
    )
    assert resp_count.status_code == 400
    assert "Maximum 10 media files" in resp_count.json()["detail"]

    # >5 MiB image rejected
    oversized = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (5 * 1024 * 1024 + 10))
    resp_size = client.post(
        "/api/public/property-submissions",
        data={
            "seller_name": "Limit Seller 2",
            "mobile": "9123456781",
            "property_type": "House",
            "location": "Mananthavady",
            "description": "Testing file size limit",
        },
        files=[("files", ("big.png", io.BytesIO(oversized), "image/png"))],
    )
    assert resp_size.status_code == 400
    assert "exceeds maximum allowed size" in resp_size.json()["detail"]


def test_backup_includes_both_public_and_private_dirs(tmp_path, monkeypatch):
    """Backup service archives both PUBLIC_UPLOAD_DIR and PRIVATE_UPLOAD_DIR."""
    import backup_service

    pub_dir = tmp_path / "public"
    priv_dir = tmp_path / "private"
    backup_dir = tmp_path / "backups"
    pub_dir.mkdir()
    priv_dir.mkdir()
    (pub_dir / "pub_file.png").write_bytes(b"pub")
    (priv_dir / "priv_file.png").write_bytes(b"priv")

    monkeypatch.setattr(backup_service, "BACKUP_DIR", str(backup_dir))
    monkeypatch.setattr(backup_service, "PUBLIC_UPLOAD_DIR", str(pub_dir))
    monkeypatch.setattr(backup_service, "PRIVATE_UPLOAD_DIR", str(priv_dir))
    monkeypatch.setattr(backup_service, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    (tmp_path / "test.db").write_bytes(b"")

    backup_service.perform_backup()

    archives = list(backup_dir.glob("teakees_uploads_*.tar.gz"))
    assert len(archives) == 1
    with tarfile.open(archives[0], "r:gz") as tar:
        names = tar.getnames()
        assert any("public/pub_file.png" in n or "public\\pub_file.png" in n for n in names)
        assert any("private/priv_file.png" in n or "private\\priv_file.png" in n for n in names)


def test_nginx_config_has_no_direct_alias_and_supports_20m():
    """Nginx configuration contains no direct public alias and sets client_max_body_size >= 20M."""
    conf_path = Path(__file__).resolve().parents[2] / "deploy" / "nginx" / "teakees.conf"
    content = conf_path.read_text(encoding="utf-8")

    # No direct alias for uploads
    assert "alias /var/data/uploads" not in content
    assert "location /uploads/" in content
    assert "location /api/uploads/" in content
    assert "proxy_pass http://uvicorn_backend;" in content

    match = re.search(r"client_max_body_size\s+(\d+)M;", content)
    assert match is not None
    assert int(match.group(1)) >= 20
