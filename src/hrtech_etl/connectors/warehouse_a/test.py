# src/hrtech_etl/connectors/warehouse_a/test.py
from datetime import datetime
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from hrtech_etl.connectors.warehouse_a import WarehouseAConnector
from hrtech_etl.connectors.warehouse_a.actions import WarehouseAActions
from hrtech_etl.connectors.warehouse_a.models import WarehouseAJob, WarehouseAProfile
from hrtech_etl.core.auth import BaseAuth
from hrtech_etl.core.pipeline import pull
from hrtech_etl.core.registry import ConnectorMeta, register_connector
from hrtech_etl.core.types import Cursor, CursorMode, PushMode, Resource, WarehouseType

# ---------------------------------------------------------------------------
# Dummy implementations (shared between direct connector tests & API tests)
# ---------------------------------------------------------------------------


class DummyAuth(BaseAuth):
    """Auth that does nothing (used for tests)."""

    base_url: str = "https://dummy"

    def as_headers(self) -> Dict[str, str]:
        return {}


class DummyActions(WarehouseAActions):
    """
    Dummy WarehouseAActions for tests.

    - fetch_* returns in-memory data (no HTTP)
    - upsert_* are no-ops
    """

    def fetch_jobs(self, params: Dict[str, Any]) -> List[WarehouseAJob]:
        now = datetime(2024, 1, 1)
        job = WarehouseAJob(
            job_id="job-1",
            title="Engineer",
            created_at=now,
            updated_at=now,
            payload={},
        )
        return [job]

    def upsert_jobs(self, jobs: List[WarehouseAJob]) -> None:
        # No-op in tests
        return None

    def fetch_jobs_by_ids(self, job_ids: List[str]) -> List[WarehouseAJob]:
        # For push(EVENTS) tests you can implement something similar here if needed
        return []

    def fetch_profiles(self, params: Dict[str, Any]) -> List[WarehouseAProfile]:
        now = datetime(2024, 1, 1)
        profile = WarehouseAProfile(
            profile_id="profile-1",
            full_name="John Doe",
            created_at=now,
            updated_at=now,
            payload={},
        )
        return [profile]

    def upsert_profiles(self, profiles: List[WarehouseAProfile]) -> None:
        # No-op in tests
        return None

    def fetch_profiles_by_ids(self, profile_ids: List[str]) -> List[WarehouseAProfile]:
        return []


def _build_test_connector() -> WarehouseAConnector:
    """
    Factory used only in tests.

    Returns a WarehouseAConnector wired with DummyAuth + DummyActions
    so that FastAPI endpoints can run without external dependencies.
    """
    connector = WarehouseAConnector(auth=DummyAuth())
    connector.actions = DummyActions(auth=connector.auth)
    return connector


# Register a dedicated test connector name to avoid clashing with the default one.
register_connector(
    ConnectorMeta(
        name="warehouse_a_test",
        label="Warehouse A (test)",
        warehouse_type=WarehouseType.JOBBOARD,
        job_model="hrtech_etl.connectors.warehouse_a.models.WarehouseAJob",
        profile_model="hrtech_etl.connectors.warehouse_a.models.WarehouseAProfile",
        connector_path="hrtech_etl.connectors.warehouse_a.WarehouseAConnector",
    ),
    factory=_build_test_connector,
)

# Build FastAPI test client (once for all tests in this module)
app = create_app()
client = TestClient(app)


# ---------------------------------------------------------------------------
# Direct connector + pipeline tests (no FastAPI)
# ---------------------------------------------------------------------------


def test_pull_jobs_basic():
    """
    Basic end-to-end pull using WarehouseAConnector + DummyActions,
    without going through the FastAPI layer.
    """
    origin = _build_test_connector()
    target = _build_test_connector()

    cursor = Cursor(mode=CursorMode.UPDATED_AT, start=None, sort_by="asc")

    new_cursor = pull(
        resource=Resource.JOB,
        origin=origin,
        target=target,
        cursor=cursor,
    )

    assert new_cursor.mode == CursorMode.UPDATED_AT
    # DummyActions returns a single job whose updated_at is used as end
    assert new_cursor.end is not None


# ---------------------------------------------------------------------------
# FastAPI API tests (integration through /api/ endpoints)
# ---------------------------------------------------------------------------


def test_api_connectors_lists_warehouse_a_test():
    """The /api/connectors endpoint should list our test connector."""
    resp = client.get("/api/connectors")
    assert resp.status_code == 200

    connectors = resp.json()
    names = {c["name"] for c in connectors}
    assert "warehouse_a_test" in names


def test_api_run_pull_jobs_with_test_connector():
    """
    /api/run/pull should be able to execute a pull using warehouse_a_test
    and return a valid Cursor payload.
    """
    payload: Dict[str, Any] = {
        "resource": "job",
        "origin": "warehouse_a_test",
        "target": "warehouse_a_test",
        "cursor": {
            "mode": "updated_at",
            "start": None,
            "end": None,
            "sort_by": "asc",
        },
        "where": [],  # no prefilters
        "having": [],  # no postfilters
        "formatter": None,  # use unified path
        "formatter_id": None,  # not used here but present in schema
        "batch_size": 10,
        "dry_run": False,
    }

    resp = client.post("/api/run/pull", json=payload)
    assert resp.status_code == 200

    data = resp.json()
    # cursor schema: {mode, start, end, sort_by}
    assert data["mode"] == "updated_at"
    # since DummyActions returns one job with updated_at set, end must not be None
    assert data["end"] is not None


def test_api_run_push_resources_jobs_with_test_connector():
    """
    /api/run/push in RESOURCES mode using warehouse_a_test.
    """
    now = datetime(2024, 1, 1).isoformat()

    # minimal native WarehouseAJob payload matching the model
    resources: List[Dict[str, Any]] = [
        {
            "job_id": "job-1",
            "title": "Engineer",
            "created_at": now,
            "updated_at": now,
            "payload": {},
        }
    ]

    payload: Dict[str, Any] = {
        "resource": "job",
        "origin": "warehouse_a_test",
        "target": "warehouse_a_test",
        "mode": PushMode.RESOURCES.value,  # "resources"
        "events": None,
        "resources": resources,
        "having": [],
        "formatter": None,
        "batch_size": 100,
        "dry_run": False,
    }

    resp = client.post("/api/run/push", json=payload)
    assert resp.status_code == 200

    result = resp.json()
    assert result["total_resources_fetched"] == 1
    assert result["total_resources_pushed"] == 1
    assert result["skipped_missing"] == 0
    assert result["skipped_having"] == 0


def test_pull_profiles_keeps_the_name():
    origin = _build_test_connector()
    profiles, next_cursor = origin.read_profiles_batch()

    unified = origin.to_unified_profile(profiles[0])

    assert next_cursor == "2024-01-01T00:00:00"
    assert origin.from_unified_profile(unified) == profiles[0]
    assert origin.get_profile_id(profiles[0]) == "profile-1"


def test_events_are_parsed():
    connector = _build_test_connector()
    raw_job = {"id": "1", "type": "job.deleted", "data": {"job": {"id": "9"}}}
    raw_profile = {"id": "1", "type": "profile.x", "data": {"profile": {"id": "9"}}}

    job_event = connector.parse_job_event(raw_job)
    profile_event = connector.parse_profile_event(raw_profile)

    assert job_event is not None and job_event.type.value == "deleted"
    assert profile_event is not None and profile_event.type.value == "upserted"
    assert connector.parse_job_event(raw_profile) is None
    assert connector.parse_profile_event(raw_job) is None


@pytest.mark.parametrize("resource", [Resource.JOB, Resource.PROFILE])
def test_write_converts_unified_items_to_native(monkeypatch, resource):
    connector = _build_test_connector()
    natives, _ = connector.read_resources_batch(resource)
    if resource == Resource.JOB:
        unified = connector.to_unified_job(natives[0])
    else:
        unified = connector.to_unified_profile(natives[0])
    written: List[Any] = []
    monkeypatch.setattr(
        DummyActions,
        f"upsert_{resource.value}s",
        lambda self, items: written.extend(items),
    )

    connector.write_resources_batch(resource, [unified])
    connector.write_resources_batch(resource, natives)
    connector.write_resources_batch(resource, [])

    assert written == [*natives, *natives]
    with pytest.raises(TypeError, match="Unsupported"):
        connector.write_resources_batch(resource, ["not a model"])
