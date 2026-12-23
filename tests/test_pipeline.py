import json
from typing import Any, Dict, List

import pytest
import requests

from hrtech_etl.connectors.hrflow import (
    WarehouseHrflowActions,
    WarehouseHrflowConnector,
    WarehouseHrflowJob,
)
from hrtech_etl.core.auth import ApiKeyAuth, build_auth_from_payload
from hrtech_etl.core.models import UnifiedJobEvent
from hrtech_etl.core.pipeline import pull, push
from hrtech_etl.core.types import (
    Condition,
    Cursor,
    CursorMode,
    JobEventType,
    Operator,
    PushMode,
    Resource,
)


class Response:
    def __init__(self, status_code: int):
        self.status_code = status_code


class InMemoryActions(WarehouseHrflowActions):
    """Mimics a backend with an inclusive date_range_min and a limit."""

    jobs: List[WarehouseHrflowJob] = []
    requests: List[Dict[str, Any]] = []
    updated: List[str] = []
    created: List[str] = []
    update_status: int = 200

    def fetch_jobs(self, params: Dict[str, Any]) -> List[WarehouseHrflowJob]:
        self.requests.append(params)
        assert len(self.requests) < 20, "pull() does not terminate"
        start = params.get("date_range_min") or ""
        return [j for j in self.jobs if j.updated_at >= start][: params["limit"]]

    def fetch_jobs_by_ids(self, job_ids: List[str]) -> List[WarehouseHrflowJob]:
        return [j for j in self.jobs if j.key in job_ids]

    def update_jobs(self, jobs: List[WarehouseHrflowJob]) -> List[Any]:
        self.updated.extend(j.key for j in jobs)
        return [Response(self.update_status) for _ in jobs]

    def create_jobs(self, jobs: List[WarehouseHrflowJob]) -> List[Any]:
        self.created.extend(j.key for j in jobs)
        return [Response(201) for _ in jobs]


def make_auth(api_key: str = "key") -> ApiKeyAuth:
    return ApiKeyAuth(
        base_url="https://dummy/", header_name="X-API-KEY", api_key=api_key
    )


def make_job(key: str, updated_at: str) -> WarehouseHrflowJob:
    return WarehouseHrflowJob.model_validate(
        {
            "id": key,
            "key": key,
            "board_key": "board",
            "board": None,
            "created_at": updated_at,
            "updated_at": updated_at,
            "name": f"job {key}",
            "location": {"text": "Paris"},
            "text": "text",
        }
    )


def make_connector(**fields: Any) -> tuple[WarehouseHrflowConnector, InMemoryActions]:
    connector = WarehouseHrflowConnector(auth=make_auth())
    actions = InMemoryActions(auth=connector.auth, **fields)
    connector.actions = actions
    return connector, actions


def pull_jobs(origin, target, **kwargs: Any) -> Cursor:
    kwargs.setdefault("cursor", Cursor(mode=CursorMode.UPDATED_AT))
    return pull(resource=Resource.JOB, origin=origin, target=target, **kwargs)


FIVE_JOBS = [make_job(str(day), f"2024-01-0{day}") for day in range(1, 6)]


def test_pull_reads_every_page_then_stops():
    origin, origin_actions = make_connector(jobs=FIVE_JOBS)
    target, target_actions = make_connector()

    cursor = pull_jobs(origin, target, batch_size=2)

    assert set(target_actions.updated) == {"1", "2", "3", "4", "5"}
    assert cursor.start is None
    assert cursor.end == "2024-01-05"
    starts = [r.get("date_range_min") for r in origin_actions.requests]
    assert starts == [
        None,
        "2024-01-02",
        "2024-01-03",
        "2024-01-04",
        "2024-01-05",
    ]


def test_pull_keeps_the_cursor_when_nothing_is_new():
    origin, _ = make_connector()
    target, _ = make_connector()

    start = Cursor(mode=CursorMode.UPDATED_AT, start="2024-01-05")

    assert pull_jobs(origin, target, cursor=start).end == "2024-01-05"


def test_pull_continues_after_a_page_fully_removed_by_having():
    origin, _ = make_connector(jobs=FIVE_JOBS)
    target, target_actions = make_connector()
    having = [Condition(field="key", op=Operator.EQ, value="5")]

    pull_jobs(origin, target, having=having, batch_size=2)

    assert set(target_actions.updated) == {"5"}


def test_pull_fails_when_a_full_page_shares_one_cursor_value():
    jobs = [make_job(str(i), "2024-01-01") for i in range(3)]
    origin, _ = make_connector(jobs=jobs)
    target, _ = make_connector()

    with pytest.raises(ValueError, match="increase batch_size"):
        pull_jobs(origin, target, batch_size=2)


def test_pull_stops_when_the_last_item_has_no_cursor_value():
    job = FIVE_JOBS[0].model_copy(update={"created_at": None})
    origin, origin_actions = make_connector(jobs=[job])
    target, target_actions = make_connector()

    cursor = pull_jobs(origin, target, cursor=Cursor(mode=CursorMode.CREATED_AT))

    assert target_actions.updated == ["1"]
    assert len(origin_actions.requests) == 1
    assert cursor.end is None


def test_pull_dry_run_writes_nothing():
    origin, _ = make_connector(jobs=FIVE_JOBS)
    target, target_actions = make_connector()

    pull_jobs(origin, target, dry_run=True)

    assert target_actions.updated == []


def test_hrflow_creates_jobs_that_cannot_be_updated():
    origin, _ = make_connector(jobs=FIVE_JOBS[:1])
    target, target_actions = make_connector(update_status=400)

    pull_jobs(origin, target)

    assert set(target_actions.created) == {"1"}


def test_changing_auth_updates_the_actions():
    connector = WarehouseHrflowConnector(auth=make_auth("old"))
    connector.auth = build_auth_from_payload(
        {
            "auth_type": "api_key",
            "base_url": "https://dummy",
            "header_name": "X-API-KEY",
            "api_key": "new",
        },
        connector.auth,
    )

    assert connector.actions.auth.build_headers() == {"X-API-KEY": "new"}


def test_hrflow_parses_job_events():
    connector = WarehouseHrflowConnector(auth=make_auth())
    event = connector.parse_job_event(
        {"id": "1", "type": "job.created", "data": {"job": {"id": "9"}}}
    )

    assert event is not None
    assert event.job_id == "9"


def push_job_events(origin, target, *job_ids: str):
    events = [
        UnifiedJobEvent(event_id=i, job_id=i, type=JobEventType.CREATED)
        for i in job_ids
    ]
    return push(
        resource=Resource.JOB,
        origin=origin,
        target=target,
        mode=PushMode.EVENTS,
        events=events,
    )


def test_hrflow_push_events_fetches_jobs_from_the_provider(monkeypatch):
    def fake_get(url, headers, params):
        assert url == "https://dummy/job/indexing"
        assert params["board_key"] == "board"
        found = params["key"] == "1"
        response = requests.Response()
        response.status_code = 200 if found else 404
        response._content = json.dumps({"data": FIVE_JOBS[0].model_dump()}).encode()
        return response

    monkeypatch.setattr(requests, "get", fake_get)
    origin = WarehouseHrflowConnector(auth=make_auth(), provider_key="board")
    origin.auth = make_auth("new")
    target, target_actions = make_connector()

    result = push_job_events(origin, target, "1", "unknown")

    assert result.errors == []
    assert result.skipped_missing == 1
    assert target_actions.updated == ["1"]


def test_hrflow_push_events_reports_a_missing_provider_key():
    origin = WarehouseHrflowConnector(auth=make_auth())
    target, _ = make_connector()

    result = push_job_events(origin, target, "1")

    assert result.errors == [
        "provider_key (board_key) is required to fetch jobs by IDs"
    ]


@pytest.mark.parametrize("mode", list(PushMode))
def test_push_needs_the_input_of_its_mode(mode):
    origin, _ = make_connector()

    with pytest.raises(ValueError, match=f"requires `{mode.value}`"):
        push(resource=Resource.JOB, origin=origin, target=origin, mode=mode)


def test_push_events_applies_having():
    origin, _ = make_connector(jobs=FIVE_JOBS)
    target, target_actions = make_connector()
    events = [
        UnifiedJobEvent(event_id=i, job_id=i, type=JobEventType.CREATED)
        for i in ("1", "2")
    ]

    result = push(
        resource=Resource.JOB,
        origin=origin,
        target=target,
        mode=PushMode.EVENTS,
        events=events,
        having=[Condition(field="key", op=Operator.EQ, value="2")],
    )

    assert result.skipped_having == 1
    assert target_actions.updated == ["2"]
