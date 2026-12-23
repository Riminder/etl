from datetime import datetime

import pytest

from hrtech_etl.connectors.hrflow.models import WarehouseHrflowJob
from hrtech_etl.connectors.warehouse_a.models import WarehouseAJob
from hrtech_etl.core.expressions import ConditionBuilder, Prefilter
from hrtech_etl.core.types import Condition, Cursor, CursorMode, Operator
from hrtech_etl.core.utils import apply_postfilters, build_connector_params

NOW = datetime(2024, 1, 2)
JOB = WarehouseAJob(job_id="b", title="Data Engineer", created_at=NOW, updated_at=NOW)


def build_params(resource_cls, where=None, cursor=None):
    return build_connector_params(
        resource_cls=resource_cls,
        where=where,
        cursor=cursor,
        sort_by_unified=None,
        sort_param_name=None,
    )


@pytest.mark.parametrize("name", ["eq", "gt", "gte", "lt", "lte", "contains"])
def test_condition_builder_operators(name):
    condition = getattr(ConditionBuilder("field"), name)("value")

    assert condition == Condition(field="field", op=Operator(name), value="value")


def test_prefilter_builds_in_conditions_as_lists():
    condition = Prefilter(WarehouseHrflowJob, "board_key").in_(("a", "b"))

    assert condition == Condition(field="board_key", op=Operator.IN, value=["a", "b"])


def test_prefilter_rejects_what_the_model_does_not_allow():
    with pytest.raises(ValueError, match="'gt' is not allowed on field 'title'"):
        Prefilter(WarehouseAJob, "title").gt("a")
    with pytest.raises(ValueError, match="not eligible"):
        Prefilter(WarehouseAJob, "payload")
    with pytest.raises(AttributeError, match="no field 'unknown'"):
        Prefilter(WarehouseAJob, "unknown")


@pytest.mark.parametrize(
    "field, op, value, kept",
    [
        ("job_id", Operator.EQ, "b", True),
        ("job_id", Operator.EQ, "a", False),
        ("job_id", Operator.GT, "a", True),
        ("job_id", Operator.GT, "b", False),
        ("job_id", Operator.GTE, "b", True),
        ("job_id", Operator.LT, "c", True),
        ("job_id", Operator.LT, "b", False),
        ("job_id", Operator.LTE, "b", True),
        ("job_id", Operator.IN, ["a", "b"], True),
        ("job_id", Operator.IN, None, False),
        ("title", Operator.CONTAINS, "Engineer", True),
        ("title", Operator.CONTAINS, "engineer", False),
        ("unknown", Operator.GT, "a", False),
    ],
)
def test_postfilters(field, op, value, kept):
    conditions = [Condition(field=field, op=op, value=value)]

    assert apply_postfilters([JOB], conditions) == ([JOB] if kept else [])


def test_eq_becomes_a_plain_param():
    where = [Condition(field="reference", op=Operator.EQ, value="ref")]

    assert build_params(WarehouseHrflowJob, where) == {"reference": "ref"}


def test_in_uses_the_binding_or_a_default_name():
    bound = [Condition(field="board_key", op=Operator.IN, value="a")]
    unbound = [Condition(field="job_id", op=Operator.IN, value=["a", "b"])]

    assert build_params(WarehouseHrflowJob, bound) == {"board_keys": '["a"]'}
    assert build_params(WarehouseAJob, unbound) == {"job_id__in": ["a", "b"]}


def test_contains_joins_the_fields_sharing_a_search_param():
    where = [
        Condition(field="name", op=Operator.CONTAINS, value=["data", "ml"]),
        Condition(field="text", op=Operator.CONTAINS, value="python"),
        Condition(field="url", op=Operator.CONTAINS, value="not searchable"),
    ]

    assert build_params(WarehouseHrflowJob, where) == {
        "keywords": "((data OR ml) AND python)"
    }


@pytest.mark.parametrize(
    "sort_by, params",
    [
        ("asc", {"created_at_min": "1", "created_at_max": "9"}),
        ("desc", {"created_at_max": "1", "created_at_min": "9"}),
    ],
)
def test_cursor_bounds_follow_the_sort_direction(sort_by, params):
    cursor = Cursor(mode=CursorMode.CREATED_AT, start="1", end="9", sort_by=sort_by)

    assert build_params(WarehouseAJob, cursor=cursor) == params


@pytest.mark.parametrize("bound", ["start", "end"])
def test_cursor_rejects_an_unknown_direction(bound):
    cursor = Cursor.model_validate(
        {"mode": "created_at", bound: "1", "sort_by": "sideways"}
    )

    with pytest.raises(ValueError, match="Unknown cursor.sort_by direction"):
        build_params(WarehouseAJob, cursor=cursor)


def test_cursor_mode_must_exist_on_the_model():
    cursor = Cursor(mode=CursorMode.UID, start="1")

    with pytest.raises(ValueError, match="No field with cursor='uid'"):
        build_params(WarehouseHrflowJob, cursor=cursor)
