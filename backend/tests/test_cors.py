"""
Tests for CORS Preflight and Production Origin Handling
Takees Estate CRM
"""

import pytest
from starlette.testclient import TestClient
from app.main import app
from app.core.config import Settings


def test_cors_preflight_allowed_origin():
    client = TestClient(app)
    headers = {
        "Origin": "https://teakeesestate-1.onrender.com",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    response = client.options("/api/admin/property-submissions/", headers=headers)
    assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
    assert response.headers.get("access-control-allow-origin") == "https://teakeesestate-1.onrender.com"
    assert response.headers.get("access-control-allow-credentials") == "true"
    allowed_headers = response.headers.get("access-control-allow-headers", "").lower()
    assert "authorization" in allowed_headers
    assert "content-type" in allowed_headers


def test_cors_preflight_disallowed_origin():
    client = TestClient(app)
    headers = {
        "Origin": "https://unauthorized-origin.com",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    response = client.options("/api/admin/property-submissions/", headers=headers)
    assert response.status_code == 400
    assert "Disallowed CORS origin" in response.text


def test_cors_health_check_works():
    client = TestClient(app)
    response = client.get(
        "/api/health",
        headers={"Origin": "https://teakeesestate-1.onrender.com"}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers.get("access-control-allow-origin") == "https://teakeesestate-1.onrender.com"
    assert response.headers.get("access-control-allow-credentials") == "true"


def test_cors_admin_submissions_requires_auth():
    client = TestClient(app)
    # GET request without authorization token must be 401 Unauthorized with CORS headers
    response = client.get(
        "/api/admin/property-submissions/",
        headers={"Origin": "https://teakeesestate-1.onrender.com"}
    )
    assert response.status_code == 401
    assert response.headers.get("access-control-allow-origin") == "https://teakeesestate-1.onrender.com"
    assert response.headers.get("access-control-allow-credentials") == "true"


def test_cors_unhandled_500_allowed_origin():
    """Ensure unhandled 500 server errors mirror allowed origin and credentials."""
    # Register temporary test crash route
    @app.get("/api/test-cors-crash-endpoint")
    def crash_route():
        raise RuntimeError("Simulated production database error")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get(
        "/api/test-cors-crash-endpoint",
        headers={"Origin": "https://teakeesestate-1.onrender.com"}
    )
    assert response.status_code == 500
    assert response.headers.get("access-control-allow-origin") == "https://teakeesestate-1.onrender.com"
    assert response.headers.get("access-control-allow-credentials") == "true"
    assert response.headers.get("vary") == "Origin"
    assert response.json()["detail"] == "An internal server error occurred."


def test_cors_unhandled_500_disallowed_origin():
    """Ensure unhandled 500 server errors do NOT reflect arbitrary or untrusted origins."""
    client = TestClient(app, raise_server_exceptions=False)
    response = client.get(
        "/api/test-cors-crash-endpoint",
        headers={"Origin": "https://malicious-untrusted-origin.com"}
    )
    assert response.status_code == 500
    assert "access-control-allow-origin" not in response.headers
    assert response.headers.get("access-control-allow-credentials") is None
    assert response.json()["detail"] == "An internal server error occurred."


def test_cors_parser_edge_cases():
    # 1. JSON array with double quotes
    s1 = Settings(CORS_ORIGINS='["https://app.render.com", "https://crm.testate.in"]')
    assert s1.CORS_ORIGINS == ["https://app.render.com", "https://crm.testate.in"]

    # 2. Python single-quoted list string
    s2 = Settings(CORS_ORIGINS="['https://app.render.com', 'https://crm.testate.in']")
    assert s2.CORS_ORIGINS == ["https://app.render.com", "https://crm.testate.in"]

    # 3. Comma-separated list with extra whitespace
    s3 = Settings(CORS_ORIGINS="https://app.render.com,  https://crm.testate.in  ")
    assert s3.CORS_ORIGINS == ["https://app.render.com", "https://crm.testate.in"]

    # 4. Trailing slashes stripped automatically
    s4 = Settings(CORS_ORIGINS='["https://app.render.com/"]')
    assert s4.CORS_ORIGINS == ["https://app.render.com"]

    # 5. Wildcard
    s5 = Settings(CORS_ORIGINS="*")
    assert s5.CORS_ORIGINS == ["*"]
