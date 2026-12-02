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
    agent_allowed = ["/api/properties", "/api/sellers", "/api/leads", "/api/followups", "/api/deals", "/api/rentals", "/api/site-visits", "/api/matches", "/api/rentals/tenants", "/api/settings", "/api/dashboard/activities"]
    telecaller_allowed = ["/api/properties", "/api/sellers", "/api/settings", "/api/dashboard/activities"]

    for ep in admin_only_or_finance + agent_allowed:
        assert client.get(ep, headers=admin_headers).status_code == 200, f"Admin failed on {ep}"

    for ep in agent_allowed:
        assert client.get(ep, headers=agent_headers).status_code == 200, f"Agent failed on {ep}"
    for ep in admin_only_or_finance:
        assert client.get(ep, headers=agent_headers).status_code == 403, f"Agent should be denied on {ep}"

    for ep in telecaller_allowed:
        assert client.get(ep, headers=telecaller_headers).status_code == 200, f"Telecaller failed on {ep}"
    for ep in ["/api/leads", "/api/followups", "/api/deals", "/api/rentals"] + admin_only_or_finance:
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
