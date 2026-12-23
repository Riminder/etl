import json
from typing import Any, Dict, List, Optional

import pytest
import requests

BASE_URL = "https://api.hrflow.ai/v1"


def make_item(kind: str, key: str, updated_at: str) -> Dict[str, Any]:
    item = {
        "id": key,
        "key": key,
        "created_at": updated_at,
        "updated_at": updated_at,
        "text": f"text {key}",
    }
    if kind == "job":
        specific = {"board_key": "board", "board": None, "name": f"job {key}"}
        return {**item, **specific, "location": {"text": "Paris"}}
    return {**item, "source_key": "source", "info": {"full_name": f"name {key}"}}


class FakeHrflowApi:
    """In-memory HrFlow API, plugged in place of requests.get/post/put."""

    def __init__(self) -> None:
        self.items: Dict[str, List[Dict[str, Any]]] = {
            kind: [make_item(kind, str(day), f"2024-01-0{day}") for day in (1, 2, 3)]
            for kind in ("job", "profile")
        }
        self.update_status = 200
        self.reads: List[Dict[str, Any]] = []
        self.headers: List[Dict[str, str]] = []
        self.updated: List[Dict[str, Any]] = []
        self.created: List[Dict[str, Any]] = []

    def _respond(self, status_code: int, data: Any = None) -> requests.Response:
        response = requests.Response()
        response.status_code = status_code
        response._content = json.dumps({"data": data}).encode()
        return response

    def get(
        self, url: str, headers: Dict[str, str], params: Dict[str, Any]
    ) -> requests.Response:
        self.reads.append(params)
        self.headers.append(headers)
        path = url.removeprefix(BASE_URL)
        if path in ("/storing/jobs", "/storing/profiles"):
            items = self.items[path.removeprefix("/storing/").removesuffix("s")]
            start = params.get("date_range_min") or ""
            page = [i for i in items if i["updated_at"] >= start][: params["limit"]]
            return self._respond(200, page)

        items = self.items[path.removeprefix("/").removesuffix("/indexing")]
        found: Optional[Dict[str, Any]] = next(
            (i for i in items if i["key"] == params["key"]), None
        )
        return self._respond(200 if found else 404, found)

    def put(
        self, url: str, headers: Dict[str, str], json: Dict[str, Any]
    ) -> requests.Response:
        self.updated.append(json)
        return self._respond(self.update_status)

    def post(
        self, url: str, headers: Dict[str, str], json: Dict[str, Any]
    ) -> requests.Response:
        self.created.append(json)
        return self._respond(201)


@pytest.fixture
def hrflow_api(monkeypatch: pytest.MonkeyPatch) -> FakeHrflowApi:
    api = FakeHrflowApi()
    monkeypatch.setattr(requests, "get", api.get)
    monkeypatch.setattr(requests, "put", api.put)
    monkeypatch.setattr(requests, "post", api.post)
    return api
