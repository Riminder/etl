import json

from typer.testing import CliRunner

import hrtech_etl.connectors.hrflow  # noqa: F401  (registers the connector)
from cli import app

CONNECTORS = ["--origin", "warehouse_hrflow", "--target", "warehouse_hrflow"]


def test_pull_prints_the_new_cursor(hrflow_api):
    where = [{"field": "board_key", "op": "in", "value": ["board"]}]
    having = [{"field": "key", "op": "eq", "value": "3"}]
    args = ["--where", json.dumps(where), "--having", json.dumps(having)]

    result = CliRunner().invoke(app, ["pull-cmd", *CONNECTORS, *args])

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["end"] == "2024-01-03"
    assert hrflow_api.reads[0]["board_keys"] == '["board"]'
    assert [call["job"]["key"] for call in hrflow_api.updated] == ["3", "3"]


def test_pull_dry_run_with_a_formatter_writes_nothing(hrflow_api):
    args = ["--dry-run", "--formatter", "copy.copy"]

    result = CliRunner().invoke(app, ["pull-cmd", *CONNECTORS, *args])

    assert result.exit_code == 0, result.output
    assert hrflow_api.updated == []


def test_push_says_it_is_not_implemented():
    result = CliRunner().invoke(app, ["push-cmd", *CONNECTORS])

    assert "not implemented" in result.output
