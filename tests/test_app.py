import json

import pytest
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


HRFLOW = {"origin": "warehouse_hrflow", "target": "warehouse_hrflow"}
AUTH = {
    "auth_type": "api_key",
    "base_url": "https://api.hrflow.ai/v1",
    "header_name": "X-API-KEY",
    "api_key": "from the request",
}
MAPPING = [
    {"from": field, "to": field}
    for field in (
        "id",
        "key",
        "board_key",
        "board",
        "created_at",
        "updated_at",
        "name",
        "location",
        "text",
    )
]
JOB_EVENT = {"event_id": "1", "job_id": "1", "type": "created"}


def build_formatter() -> str:
    body = {**HRFLOW, "resource": "job", "mapping": MAPPING}
    return client.post("/api/formatters/build", json=body).json()["formatter_id"]


def run_playground(**form):
    data = {**HRFLOW, "action": "run", "resource": "job", **form}
    response = client.post("/playground", data=data)
    assert response.status_code == 200
    return response.text


@pytest.mark.parametrize("mode, included", [("api", True), ("playground", False)])
def test_mode_selects_the_routers(monkeypatch, mode, included):
    monkeypatch.setenv("mode", mode)
    mode_client = TestClient(create_app())

    api_status = mode_client.get("/api/connectors").status_code
    playground_status = mode_client.get("/playground").status_code

    assert (api_status == 200) is included
    assert (playground_status == 200) is not included


@pytest.mark.parametrize("resource", ["job", "profile"])
def test_schemas_can_list_only_prefilterable_fields(resource):
    for origin in ("warehouse_hrflow", "unified"):
        url = f"/api/schema/{origin}/{resource}"
        every_field = client.get(url).json()
        prefilterable = client.get(url, params={"only_prefilterable": True}).json()

        assert 0 < len(prefilterable) < len(every_field)
        assert all(field["prefilter"]["operators"] for field in prefilterable)


@pytest.mark.parametrize("url", ["/api/schema/unknown/job", "/api/schema/auth/unknown"])
def test_schema_of_an_unknown_connector(url):
    assert client.get(url).status_code == 404


def test_run_pull_uses_the_auth_of_the_request(hrflow_api):
    body = {
        **HRFLOW,
        "resource": "job",
        "cursor": {"mode": "updated_at"},
        "origin_auth": AUTH,
        "target_auth": AUTH,
        "formatter": "copy.copy",
    }

    response = client.post("/api/run/pull", json=body)

    assert response.json()["end"] == "2024-01-03"
    assert hrflow_api.headers[0]["X-API-KEY"] == "from the request"
    assert len(hrflow_api.updated) == 4


@pytest.mark.parametrize("resource", ["job", "profile"])
def test_run_push_resources(hrflow_api, resource):
    body = {
        **HRFLOW,
        "resource": resource,
        "mode": "resources",
        "origin_auth": AUTH,
        "target_auth": AUTH,
        "resources": hrflow_api.items[resource],
        "having": [{"field": "key", "op": "in", "value": ["1", "2"]}],
        "formatter": "copy.copy",
    }

    result = client.post("/api/run/push", json=body).json()

    assert result["total_resources_pushed"] == 2
    assert result["skipped_having"] == 1
    assert [c[resource]["key"] for c in hrflow_api.updated] == ["1", "2"]


def test_formatter_can_be_read_back():
    formatter_id = build_formatter()

    stored = client.get(f"/api/formatters/{formatter_id}").json()

    assert stored["mapping"][0] == {"from": "id", "to": "id"}
    assert client.get("/api/formatters/unknown").status_code == 404


def test_run_pull_and_push_with_a_stored_formatter(hrflow_api):
    formatter_id = build_formatter()
    pull_cfg = {**HRFLOW, "resource": "job", "cursor": {"mode": "updated_at"}}
    push_cfg = {
        **HRFLOW,
        "resource": "job",
        "mode": "resources",
        "resources": hrflow_api.items["job"],
    }

    for operation, cfg in (("pull", pull_cfg), ("push", push_cfg)):
        hrflow_api.updated.clear()
        url = f"/api/run/{operation}_with_formatter"

        response = client.post(url, json={"formatter_id": formatter_id, "cfg": cfg})
        assert response.status_code == 200
        assert {c["job"]["key"] for c in hrflow_api.updated} == {"1", "2", "3"}

        unknown = {"formatter_id": "unknown", "cfg": cfg}
        assert client.post(url, json=unknown).status_code == 404
        mismatch = {"formatter_id": formatter_id, "cfg": {**cfg, "resource": "profile"}}
        assert client.post(url, json=mismatch).status_code == 400


def test_debug_params_for_profiles_and_unknown_connectors():
    body = {
        "connector": "warehouse_hrflow",
        "resource": "profile",
        "cursor": {"mode": "created_at", "start": "2024-01-01"},
    }

    params = client.post("/api/debug/connector_params", json=body).json()["params"]
    assert params["date_range_min"] == "2024-01-01"

    unknown = {**body, "connector": "unknown"}
    assert client.post("/api/debug/connector_params", json=unknown).status_code == 404


def test_playground_pull(hrflow_api):
    form = {
        "origin_auth_api_key": "typed",
        "origin_auth_extra_headers": '{"X-USER-EMAIL": "typed"}',
        "pre_field_0": "board_key",
        "pre_op_0": "in",
        "pre_value_0": "a, b",
        "pre_field_1": "name",
        "pre_op_1": "contains",
        "pre_value_1": "data",
        "post_field_0": "key",
        "post_op_0": "eq",
        "post_value_0": "1",
    }

    page = run_playground(**form)

    assert "[PULL] ETL completed" in page
    assert hrflow_api.headers[0]["X-API-Key"] == "typed"
    assert hrflow_api.headers[0]["X-USER-EMAIL"] == "typed"
    assert hrflow_api.reads[0]["board_keys"] == '["a", "b"]'
    assert hrflow_api.reads[0]["keywords"] == "data"
    assert [c["job"]["key"] for c in hrflow_api.updated] == ["1"]


def test_playground_reports_an_incomplete_mapping(hrflow_api):
    page = run_playground(mapping_from_0="key", mapping_to_0="key")

    assert "ValidationError" in page
    assert hrflow_api.updated == []


@pytest.mark.parametrize("resource", ["job", "profile"])
def test_playground_push_resources(hrflow_api, resource):
    page = run_playground(
        operation="push",
        resource=resource,
        resources_json=json.dumps(hrflow_api.items[resource]),
    )

    assert "pushed=3" in page


def test_playground_push_events_reports_missing_items(hrflow_api):
    page = run_playground(
        operation="push", push_mode="events", events_json=json.dumps([JOB_EVENT])
    )

    assert "total_events=1" in page
    assert "pushed=0" in page


@pytest.mark.parametrize("mode", ["resources", "events"])
@pytest.mark.parametrize(
    "raw, message",
    [
        ("", "No {mode} provided"),
        ("{", "Invalid JSON in {mode}_json"),
        ("{}", "{mode}_json must be a JSON array"),
        ("[1]", "must be a JSON object"),
    ],
)
def test_playground_reports_invalid_push_input(mode, raw, message):
    page = run_playground(operation="push", push_mode=mode, **{f"{mode}_json": raw})

    assert message.format(mode=mode) in page


def test_playground_rejects_unknown_choices():
    assert "Unknown operation" in run_playground(operation="unknown")
    assert "Unknown push_mode" in run_playground(operation="push", push_mode="unknown")
    unknown = client.post("/playground", data={"origin": "unknown"})
    assert unknown.status_code == 400
