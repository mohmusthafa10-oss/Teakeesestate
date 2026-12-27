import concurrent.futures
import io
import threading
import uuid
import pytest
from tests.conftest import TestingSessionLocal
from app.models.models import (
    ActivityLog,
    Property,
    PropertyImage,
    PropertyPublication,
    PropertySubmission,
    Seller,
    SequenceCounter,
    SubmissionStatus,
)
from app.services.services import generate_sequential_code


def test_concurrent_sequential_code_generation_no_collisions(db_session):
    """
    Simultaneously generate codes across 20 concurrent threads using independent database sessions.
    Verify that every generated code is strictly unique and sequential with no collisions or duplicate numbers.
    """
    prefix = f"CN{uuid.uuid4().hex[:4].upper()}"
    codes = []
    errors = []
    lock = threading.Lock()

    def worker_generate(thread_idx: int):
        session = TestingSessionLocal()
        try:
            code = generate_sequential_code(session, prefix, pad=4, start=1)
            session.commit()
            with lock:
                codes.append(code)
        except Exception as e:
            session.rollback()
            with lock:
                errors.append(str(e))
        finally:
            session.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(worker_generate, i) for i in range(20)]
        concurrent.futures.wait(futures)

    assert len(errors) == 0, f"Errors occurred during concurrent generation: {errors}"
    assert len(codes) == 20
    assert len(set(codes)) == 20, f"Duplicate codes detected: {codes}"


def test_concurrent_submission_conversion_exactly_one_succeeds(client, admin_headers, db_session):
    """
    Simulate two concurrent worker requests attempting to convert the exact same approved submission.
    Exactly one request must succeed (HTTP 200), and all concurrent duplicates must be rejected (HTTP 400).
    Exactly one Property and one Seller must be created in the database.
    """
    # 1. Create and approve a submission
    sample_img = io.BytesIO(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")
    phone = f"+91 99000 {uuid.uuid4().hex[:5]}"
    submit_data = {
        "seller_name": "Concurrent Owner",
        "mobile": phone,
        "property_type": "House",
        "location": "Vythiri",
        "description": "Concurrency test villa",
        "expected_price": "5500000",
        "size": "20",
        "bedrooms": "3",
        "bathrooms": "2",
    }
    resp = client.post(
        "/api/public/property-submissions",
        data=submit_data,
        files=[("files", ("test.png", sample_img, "image/png"))],
    )
    assert resp.status_code == 200
    sub_ref = resp.json()["reference"]

    # Retrieve submission ID from admin list
    list_res = client.get("/api/admin/property-submissions/", headers=admin_headers)
    assert list_res.status_code == 200
    matched = [s for s in list_res.json() if s["reference"] == sub_ref]
    assert len(matched) == 1
    sub_id = matched[0]["id"]

    # Approve
    appr = client.post(f"/api/admin/property-submissions/{sub_id}/approve", headers=admin_headers)
    assert appr.status_code == 200

    # 2. Fire 4 simultaneous conversions synchronized at a Barrier using independent request sessions
    results = []
    lock = threading.Lock()
    barrier = threading.Barrier(4)

    def run_conversion():
        barrier.wait(timeout=10)
        r = client.post(f"/api/admin/property-submissions/{sub_id}/convert", headers=admin_headers)
        with lock:
            results.append((r.status_code, r.json()))

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(run_conversion) for _ in range(4)]
        for f in futures:
            f.result()

    status_codes = [status for status, _ in results]
    assert status_codes.count(200) == 1, f"Expected exactly 1 HTTP 200, got: {results}"
    assert status_codes.count(400) == 3, f"Expected 3 HTTP 400 rejections, got: {results}"
    for code, body in results:
        if code == 400:
            assert body.get("detail") == "Submission has already been converted"

    success_body = next(body for code, body in results if code == 200)
    prop_id = success_body["property_id"]
    seller_id = success_body["seller_id"]

    # 3. Verify using an independent DB session that exactly 1 Seller, 1 Property, 1 Image, 1 Publication exist
    verify_db = TestingSessionLocal()
    try:
        sub_row = verify_db.query(PropertySubmission).filter(PropertySubmission.id == sub_id).first()
        assert sub_row is not None
        assert sub_row.status == SubmissionStatus.CONVERTED.value

        sellers = verify_db.query(Seller).filter(Seller.phone == phone).all()
        assert len(sellers) == 1
        assert sellers[0].id == seller_id

        props = verify_db.query(Property).filter(Property.seller_id == seller_id).all()
        assert len(props) == 1
        assert props[0].id == prop_id

        imgs = verify_db.query(PropertyImage).filter(PropertyImage.property_id == prop_id).all()
        assert len(imgs) == 1

        pubs = verify_db.query(PropertyPublication).filter(PropertyPublication.property_id == prop_id).all()
        assert len(pubs) == 1
    finally:
        verify_db.close()


def test_failed_conversion_leaves_no_partial_records(client, admin_headers, monkeypatch):
    """
    Simulate an error late inside submission conversion (after Seller and Property are staged).
    Verify rollback preserves PropertySubmission in 'Approved' status and leaves zero partial records.
    """
    sample_img = io.BytesIO(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    phone = f"+91 99111 {uuid.uuid4().hex[:5]}"
    resp = client.post(
        "/api/public/property-submissions",
        data={
            "seller_name": "Rollback Owner",
            "mobile": phone,
            "property_type": "House",
            "location": "Kalpetta",
            "description": "Atomic rollback test house",
            "expected_price": "4500000",
            "size": "12",
        },
        files=[("files", ("rollback.png", sample_img, "image/png"))],
    )
    assert resp.status_code == 200
    sub_ref = resp.json()["reference"]

    subs = client.get("/api/admin/property-submissions/", headers=admin_headers).json()
    sub_id = next(s["id"] for s in subs if s["reference"] == sub_ref)
    assert client.post(f"/api/admin/property-submissions/{sub_id}/approve", headers=admin_headers).status_code == 200

    import app.services.services as svc_mod

    orig_log = svc_mod.log_activity

    def fail_on_converted_log(db, entity_type, entity_id, action, summary, actor_id=None):
        if entity_type == "Property" and action == "Converted":
            raise RuntimeError("Simulated mid-conversion failure")
        return orig_log(db, entity_type, entity_id, action, summary, actor_id)

    with monkeypatch.context() as mp:
        mp.setattr(svc_mod, "log_activity", fail_on_converted_log)
        with pytest.raises(RuntimeError, match="Simulated mid-conversion failure"):
            client.post(f"/api/admin/property-submissions/{sub_id}/convert", headers=admin_headers)

    verify_db = TestingSessionLocal()
    try:
        sub_row = verify_db.query(PropertySubmission).filter(PropertySubmission.id == sub_id).first()
        assert sub_row is not None
        assert sub_row.status == SubmissionStatus.APPROVED.value
        assert verify_db.query(Seller).filter(Seller.phone == phone).count() == 0
        assert verify_db.query(Property).filter(Property.description.contains("Atomic rollback test house")).count() == 0
        assert verify_db.query(ActivityLog).filter(ActivityLog.entity_id == sub_id, ActivityLog.action == "Status: Converted").count() == 0
    finally:
        verify_db.close()

    # Subsequent valid conversion succeeds cleanly
    ok_res = client.post(f"/api/admin/property-submissions/{sub_id}/convert", headers=admin_headers)
    assert ok_res.status_code == 200
