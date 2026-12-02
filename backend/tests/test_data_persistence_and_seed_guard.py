import pytest
import uuid

from app.core.config import settings


def test_seed_scripts_blocked_in_production(monkeypatch):
    """Both seed.py and seed_dev.py must refuse to run when ENVIRONMENT=production."""
    import app.seed as seed_mod
    import app.seed_dev as seed_dev_mod

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    with pytest.raises(RuntimeError, match="strictly forbidden in production"):
        seed_mod.run_seed()

    with pytest.raises(RuntimeError, match="strictly forbidden in production"):
        seed_dev_mod.seed()


def test_properties_sellers_leads_persist_and_respect_rbac(client, admin_headers, agent_headers):
    """
    Create seller, property, and lead via API, then verify they persist across
    subsequent GET requests (simulating page refresh) and respect Admin vs Agent RBAC.
    """
    unique = uuid.uuid4().hex[:6]

    # 1. Create Seller
    seller_resp = client.post(
        "/api/sellers",
        headers=admin_headers,
        json={
            "name": f"Persist Seller {unique}",
            "phone": f"+9198{unique[:8]}",
            "relationship_with_property": "Owner",
        },
    )
    assert seller_resp.status_code == 201, seller_resp.text
    seller_id = seller_resp.json()["id"]

    # 2. Create Property assigned to Admin (not Agent1)
    prop_resp = client.post(
        "/api/properties",
        headers=admin_headers,
        json={
            "title": f"Persist Property {unique}",
            "type": "House",
            "category": "Residential",
            "district": "Wayanad",
            "panchayath": "Kalpetta",
            "locality": "Kalpetta",
            "description": "Test property",
            "area_value": 10,
            "area_unit": "Cents",
            "expected_price": 4500000,
            "seller_id": seller_id,
            "status": "Available",
        },
    )
    assert prop_resp.status_code == 201, prop_resp.text
    prop_id = prop_resp.json()["id"]

    # 3. Create Lead
    lead_resp = client.post(
        "/api/leads",
        headers=admin_headers,
        json={
            "name": f"Persist Lead {unique}",
            "phone": f"+9197{unique[:8]}",
            "source": "Website",
            "preferred_type": "House",
            "budget_min": 3000000,
            "budget_max": 6000000,
        },
    )
    assert lead_resp.status_code == 201, lead_resp.text
    lead_id = lead_resp.json()["id"]

    # 4. Verify Admin sees all persisted records on fresh GETs with pagination
    props_list = client.get("/api/properties?page=1&page_size=100", headers=admin_headers)
    assert props_list.status_code == 200
    assert any(p["id"] == prop_id for p in props_list.json()["items"])

    sellers_list = client.get("/api/sellers?page=1&page_size=100", headers=admin_headers)
    assert sellers_list.status_code == 200
    assert any(s["id"] == seller_id for s in sellers_list.json()["items"])

    leads_list = client.get("/api/leads?page=1&page_size=100", headers=admin_headers)
    assert leads_list.status_code == 200
    assert any(l["id"] == lead_id for l in leads_list.json()["items"])

    # 5. Verify Agent1 does NOT see unassigned/admin-only property
    agent_props = client.get("/api/properties?page=1&page_size=100", headers=agent_headers)
    assert agent_props.status_code == 200
    assert not any(p["id"] == prop_id for p in agent_props.json()["items"])
