import io
import os
import uuid
from PIL import Image

from app.core.config import settings


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (16, 16), color="teal")
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_full_property_image_upload_attach_and_query_token_retrieval(client, admin_headers, agent_headers, agent2_headers):
    """
    End-to-end acceptance test for property image workflow:
    1. Upload image via POST /api/uploads -> verify file saved on disk.
    2. Create Seller + Property with uploaded image URL.
    3. Verify GET /api/properties returns images array on property.
    4. Unpublished image: anonymous <img> (no token) denied (401);
       query ?token=<admin_or_agent1> succeeds (200) so <img> tags work;
       unassigned Agent2 query ?token=<agent2> denied (403).
    5. Publish property -> anonymous access succeeds (200).
    """
    # 1. Upload photo via POST /api/uploads
    upload_resp = client.post(
        "/api/uploads",
        headers=admin_headers,
        files={"file": ("villa.png", io.BytesIO(_make_png_bytes()), "image/png")},
    )
    assert upload_resp.status_code == 200, upload_resp.text
    uploaded = upload_resp.json()
    img_url = uploaded["url"]
    storage_key = uploaded["storage_key"]
    assert img_url.startswith("/uploads/")
    assert os.path.exists(os.path.join(settings.PUBLIC_UPLOAD_DIR, storage_key))

    # 2. Register seller + property with uploaded image URL (assigned to agent1)
    unique = uuid.uuid4().hex[:6]
    reg_resp = client.post(
        "/api/registration/seller-property",
        headers=admin_headers,
        json={
            "mode": "new-seller",
            "seller": {
                "name": f"Image Owner {unique}",
                "phone": f"+9191{unique}",
                "relationship_with_property": "Owner",
                "assigned_agent_id": "test-agent-1",
            },
            "property": {
                "title": f"Villa With Photo {unique}",
                "type": "Villa",
                "category": "Residential",
                "district": "Wayanad",
                "panchayath": "Kalpetta",
                "locality": "Muttil",
                "area_value": 25,
                "area_unit": "Cents",
                "expected_price": 8500000,
                "description": "Villa with garden and uploaded image",
                "assigned_agent_id": "test-agent-1",
                "images": [
                    {"url": img_url, "caption": "Front view", "is_primary": True, "media_type": "photo"}
                ],
            },
        },
    )
    assert reg_resp.status_code == 201, reg_resp.text
    prop_id = reg_resp.json()["property"]["id"]

    # 3. Verify GET /api/properties includes images
    props_resp = client.get("/api/properties?page_size=100", headers=admin_headers)
    assert props_resp.status_code == 200
    matched = [p for p in props_resp.json()["items"] if p["id"] == prop_id]
    assert len(matched) == 1
    assert len(matched[0]["images"]) == 1
    assert matched[0]["images"][0]["url"] == img_url

    # 4. Unpublished image retrieval strictly uses Authorization Bearer header (no ?token= leak)
    assert client.get(img_url).status_code == 401
    admin_token = admin_headers["Authorization"].split(" ", 1)[1]
    assert client.get(f"{img_url}?token={admin_token}").status_code == 401

    assert client.get(img_url, headers=admin_headers).status_code == 200
    assert client.get(img_url, headers=agent_headers).status_code == 200
    assert client.get(img_url, headers=agent2_headers).status_code == 403

    # 5. Publish property -> anonymous GET succeeds without token
    pub_resp = client.post(f"/api/properties/{prop_id}/publish", headers=admin_headers)
    assert pub_resp.status_code == 200
    assert client.get(img_url).status_code == 200


def test_deal_followup_sitevisit_and_incomplete_lead_workflow(client, admin_headers):
    """
    Verify core CRM workflows:
    - Incomplete Lead creation (nullable preferred_location / requirement_description)
    - Follow-up creation & completion
    - Site visit creation
    - Deal creation using agreed_price, commission_rate, commission_amount, seller_id
    """
    unique = uuid.uuid4().hex[:6]

    seller_resp = client.post(
        "/api/sellers",
        headers=admin_headers,
        json={"name": f"Deal Seller {unique}", "phone": f"+9192{unique}"},
    )
    assert seller_resp.status_code == 201
    seller_id = seller_resp.json()["id"]

    prop_resp = client.post(
        "/api/properties",
        headers=admin_headers,
        json={
            "title": f"Deal Plot {unique}",
            "type": "Land",
            "category": "Residential",
            "district": "Wayanad",
            "panchayath": "Vythiri",
            "locality": "Chundale",
            "area_value": 15,
            "area_unit": "Cents",
            "expected_price": 3000000,
            "description": "Plot for deal workflow test",
            "seller_id": seller_id,
        },
    )
    assert prop_resp.status_code == 201
    prop_id = prop_resp.json()["id"]

    # Create lead WITHOUT preferred_location or requirement_description
    lead_resp = client.post(
        "/api/leads",
        headers=admin_headers,
        json={"name": f"Incomplete Lead {unique}", "phone": f"+9193{unique}"},
    )
    assert lead_resp.status_code == 201
    lead_id = lead_resp.json()["id"]

    # Create & complete follow-up
    fup_resp = client.post(
        "/api/followups",
        headers=admin_headers,
        json={
            "title": "Initial Buyer Call",
            "related_type": "Lead",
            "related_id": lead_id,
            "property_id": prop_id,
            "date": "2026-12-03",
            "time": "11:00",
            "activity_type": "Call",
        },
    )
    assert fup_resp.status_code == 201
    fup_id = fup_resp.json()["id"]

    comp_resp = client.post(
        f"/api/followups/{fup_id}/complete",
        headers=admin_headers,
        json={"notes": "Spoke with buyer", "create_next_follow_up": False},
    )
    assert comp_resp.status_code == 200
    assert comp_resp.json()["status"] == "Completed"

    # Schedule site visit
    visit_resp = client.post(
        "/api/site-visits",
        headers=admin_headers,
        json={
            "property_id": prop_id,
            "lead_id": lead_id,
            "scheduled_date": "2026-12-04",
            "scheduled_time": "15:00",
            "status": "Scheduled",
        },
    )
    assert visit_resp.status_code == 201

    # Create Deal with exact DealCreate schema fields
    deal_resp = client.post(
        "/api/deals",
        headers=admin_headers,
        json={
            "deal_type": "Sale",
            "lead_id": lead_id,
            "seller_id": seller_id,
            "property_id": prop_id,
            "agreed_price": 2900000,
            "commission_rate": 2.0,
            "commission_amount": 58000,
            "deal_date": "2026-12-05",
            "status": "Negotiation",
        },
    )
    assert deal_resp.status_code == 201, deal_resp.text
    assert float(deal_resp.json()["agreed_price"]) == 2900000.0


def test_investors_investments_tenants_expenses_persistence(client, admin_headers):
    """
    Verify previously mock-only modules are now fully persisted via API & database:
    - Investors CRUD
    - Investments CRUD
    - Tenants CRUD + Rental Booking
    - Expenses CRUD
    """
    unique = uuid.uuid4().hex[:6]

    # Create Seller & Property
    seller = client.post(
        "/api/sellers",
        headers=admin_headers,
        json={"name": f"Rent Seller {unique}", "phone": f"+9194{unique}"},
    ).json()
    prop = client.post(
        "/api/properties",
        headers=admin_headers,
        json={
            "title": f"Managed Flat {unique}",
            "type": "Apartment",
            "category": "Residential",
            "district": "Wayanad",
            "panchayath": "Kalpetta",
            "locality": "Town",
            "area_value": 1200,
            "area_unit": "Sq.ft",
            "expected_price": 5000000,
            "description": "Managed investment & rental flat",
            "seller_id": seller["id"],
            "is_managed": True,
        },
    ).json()

    # 1. Investor CRUD
    invr_resp = client.post(
        "/api/finance/investors",
        headers=admin_headers,
        json={"name": f"Investor {unique}", "phone": f"+9195{unique}", "email": f"inv_{unique}@test.com"},
    )
    assert invr_resp.status_code == 201, invr_resp.text
    investor_id = invr_resp.json()["id"]
    assert any(i["id"] == investor_id for i in client.get("/api/finance/investors", headers=admin_headers).json())

    # 2. Investment Create -> Update -> List
    inv_resp = client.post(
        "/api/finance/investments",
        headers=admin_headers,
        json={
            "property_id": prop["id"],
            "investor_id": investor_id,
            "investment_amount": 2000000,
            "additional_expenses": 100000,
            "expected_return": 2600000,
            "actual_return": 0,
            "investment_date": "2026-12-01",
            "duration_months": 12,
            "status": "Active",
        },
    )
    assert inv_resp.status_code == 201, inv_resp.text
    inv_id = inv_resp.json()["id"]

    upd_inv = client.put(
        f"/api/finance/investments/{inv_id}",
        headers=admin_headers,
        json={"actual_return": 2700000, "status": "Exited"},
    )
    assert upd_inv.status_code == 200
    assert upd_inv.json()["status"] == "Exited"

    # 3. Tenant CRUD + Rental Booking
    ten_resp = client.post(
        "/api/rentals/tenants",
        headers=admin_headers,
        json={"name": f"Tenant {unique}", "phone": f"+9196{unique}", "id_proof": "AADHAR-1234"},
    )
    assert ten_resp.status_code == 201, ten_resp.text
    tenant_id = ten_resp.json()["id"]
    assert any(t["id"] == tenant_id for t in client.get("/api/rentals/tenants", headers=admin_headers).json())

    rnt_resp = client.post(
        "/api/rentals",
        headers=admin_headers,
        json={
            "property_id": prop["id"],
            "tenant_id": tenant_id,
            "rental_type": "Monthly",
            "rate_amount": 18000,
            "booking_date": "2026-12-01",
            "check_in": "2026-12-02",
            "check_out": "2027-11-30",
            "status": "Booked",
        },
    )
    assert rnt_resp.status_code == 201, rnt_resp.text
    rental_id = rnt_resp.json()["id"]

    # 4. Expense CRUD
    exp_resp = client.post(
        "/api/finance/expenses",
        headers=admin_headers,
        json={
            "entity_type": "Rental",
            "entity_id": rental_id,
            "category": "Plumbing",
            "description": "Pipe repair",
            "amount": 1500,
            "date": "2026-12-02",
        },
    )
    assert exp_resp.status_code == 201, exp_resp.text
    exp_id = exp_resp.json()["id"]
    assert any(e["id"] == exp_id for e in client.get("/api/finance/expenses", headers=admin_headers).json())

    # Cleanup / Delete checks
    assert client.delete(f"/api/finance/expenses/{exp_id}", headers=admin_headers).status_code == 200
    assert client.delete(f"/api/finance/investments/{inv_id}", headers=admin_headers).status_code == 200
    assert client.delete(f"/api/finance/investors/{investor_id}", headers=admin_headers).status_code == 200
    assert client.delete(f"/api/rentals/tenants/{tenant_id}", headers=admin_headers).status_code == 200


def test_role_based_endpoint_access_matrix(client, admin_headers, agent_headers, telecaller_headers):
    """
    Verify backend endpoint permissions align with CRMContext.refreshDb() role matrix:
    - Admin accesses all endpoints (200).
    - Agent accesses agent-permitted endpoints (200) and gets 403 on admin-only/finance routes.
    - Telecaller accesses properties/sellers/settings/activities (200) and gets 403 on agent/admin routes.
    """
    admin_only_or_finance = ["/api/users", "/api/finance/advances", "/api/finance/investments", "/api/finance/investors", "/api/finance/expenses"]
    agent_allowed = ["/api/properties", "/api/sellers", "/api/leads", "/api/followups", "/api/deals", "/api/rentals", "/api/site-visits", "/api/matches", "/api/rentals/tenants", "/api/settings", "/api/dashboard/activities", "/api/documents"]
    telecaller_allowed = ["/api/properties", "/api/sellers", "/api/settings", "/api/dashboard/activities"]

    for ep in admin_only_or_finance + agent_allowed:
        assert client.get(ep, headers=admin_headers).status_code == 200, f"Admin failed on {ep}"

    for ep in agent_allowed:
        assert client.get(ep, headers=agent_headers).status_code == 200, f"Agent failed on {ep}"
    for ep in admin_only_or_finance:
        assert client.get(ep, headers=agent_headers).status_code == 403, f"Agent should be denied on {ep}"

    for ep in telecaller_allowed:
        assert client.get(ep, headers=telecaller_headers).status_code == 200, f"Telecaller failed on {ep}"
    for ep in ["/api/leads", "/api/followups", "/api/deals", "/api/rentals", "/api/documents"] + admin_only_or_finance:
        assert client.get(ep, headers=telecaller_headers).status_code == 403, f"Telecaller should be denied on {ep}"


def test_deal_update_persists_fields_and_rejects_invalid_fk(client, admin_headers):
    """
    Verify DealUpdate supports editable fields (deal_type, deal_date, agreed_price,
    commission_rate, commission_amount, status, notes), preserves omitted fields,
    handles explicit nulls safely, and rejects invalid foreign keys with 400.
    """
    unique = uuid.uuid4().hex[:6]
    seller = client.post(
        "/api/sellers",
        headers=admin_headers,
        json={"name": f"DealU Seller {unique}", "phone": f"+9190{unique}"},
    ).json()
    prop = client.post(
        "/api/properties",
        headers=admin_headers,
        json={
            "title": f"DealU Prop {unique}",
            "type": "House",
            "category": "Residential",
            "district": "Wayanad",
            "panchayath": "Kalpetta",
            "locality": "Town",
            "area_value": 10,
            "area_unit": "Cents",
            "expected_price": 4000000,
            "description": "Property for deal update test",
            "seller_id": seller["id"],
        },
    ).json()
    lead = client.post(
        "/api/leads",
        headers=admin_headers,
        json={"name": f"DealU Lead {unique}", "phone": f"+9189{unique}"},
    ).json()

    created = client.post(
        "/api/deals",
        headers=admin_headers,
        json={
            "deal_type": "Sale",
            "lead_id": lead["id"],
            "seller_id": seller["id"],
            "property_id": prop["id"],
            "agreed_price": 3800000,
            "commission_rate": 2.0,
            "commission_amount": 76000,
            "deal_date": "2026-12-01",
            "status": "Negotiation",
            "notes": "Initial terms",
        },
    ).json()

    # Partial update: edit deal_date, commission_amount, notes; omit status & property_id; send explicit None for lead_id (non-nullable)
    upd = client.put(
        f"/api/deals/{created['id']}",
        headers=admin_headers,
        json={
            "deal_date": "2026-12-10",
            "agreed_price": 3900000,
            "commission_amount": 78000,
            "notes": "Updated terms",
            "lead_id": None,
        },
    )
    assert upd.status_code == 200, upd.text
    body = upd.json()
    assert body["deal_date"] == "2026-12-10"
    assert float(body["agreed_price"]) == 3900000.0
    assert float(body["commission_amount"]) == 78000.0
    assert body["notes"] == "Updated terms"
    assert body["status"] == "Negotiation"
    assert body["lead_id"] == lead["id"]

    # Invalid foreign key rejected with 400
    bad = client.put(
        f"/api/deals/{created['id']}",
        headers=admin_headers,
        json={"property_id": "non-existent-prop-id"},
    )
    assert bad.status_code == 400


def test_agent_deal_edit_and_reassignment_authorization(client, admin_headers, agent_headers):
    """
    - Agent can edit their own deal's permitted fields when assigned_agent_id is omitted.
    - Agent sending assigned_agent_id (reassignment attempt) is denied with 403.
    - Admin can reassign the deal cleanly (200).
    """
    unique = uuid.uuid4().hex[:6]
    seller = client.post(
        "/api/sellers",
        headers=admin_headers,
        json={"name": f"AgentDeal Seller {unique}", "phone": f"+9188{unique}", "assigned_agent_id": "test-agent-1"},
    ).json()
    prop = client.post(
        "/api/properties",
        headers=admin_headers,
        json={
            "title": f"AgentDeal Prop {unique}",
            "type": "Land",
            "category": "Residential",
            "district": "Wayanad",
            "panchayath": "Kalpetta",
            "locality": "Town",
            "area_value": 10,
            "area_unit": "Cents",
            "expected_price": 2500000,
            "description": "Property for agent deal edit test",
            "seller_id": seller["id"],
            "assigned_agent_id": "test-agent-1",
        },
    ).json()
    lead = client.post(
        "/api/leads",
        headers=admin_headers,
        json={"name": f"AgentDeal Lead {unique}", "phone": f"+9187{unique}", "assigned_agent_id": "test-agent-1"},
    ).json()

    created = client.post(
        "/api/deals",
        headers=agent_headers,
        json={
            "deal_type": "Sale",
            "lead_id": lead["id"],
            "seller_id": seller["id"],
            "property_id": prop["id"],
            "assigned_agent_id": "test-agent-1",
            "agreed_price": 2400000,
            "commission_rate": 2.0,
            "commission_amount": 48000,
            "deal_date": "2026-12-01",
            "status": "Negotiation",
        },
    )
    assert created.status_code == 201, created.text
    deal_id = created.json()["id"]

    # 1. Agent edits own deal omitting assigned_agent_id -> 200 OK
    edit_ok = client.put(
        f"/api/deals/{deal_id}",
        headers=agent_headers,
        json={"agreed_price": 2450000, "notes": "Agent updated terms"},
    )
    assert edit_ok.status_code == 200, edit_ok.text
    assert float(edit_ok.json()["agreed_price"]) == 2450000.0
    assert edit_ok.json()["assigned_agent_id"] == "test-agent-1"

    # 2. Agent attempts to send assigned_agent_id -> 403 Forbidden
    reassign_denied = client.put(
        f"/api/deals/{deal_id}",
        headers=agent_headers,
        json={"assigned_agent_id": "test-agent-2"},
    )
    assert reassign_denied.status_code == 403

    # 3. Admin reassigns deal -> 200 OK
    reassign_ok = client.put(
        f"/api/deals/{deal_id}",
        headers=admin_headers,
        json={"assigned_agent_id": "test-agent-2"},
    )
    assert reassign_ok.status_code == 200, reassign_ok.text
    assert reassign_ok.json()["assigned_agent_id"] == "test-agent-2"


def test_matches_advances_contact_logging_and_user_update_persistence(client, admin_headers, agent_headers, agent2_headers):
    """
    Verify newly wired persistence workflows:
    - PropertyMatch create with is_shared, update interest/outcome, and Agent2 403 RBAC.
    - SellerAdvance create with string collection_date, invalid seller 400, refund_date string update, Agent 403.
    - Seller & Lead Log Contact Activity (ISO last_contacted_date DateTime parsing + persistence).
    - User role & active toggle persistence via PUT /api/users/{id}, non-Admin 403.
    """
    unique = uuid.uuid4().hex[:6]

    seller = client.post(
        "/api/sellers",
        headers=admin_headers,
        json={"name": f"Sync Seller {unique}", "phone": f"+9186{unique}", "assigned_agent_id": "test-agent-1"},
    ).json()
    prop = client.post(
        "/api/properties",
        headers=admin_headers,
        json={
            "title": f"Sync Prop {unique}",
            "type": "Villa",
            "category": "Residential",
            "district": "Wayanad",
            "panchayath": "Kalpetta",
            "locality": "Town",
            "area_value": 12,
            "area_unit": "Cents",
            "expected_price": 4500000,
            "description": "Property for match & advance test",
            "seller_id": seller["id"],
            "assigned_agent_id": "test-agent-1",
        },
    ).json()
    lead = client.post(
        "/api/leads",
        headers=admin_headers,
        json={"name": f"Sync Lead {unique}", "phone": f"+9185{unique}", "assigned_agent_id": "test-agent-1"},
    ).json()

    # 1. Matches create/update & RBAC
    m_resp = client.post(
        "/api/matches",
        headers=agent_headers,
        json={
            "lead_id": lead["id"],
            "property_id": prop["id"],
            "match_score": 88,
            "match_reasons": '["Location matches", "Within budget"]',
            "is_shared": True,
            "buyer_interest": "High",
            "outcome": "Shortlisted",
        },
    )
    assert m_resp.status_code == 201, m_resp.text
    m_id = m_resp.json()["id"]
    assert m_resp.json()["is_shared"] is True
    assert m_resp.json()["shared_at"] is not None

    assert client.put(f"/api/matches/{m_id}", headers=agent2_headers, json={"outcome": "Declined"}).status_code == 403
    m_upd = client.put(f"/api/matches/{m_id}", headers=agent_headers, json={"buyer_interest": "High", "outcome": "Site Visit Done"})
    assert m_upd.status_code == 200
    assert m_upd.json()["outcome"] == "Site Visit Done"

    # 2. Seller Advances create/update & RBAC
    bad_adv = client.post(
        "/api/finance/advances",
        headers=admin_headers,
        json={"seller_id": "missing-seller", "amount": 10000, "collection_date": "2026-12-01"},
    )
    assert bad_adv.status_code == 400

    assert client.post(
        "/api/finance/advances",
        headers=agent_headers,
        json={"seller_id": seller["id"], "property_id": prop["id"], "amount": 50000, "collection_date": "2026-12-01"},
    ).status_code == 403

    adv_resp = client.post(
        "/api/finance/advances",
        headers=admin_headers,
        json={"seller_id": seller["id"], "property_id": prop["id"], "amount": 50000, "collection_date": "2026-12-01", "payment_method": "UPI"},
    )
    assert adv_resp.status_code == 201, adv_resp.text
    adv_id = adv_resp.json()["id"]

    adv_upd = client.put(
        f"/api/finance/advances/{adv_id}",
        headers=admin_headers,
        json={"status": "Refunded", "refund_amount": 50000, "refund_date": "2026-12-02", "remarks": "Deal cancelled"},
    )
    assert adv_upd.status_code == 200, adv_upd.text
    assert adv_upd.json()["status"] == "Refunded"

    # 3. Seller & Lead Contact Activity DateTime ISO parsing
    s_contact = client.put(
        f"/api/sellers/{seller['id']}",
        headers=agent_headers,
        json={
            "last_contacted_date": "2026-12-02T14:30:00.000Z",
            "last_contact_method": "Phone",
            "last_conversation_notes": "Confirmed key handover",
        },
    )
    assert s_contact.status_code == 200, s_contact.text
    assert s_contact.json()["last_contact_method"] == "Phone"

    l_contact = client.put(
        f"/api/leads/{lead['id']}",
        headers=agent_headers,
        json={
            "last_contacted_date": "2026-12-02T15:00:00.000Z",
            "last_contact_method": "WhatsApp",
            "last_conversation_notes": "Sent floorplan",
        },
    )
    assert l_contact.status_code == 200, l_contact.text
    assert l_contact.json()["last_contact_method"] == "WhatsApp"

    # 4. User role/active update (Admin allowed, Agent denied)
    u_created = client.post(
        "/api/users",
        headers=admin_headers,
        json={
            "name": f"Staff {unique}",
            "email": f"staff_{unique}@test.com",
            "phone": "+919000011111",
            "password": "StrongStaffPassword123!",
            "role": "Agent",
            "designation": "Advisor",
        },
    )
    assert u_created.status_code == 201, u_created.text
    uid = u_created.json()["id"]

    assert client.put(f"/api/users/{uid}", headers=agent_headers, json={"role": "Admin"}).status_code == 403

    u_upd = client.put(f"/api/users/{uid}", headers=admin_headers, json={"role": "Telecaller", "active": False})
    assert u_upd.status_code == 200, u_upd.text
    assert u_upd.json()["role"] == "Telecaller"
    assert u_upd.json()["active"] is False


def _make_pdf_bytes() -> bytes:
    return (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [] /Count 0 >> endobj\n"
        b"%%EOF\n"
    )


def test_property_and_seller_documents_validation_privacy_rbac_and_deletion(
    client, db_session, admin_headers, agent_headers, agent2_headers, telecaller_headers
):
    """
    End-to-end verification for PropertyDocument persistence & security:
    - Rejects disallowed extensions, videos, spoofed MIME types, and >5 MiB files cleanly (no disk leak).
    - Enforces Admin & assigned-Agent permissions; denies Telecaller, unassigned Agent, and Agent 2 (403).
    - Stores files exclusively in PRIVATE_UPLOAD_DIR and never exposes them on public routes even if published.
    - Persists Property & Seller document metadata (including integer file_size) and relationships in DB.
    - Safely handles reassignment and deletion of both DB record and disk file (plus missing-file cleanup).
    """
    unique = uuid.uuid4().hex[:6]

    # Create Seller & Property assigned to Agent 1, plus an unassigned Property
    seller1 = client.post(
        "/api/sellers",
        headers=admin_headers,
        json={"name": f"Doc Seller {unique}", "phone": f"+9177{unique}", "assigned_agent_id": "test-agent-1"},
    ).json()
    prop1 = client.post(
        "/api/properties",
        headers=admin_headers,
        json={
            "title": f"Doc Property {unique}",
            "type": "Villa",
            "category": "Residential",
            "district": "Wayanad",
            "panchayath": "Kalpetta",
            "locality": "Town",
            "area_value": 15,
            "area_unit": "Cents",
            "expected_price": 5500000,
            "description": "Property for document security test",
            "seller_id": seller1["id"],
            "assigned_agent_id": "test-agent-1",
        },
    ).json()
    unassigned_prop = client.post(
        "/api/properties",
        headers=admin_headers,
        json={
            "title": f"Unassigned Doc Prop {unique}",
            "type": "Land",
            "category": "Residential",
            "district": "Wayanad",
            "panchayath": "Vythiri",
            "locality": "Chundale",
            "area_value": 20,
            "area_unit": "Cents",
            "expected_price": 2200000,
            "description": "Unassigned property",
            "seller_id": seller1["id"],
        },
    ).json()
    # Explicitly clear assigned_agent_id on unassigned_prop (default actor fallback was admin)
    from app.models.models import Property as PropertyModel
    db_unassigned = db_session.query(PropertyModel).filter(PropertyModel.id == unassigned_prop["id"]).first()
    db_unassigned.assigned_agent_id = None
    db_session.commit()

    # 1. File validation failures leave zero files on disk
    bad_ext = client.post(
        "/api/documents",
        headers=admin_headers,
        data={"entity_type": "Property", "entity_id": prop1["id"], "doc_type": "Title Deed"},
        files={"file": ("notes.txt", io.BytesIO(b"plain text"), "text/plain")},
    )
    assert bad_ext.status_code == 400

    bad_mime = client.post(
        "/api/documents",
        headers=admin_headers,
        data={"entity_type": "Property", "entity_id": prop1["id"], "doc_type": "Title Deed"},
        files={"file": (f"spoof_{unique}.pdf", io.BytesIO(b"not a real pdf binary"), "application/pdf")},
    )
    assert bad_mime.status_code == 400

    oversized = b"%PDF-1.4\n" + (b"0" * (5 * 1024 * 1024 + 32))
    too_big = client.post(
        "/api/documents",
        headers=admin_headers,
        data={"entity_type": "Property", "entity_id": prop1["id"], "doc_type": "Title Deed"},
        files={"file": (f"huge_{unique}.pdf", io.BytesIO(oversized), "application/pdf")},
    )
    assert too_big.status_code == 400

    for d_path in (settings.PUBLIC_UPLOAD_DIR, settings.PRIVATE_UPLOAD_DIR):
        assert not any(unique in fn for fn in os.listdir(d_path)), f"Rejected document leaked to {d_path}"

    # 2. Assigned Agent 1 uploads private PDF to Property & PNG KYC to Seller
    pdf_bytes = _make_pdf_bytes()
    prop_doc_res = client.post(
        "/api/documents",
        headers=agent_headers,
        data={
            "entity_type": "Property",
            "entity_id": prop1["id"],
            "doc_type": "Title Deed",
            "display_name": "Original Title Deed",
            "notes": "Verified original",
        },
        files={"file": ("deed_scan.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert prop_doc_res.status_code == 201, prop_doc_res.text
    prop_doc = prop_doc_res.json()
    prop_doc_id = prop_doc["id"]
    prop_storage_key = prop_doc["name"]
    assert prop_doc["display_name"] == "Original_Title_Deed.pdf"
    assert prop_doc["file_size"] == len(pdf_bytes)
    assert prop_doc["notes"] == "Verified original"
    assert prop_doc["download_url"] == f"/api/documents/{prop_doc_id}/download"

    png_bytes = _make_png_bytes()
    seller_doc_res = client.post(
        "/api/documents",
        headers=agent_headers,
        data={
            "entity_type": "Seller",
            "entity_id": seller1["id"],
            "doc_type": "Identity KYC",
            "display_name": "Owner KYC Card",
        },
        files={"file": ("owner_kyc.png", io.BytesIO(png_bytes), "image/png")},
    )
    assert seller_doc_res.status_code == 201, seller_doc_res.text
    seller_doc = seller_doc_res.json()
    seller_doc_id = seller_doc["id"]
    seller_storage_key = seller_doc["name"]

    # Stored strictly in PRIVATE_UPLOAD_DIR, never PUBLIC_UPLOAD_DIR
    assert os.path.isfile(os.path.join(settings.PRIVATE_UPLOAD_DIR, prop_storage_key))
    assert os.path.isfile(os.path.join(settings.PRIVATE_UPLOAD_DIR, seller_storage_key))
    assert not os.path.exists(os.path.join(settings.PUBLIC_UPLOAD_DIR, prop_storage_key))
    assert not os.path.exists(os.path.join(settings.PUBLIC_UPLOAD_DIR, seller_storage_key))

    # 3. Never exposed publicly even after property publication
    assert client.post(f"/api/properties/{prop1['id']}/publish", headers=admin_headers).status_code == 200
    assert client.get(f"/uploads/{prop_storage_key}").status_code == 404
    assert client.get(f"/api/uploads/public/{prop_storage_key}").status_code == 404
    assert client.get(f"/uploads/{prop_storage_key}", headers=admin_headers).status_code == 404
    assert client.get(f"/api/documents/{prop_doc_id}/download").status_code == 401
    assert client.get(f"/api/documents/{seller_doc_id}/download").status_code == 401

    # 4. Relationship hydration & list scoping
    fetched_prop = client.get(f"/api/properties/{prop1['id']}", headers=agent_headers)
    assert fetched_prop.status_code == 200
    assert any(d["id"] == prop_doc_id for d in fetched_prop.json()["documents"])

    agent1_list = client.get("/api/documents", headers=agent_headers).json()
    assert {prop_doc_id, seller_doc_id}.issubset({d["id"] for d in agent1_list})

    agent2_list = client.get("/api/documents", headers=agent2_headers).json()
    assert prop_doc_id not in {d["id"] for d in agent2_list}
    assert seller_doc_id not in {d["id"] for d in agent2_list}

    # 5. RBAC enforcement: Agent 2, Telecaller, and unassigned property blocked (403)
    assert client.post(
        "/api/documents",
        headers=agent2_headers,
        data={"entity_type": "Property", "entity_id": prop1["id"], "doc_type": "Other"},
        files={"file": ("hack.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    ).status_code == 403
    assert client.post(
        "/api/documents",
        headers=telecaller_headers,
        data={"entity_type": "Property", "entity_id": prop1["id"], "doc_type": "Other"},
        files={"file": ("tc.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    ).status_code == 403
    assert client.post(
        "/api/documents",
        headers=agent_headers,
        data={"entity_type": "Property", "entity_id": unassigned_prop["id"], "doc_type": "Other"},
        files={"file": ("unassigned.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    ).status_code == 403

    assert client.get(f"/api/documents?entity_type=Property&entity_id={prop1['id']}", headers=agent2_headers).status_code == 403
    assert client.get(f"/api/documents/{prop_doc_id}/download", headers=agent2_headers).status_code == 403
    assert client.get(f"/api/documents/{seller_doc_id}/download", headers=agent2_headers).status_code == 403
    assert client.get(f"/api/documents/{prop_doc_id}/download", headers=telecaller_headers).status_code == 403
    assert client.get(f"/api/uploads/private/{prop_storage_key}", headers=telecaller_headers).status_code == 403
    assert client.delete(f"/api/documents/{prop_doc_id}", headers=agent2_headers).status_code == 403
    assert client.delete(f"/api/documents/{prop_doc_id}", headers=telecaller_headers).status_code == 403

    # Assigned Agent 1 and Admin CAN download exact file bytes
    dl_agent1 = client.get(f"/api/documents/{prop_doc_id}/download", headers=agent_headers)
    assert dl_agent1.status_code == 200
    assert dl_agent1.content == pdf_bytes
    dl_admin = client.get(f"/api/documents/{seller_doc_id}/download", headers=admin_headers)
    assert dl_admin.status_code == 200
    assert dl_admin.content == png_bytes

    # 6. Dynamic property reassignment updates document authorization immediately
    assert client.patch(
        f"/api/properties/{prop1['id']}/assign",
        headers=admin_headers,
        json={"assigned_agent_id": "test-agent-2"},
    ).status_code == 200
    assert client.get(f"/api/documents/{prop_doc_id}/download", headers=agent_headers).status_code == 403
    assert client.get(f"/api/documents/{prop_doc_id}/download", headers=agent2_headers).status_code == 200

    # 7. Safe deletion removes DB record and physical file on disk
    del_prop_doc = client.delete(f"/api/documents/{prop_doc_id}", headers=agent2_headers)
    assert del_prop_doc.status_code == 200
    assert del_prop_doc.json()["file_deleted"] is True
    assert not os.path.exists(os.path.join(settings.PRIVATE_UPLOAD_DIR, prop_storage_key))
    assert client.get(f"/api/documents/{prop_doc_id}/download", headers=admin_headers).status_code == 404

    # Deletion also handles missing physical file gracefully (e.g. ephemeral storage reset)
    os.remove(os.path.join(settings.PRIVATE_UPLOAD_DIR, seller_storage_key))
    del_seller_doc = client.delete(f"/api/documents/{seller_doc_id}", headers=admin_headers)
    assert del_seller_doc.status_code == 200
    assert del_seller_doc.json()["file_deleted"] is False
    assert client.get(f"/api/documents/{seller_doc_id}/download", headers=admin_headers).status_code == 404


def test_database_environment_isolation_guards():
    """
    Verify DB environment safety guards:
    - Production refuses SQLite URLs.
    - Development and testing refuse remote/production PostgreSQL hosts by default.
    - Development allows local SQLite and localhost PostgreSQL.
    """
    import pytest
    from pydantic import ValidationError
    from app.core.config import Settings, assert_safe_database_target

    # Production + SQLite -> blocked
    with pytest.raises(RuntimeError, match="PostgreSQL is required in production"):
        assert_safe_database_target("sqlite:///./teakees_crm.db", "production")
    with pytest.raises(ValidationError):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="x" * 40,
            DATABASE_URL="sqlite:///./teakees_crm.db",
        )

    # Development / Testing + remote Render host -> blocked
    remote_pg = "postgresql://user:pass@dpg-example.oregon-postgres.render.com:5432/teakeesestate_db"
    with pytest.raises(RuntimeError, match="FATAL ISOLATION GUARD"):
        assert_safe_database_target(remote_pg, "development")
    with pytest.raises(RuntimeError, match="FATAL ISOLATION GUARD"):
        assert_safe_database_target(remote_pg, "testing", allow_remote_dev=True)
    with pytest.raises(ValidationError):
        Settings(
            ENVIRONMENT="development",
            DATABASE_URL=remote_pg,
        )

    # Local dev/test targets succeed cleanly
    assert_safe_database_target("sqlite:///./teakees_crm.db", "development")
    assert_safe_database_target("postgresql+psycopg2://postgres:pass@localhost:5432/teakees_crm", "development")
    assert_safe_database_target(remote_pg, "production")


def test_documents_metadata_isolation_empty_video_rollback_and_shared_references(
    client, db_session, admin_headers, agent_headers, agent2_headers, telecaller_headers, monkeypatch
):
    """
    Verify remaining PropertyDocument security & edge cases:
    - Empty (0-byte) and video (.mp4) uploads to /api/documents are rejected with no disk file left.
    - Telecaller and unassigned Agent receive empty documents arrays on /api/properties and /api/properties/map.
    - Simulated DB commit failure cleans up newly written private files on disk.
    - Deleting one PropertyDocument sharing a storage_key does NOT unlink the file while another record references it;
      deleting the final reference removes the file cleanly.
    """
    import pytest
    from app.models.models import PropertyDocument as PropertyDocumentModel

    unique = uuid.uuid4().hex[:6]
    seller = client.post(
        "/api/sellers",
        headers=admin_headers,
        json={"name": f"Edge Seller {unique}", "phone": f"+9176{unique}", "assigned_agent_id": "test-agent-1"},
    ).json()
    prop = client.post(
        "/api/properties",
        headers=admin_headers,
        json={
            "title": f"Edge Prop {unique}",
            "type": "House",
            "category": "Residential",
            "district": "Wayanad",
            "panchayath": "Kalpetta",
            "locality": "Town",
            "area_value": 10,
            "area_unit": "Cents",
            "expected_price": 4200000,
            "description": "Edge security test property",
            "seller_id": seller["id"],
            "assigned_agent_id": "test-agent-1",
            "latitude": 11.61,
            "longitude": 76.08,
        },
    ).json()

    # 1. Empty 0-byte upload & video (.mp4) rejected cleanly
    empty_res = client.post(
        "/api/documents",
        headers=agent_headers,
        data={"entity_type": "Property", "entity_id": prop["id"], "doc_type": "Other"},
        files={"file": (f"empty_{unique}.pdf", io.BytesIO(b""), "application/pdf")},
    )
    assert empty_res.status_code == 400

    mp4_res = client.post(
        "/api/documents",
        headers=agent_headers,
        data={"entity_type": "Property", "entity_id": prop["id"], "doc_type": "Other"},
        files={"file": (f"clip_{unique}.mp4", io.BytesIO(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32), "video/mp4")},
    )
    assert mp4_res.status_code == 400
    assert not any(unique in fn for fn in os.listdir(settings.PRIVATE_UPLOAD_DIR))

    # 2. Upload valid document via assigned Agent 1
    pdf_bytes = _make_pdf_bytes()
    doc_resp = client.post(
        "/api/documents",
        headers=agent_headers,
        data={
            "entity_type": "Property",
            "entity_id": prop["id"],
            "doc_type": "Title Deed",
            "display_name": f"Secret Deed {unique}",
        },
        files={"file": ("deed.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert doc_resp.status_code == 201, doc_resp.text
    doc_id = doc_resp.json()["id"]
    storage_key = doc_resp.json()["name"]

    # 3. Telecaller and unassigned Agent2 must NOT see document metadata on property endpoints or /map
    tc_prop = client.get(f"/api/properties/{prop['id']}", headers=telecaller_headers)
    assert tc_prop.status_code == 200
    assert tc_prop.json()["documents"] == []

    tc_list = client.get("/api/properties?page_size=100", headers=telecaller_headers).json()["items"]
    tc_match = next(p for p in tc_list if p["id"] == prop["id"])
    assert tc_match["documents"] == []

    map_agent2 = client.get("/api/properties/map", headers=agent2_headers).json()
    map_match_a2 = next(p for p in map_agent2 if p["id"] == prop["id"])
    assert map_match_a2["documents"] == []

    map_agent1 = client.get("/api/properties/map", headers=agent_headers).json()
    map_match_a1 = next(p for p in map_agent1 if p["id"] == prop["id"])
    assert len(map_match_a1["documents"]) == 1

    # 4. Simulated DB commit error cleans up newly written file on disk
    from sqlalchemy.orm import Session as OrmSession

    before_files = set(os.listdir(settings.PRIVATE_UPLOAD_DIR))

    def failing_commit(self):
        raise RuntimeError("Simulated commit failure")

    with monkeypatch.context() as mp:
        mp.setattr(OrmSession, "commit", failing_commit)
        with pytest.raises(RuntimeError, match="Simulated commit failure"):
            client.post(
                "/api/documents",
                headers=agent_headers,
                data={
                    "entity_type": "Property",
                    "entity_id": prop["id"],
                    "doc_type": "Tax Receipt",
                    "display_name": f"Rollback Tax {unique}",
                },
                files={"file": ("tax.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
            )
    assert set(os.listdir(settings.PRIVATE_UPLOAD_DIR)) == before_files

    # 5. Shared file reference protection: attach second DB record pointing to same storage_key
    shared_doc = PropertyDocumentModel(
        id=f"shared-doc-{unique}",
        entity_type="Seller",
        entity_id=seller["id"],
        name=storage_key,
        doc_type="Seller Mandate",
        file_size=len(pdf_bytes),
    )
    db_session.add(shared_doc)
    db_session.commit()

    priv_path = os.path.join(settings.PRIVATE_UPLOAD_DIR, storage_key)
    del_first = client.delete(f"/api/documents/{doc_id}", headers=admin_headers)
    assert del_first.status_code == 200
    assert del_first.json()["file_deleted"] is False
    assert os.path.exists(priv_path), "Shared private file must stay on disk while another DB record references it"

    del_second = client.delete(f"/api/documents/{shared_doc.id}", headers=admin_headers)
    assert del_second.status_code == 200
    assert del_second.json()["file_deleted"] is True
    assert not os.path.exists(priv_path), "Private file must be unlinked once last reference is removed"


def test_verify_database_schema_fails_before_migration_and_passes_after_alembic_head(tmp_path, monkeypatch):
    """
    Verify startup schema check refuses an unmigrated empty database with an actionable
    error pointing to `alembic upgrade head`, and passes after running Alembic migrations.
    """
    import pytest
    from alembic import command
    from alembic.config import Config
    from pathlib import Path
    from sqlalchemy import create_engine, inspect
    from app.database.session import verify_database_schema

    empty_db = tmp_path / "empty_migration_test.db"
    test_eng = create_engine(f"sqlite:///{empty_db}")
    try:
        with pytest.raises(RuntimeError, match="alembic upgrade head"):
            verify_database_schema(target_engine=test_eng, require_alembic_version=True)

        backend_root = Path(__file__).resolve().parents[1]
        cfg = Config(str(backend_root / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_root / "migrations"))
        monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite:///{empty_db}")
        command.upgrade(cfg, "head")

        assert verify_database_schema(target_engine=test_eng, require_alembic_version=True) is True
        tables = set(inspect(test_eng).get_table_names())
        assert "users" in tables
        assert "alembic_version" in tables
        assert "properties" in tables
        assert "sellers" in tables
    finally:
        test_eng.dispose()
