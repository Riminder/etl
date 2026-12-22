from fastapi.testclient import TestClient

import hrtech_etl.connectors.hrflow  # noqa: F401  (registers the connector)
from app.main import create_app

client = TestClient(create_app())


def test_auth_schema_lists_the_connector_auth_fields():
    fields = client.get("/api/schema/auth/warehouse_hrflow").json()

    names = [field["name"] for field in fields]
    assert names == ["base_url", "extra_headers", "header_name", "api_key"]


def test_unified_schema_is_reachable():
    response = client.get("/api/schema/unified/job")

    assert response.status_code == 200
    assert "board_key" in [field["name"] for field in response.json()]


def test_debug_params_translate_where_and_cursor():
    response = client.post(
        "/api/debug/connector_params",
        json={
            "connector": "warehouse_hrflow",
            "resource": "job",
            "cursor": {"mode": "updated_at", "start": "2024-01-01"},
            "where": [
                {"field": "board_key", "op": "in", "value": ["a", "b"]},
                {"field": "name", "op": "contains", "value": ["data", "ml"]},
            ],
        },
    )

    params = response.json()["params"]
    assert params["board_keys"] == '["a", "b"]'
    assert params["keywords"] == "(data OR ml)"
    assert params["date_range_min"] == "2024-01-01"


def test_playground_renders_and_accepts_the_form():
    assert client.get("/playground").status_code == 200

    form = {"origin": "warehouse_hrflow", "origin_auth_api_key": "new"}
    assert client.post("/playground", data=form).status_code == 200
