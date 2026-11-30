"""
Automated Tests for Seller Dropdown, Property Registration Workflow, and CORS Headers
Takees Estate CRM
"""

import pytest
from app.models.models import Property, Seller, User
from app.services.services import generate_sequential_code


@pytest.fixture
def existing_seller(db_session):
    seller = db_session.query(Seller).filter(Seller.phone == "+919988776655").first()
    if not seller:
        code = generate_sequential_code(db_session, "SLR", pad=4, start=1001)
        seller = Seller(
            id="slr-existing-test-01",
            code=code,
            name="Ravi Menon",
            phone="+919988776655",
            whatsapp="+919988776655",
            address="Kaloor, Kochi, Ernakulam",
            relationship_with_property="Owner",
            assigned_agent_id="test-admin-1",
        )
        db_session.add(seller)
        db_session.commit()
        db_session.refresh(seller)
    return seller


# ==================== SELLER DROPDOWN TESTS ====================

def test_get_sellers_returns_existing_sellers(client, admin_headers, existing_seller):
    response = client.get("/api/sellers?page_size=100", headers=admin_headers)
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert data["total"] >= 1
    seller_ids = [s["id"] for s in data["items"]]
    assert existing_seller.id in seller_ids


def test_get_sellers_search_by_name(client, admin_headers, existing_seller):
    response = client.get("/api/sellers?search=Ravi", headers=admin_headers)
    assert response.status_code == 200
    data = response.json()
    assert any(s["id"] == existing_seller.id for s in data["items"])


def test_get_sellers_search_empty_results(client, admin_headers):
    response = client.get("/api/sellers?search=NonExistentSellerXYZ999", headers=admin_headers)
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 0
    assert len(data["items"]) == 0


def test_get_sellers_telecaller_access(client, telecaller_headers, existing_seller):
    response = client.get("/api/sellers?page_size=50", headers=telecaller_headers)
    assert response.status_code == 200
    assert "items" in response.json()


# ==================== PROPERTY REGISTRATION TESTS ====================

def test_register_property_with_existing_seller(client, db_session, admin_headers, existing_seller):
    initial_seller_count = db_session.query(Seller).count()

    payload = {
        "mode": "existing-seller",
        "existing_seller_id": existing_seller.id,
        "property": {
            "title": "Riverside Villa Near Aluva",
            "type": "Villa",
            "category": "Residential",
            "district": "Ernakulam",
            "panchayath": "Aluva",
            "locality": "Bank Junction",
            "full_address": "House No 12, River Road, Aluva",
            "area_value": 15.5,
            "area_unit": "Cents",
            "bedrooms": 4,
            "bathrooms": 4,
            "road_connectivity": "14ft Concrete Road",
            "expected_price": 8500000,
            "description": "Luxurious riverside villa with scenic views and spacious parking.",
            "seller_relationship": "Owner",
            "status": "Available",
        },
    }

    response = client.post("/api/registration/seller-property", json=payload, headers=admin_headers)
    assert response.status_code == 201, f"Failed: {response.text}"
    data = response.json()

    # 1. Existing seller was used and not duplicated
    assert data["seller"]["id"] == existing_seller.id
    assert db_session.query(Seller).count() == initial_seller_count

    # 2. Property was created and linked to the existing seller
    created_prop = db_session.query(Property).filter(Property.id == data["property"]["id"]).first()
    assert created_prop is not None
    assert created_prop.seller_id == existing_seller.id
    assert created_prop.bedrooms == 4
    assert created_prop.bathrooms == 4
    assert created_prop.title == "Riverside Villa Near Aluva"


def test_register_property_with_new_seller(client, db_session, admin_headers):
    initial_seller_count = db_session.query(Seller).count()

    payload = {
        "mode": "new-seller",
        "seller": {
            "name": "Lakshmi Narayanan",
            "phone": "+919447012345",
            "whatsapp": "+919447012345",
            "address": "MG Road, Thrissur",
            "relationship_with_property": "Owner",
        },
        "property": {
            "title": "Commercial Plot in Thrissur Round",
            "type": "Commercial",
            "category": "Commercial",
            "district": "Thrissur",
            "panchayath": "Thrissur Corporation",
            "locality": "East Fort",
            "area_value": 8.0,
            "area_unit": "Cents",
            "road_connectivity": "Main Highway Access",
            "expected_price": 12000000,
            "description": "Prime commercial land suitable for retail showroom or clinic.",
            "seller_relationship": "Owner",
            "status": "Available",
        },
    }

    response = client.post("/api/registration/seller-property", json=payload, headers=admin_headers)
    assert response.status_code == 201
    data = response.json()

    # Seller was created
    assert db_session.query(Seller).count() == initial_seller_count + 1
    assert data["seller"]["name"] == "Lakshmi Narayanan"
    assert data["property"]["seller_id"] == data["seller"]["id"]


def test_register_property_rollback_on_failure(client, db_session, admin_headers):
    initial_seller_count = db_session.query(Seller).count()
    initial_prop_count = db_session.query(Property).count()

    # Missing existing_seller_id in existing-seller mode must fail validation
    payload = {
        "mode": "existing-seller",
        "existing_seller_id": "non-existent-seller-id-9999",
        "property": {
            "title": "Invalid Property",
            "type": "Land",
            "category": "Residential",
            "district": "Ernakulam",
            "panchayath": "Kochi",
            "locality": "Edappally",
            "area_value": 5,
            "area_unit": "Cents",
            "road_connectivity": "Tar Road",
            "expected_price": 5000000,
            "description": "Test",
            "seller_relationship": "Owner",
        },
    }

    response = client.post("/api/registration/seller-property", json=payload, headers=admin_headers)
    assert response.status_code in (400, 500)
    # Database counts remain unchanged
    assert db_session.query(Seller).count() == initial_seller_count
    assert db_session.query(Property).count() == initial_prop_count


# ==================== CORS ON PROPERTIES & ERROR RESPONSES ====================

def test_cors_preflight_on_properties_endpoint(client):
    headers = {
        "Origin": "https://teakeesestate-1.onrender.com",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    response = client.options("/api/properties?page_size=100", headers=headers)
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "https://teakeesestate-1.onrender.com"
    assert response.headers.get("access-control-allow-credentials") == "true"


def test_cors_headers_on_custom_domain(client):
    headers = {
        "Origin": "https://crm.testate.in",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    response = client.options("/api/properties", headers=headers)
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "https://crm.testate.in"
