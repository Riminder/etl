import pytest

from hrtech_etl.connectors.hrflow import WarehouseHrflowConnector
from hrtech_etl.core.auth import ApiKeyAuth
from hrtech_etl.core.pipeline import pull, push
from hrtech_etl.core.types import (
    Cursor,
    CursorMode,
    JobEventType,
    ProfileEventType,
    PushMode,
    Resource,
)
from hrtech_etl.formatters.base import build_mapping_formatter

RESOURCES = [Resource.JOB, Resource.PROFILE]


def make_connector(provider_key=None) -> WarehouseHrflowConnector:
    auth = ApiKeyAuth(
        base_url="https://api.hrflow.ai/v1", header_name="X-API-KEY", api_key="key"
    )
    return WarehouseHrflowConnector(auth=auth, provider_key=provider_key)


def written_keys(calls, resource):
    return {call[resource.value]["key"] for call in calls}


@pytest.mark.parametrize("resource", RESOURCES)
def test_pull_copies_every_item(hrflow_api, resource):
    cursor = Cursor(mode=CursorMode.UPDATED_AT)

    result = pull(resource, make_connector(), make_connector(), cursor, batch_size=2)

    assert result.end == "2024-01-03"
    assert written_keys(hrflow_api.updated, resource) == {"1", "2", "3"}
    assert hrflow_api.created == []
    assert hrflow_api.headers[0] == {"X-API-KEY": "key"}


@pytest.mark.parametrize("resource", RESOURCES)
def test_items_that_cannot_be_updated_are_created(hrflow_api, resource):
    hrflow_api.update_status = 400
    cursor = Cursor(mode=CursorMode.UPDATED_AT)

    pull(resource, make_connector(), make_connector(), cursor)

    assert written_keys(hrflow_api.created, resource) == {"1", "2", "3"}


@pytest.mark.parametrize("resource", RESOURCES)
def test_push_events_fetches_and_writes_items(hrflow_api, resource):
    origin = make_connector(provider_key="provider")
    payloads = [
        {
            "id": key,
            "type": f"{resource.value}.created",
            "data": {resource.value: {"id": key}},
        }
        for key in ("1", "unknown")
    ]
    events = [origin.parse_resource_event(resource, p) for p in payloads]

    result = push(
        resource,
        origin,
        make_connector(),
        PushMode.EVENTS,
        events=events,  # pyright: ignore[reportArgumentType]
        ignore_missing=False,
    )

    owner = "board_key" if resource == Resource.JOB else "source_key"
    assert hrflow_api.reads[0] == {owner: "provider", "key": "1"}
    assert written_keys(hrflow_api.updated, resource) == {"1"}
    assert result.skipped_missing == 1
    assert result.errors == [
        f"Missing {resource.value} for event unknown ({resource.value}_id=unknown)"
    ]


def test_push_profile_events_needs_a_provider_key():
    with pytest.raises(ValueError, match="source_key"):
        make_connector().actions.fetch_profiles_by_ids(["1"])


@pytest.mark.parametrize(
    "name", ["created", "updated", "deleted", "anything else is an upsert"]
)
def test_event_types(name):
    connector = make_connector()
    expected = name if name in ("created", "updated", "deleted") else "upserted"

    job_event = connector.parse_job_event(
        {
            "id": "1",
            "type": f"job.{name}",
            "timestamp": "2024-01-01T00:00:00",
            "data": {"job": {"id": "9"}},
        }
    )
    profile_event = connector.parse_profile_event(
        {"id": "1", "type": f"profile.{name}", "data": {"profile": {"id": "9"}}}
    )

    assert job_event is not None and profile_event is not None
    assert job_event.type == JobEventType(expected)
    assert job_event.occurred_at is not None
    assert profile_event.type == ProfileEventType(expected)


@pytest.mark.parametrize("resource", RESOURCES)
def test_malformed_events_are_ignored(resource):
    assert make_connector().parse_resource_event(resource, {"id": "1"}) is None


def test_mapping_formatter_builds_the_target_model(hrflow_api):
    fields = ["id", "key", "board_key", "board", "created_at", "updated_at"]
    mapping = [{"from": f, "to": f} for f in [*fields, "location", "text"]]
    formatter = build_mapping_formatter([*mapping, {"from": "text", "to": "name"}])
    cursor = Cursor(mode=CursorMode.UPDATED_AT)

    pull(Resource.JOB, make_connector(), make_connector(), cursor, formatter=formatter)

    assert hrflow_api.updated[0]["job"]["name"] == "text 1"


def test_formatter_must_return_a_model_or_a_dict(hrflow_api):
    cursor = Cursor(mode=CursorMode.UPDATED_AT)

    with pytest.raises(TypeError, match="unsupported type"):
        pull(
            Resource.JOB,
            make_connector(),
            make_connector(),
            cursor,
            formatter=lambda job: "text",  # pyright: ignore[reportArgumentType]
        )


def test_empty_mapping_means_no_formatter():
    assert build_mapping_formatter([]) is None
