from itertools import combinations
import pytest

from agent.planning.scheduler import compatible, merge_tasks, schedule
from agent.planning.repository import curated_projection
from agent.planning.schemas import CookingTask, Stage
from agent.planning.validator import validate_structure


def task(key, kind="ACTIVE", **kwargs):
    return CookingTask(task_id=key, recipe_id="r", seq=1, label=key, instruction="test", task_type=kind, **kwargs)


@pytest.mark.parametrize("left,right,expected", [
    ("ACTIVE", "ACTIVE", False), ("ACTIVE", "PASSIVE", True), ("ACTIVE", "MONITORED", False),
    ("PASSIVE", "PASSIVE", True), ("PASSIVE", "MONITORED", False),
    ("MONITORED", "MONITORED", False), ("CHECK", "ACTIVE", False), ("CHECK", "PASSIVE", True),
])
def test_combinations(left, right, expected):
    assert compatible([task("a", left, parallel_safe=True), task("b", right, parallel_safe=True)], {}) is expected


def test_passive_requires_review_and_monitored_exception():
    assert not compatible([task("a"), task("b", "PASSIVE")], {})
    assert compatible([task("a", "MONITORED"), task("b", "PASSIVE", parallel_safe=True, allow_with_monitored=True)], {})
    assert not compatible([task("a", allow_parallel_active=True), task("b", "MONITORED", allow_parallel_active=True)], {})


@pytest.mark.parametrize("resource", ["tool:board", "appliance:oven", "burner:1"])
def test_physical_conflict(resource):
    a = task("a", "PASSIVE", parallel_safe=True, required_resources={resource: 1})
    b = task("b", "PASSIVE", parallel_safe=True, required_resources={resource: 1})
    tasks, stages, issues = schedule([a, b], {"r": 0})
    assert not issues and len(stages) == 2 and "a" in tasks[1].depends_on
    assert len(schedule([a, b], {"r": 0}, {resource: 2})[1]) == 1


@pytest.mark.parametrize("tasks,code", [
    ([task("a"), task("a")], "DUPLICATE_TASK"),
    ([task("a", depends_on=["missing"])], "MISSING_DEPENDENCY"),
    ([task("a", depends_on=["b"]), task("b", depends_on=["a"])], "DEPENDENCY_CYCLE"),
    ([task("a", depends_on=["a"])], "DEPENDENCY_CYCLE"),
])
def test_bad_dag(tasks, code):
    _, stages, issues = schedule(tasks, {"r": 0})
    assert not stages and issues[0].code == code


def test_merge_namespaces_and_determinism(repo):
    recipes = [curated_projection(repo.get_curated(key)) for key in ["fixture-prep-a", "fixture-prep-b"]]
    tasks = merge_tasks(recipes)
    assert len({t.task_id for t in tasks}) == 4
    order = {r.recipe_id: i for i, r in enumerate(recipes)}
    first = schedule(tasks, order)
    assert first == schedule(tasks, order)
    assert all(t.duration_sec is None for t in first[0])
    assert not validate_structure(first[0], first[1], {}, order)


def test_no_stage_barrier_edges():
    a = task("a", "PASSIVE", parallel_safe=True)
    b = task("b")
    c = task("c", "PASSIVE", parallel_safe=True, depends_on=["a"])
    tasks, stages, issues = schedule([a, b, c], {"r": 0})
    assert stages[0].task_ids == ["a", "b"]
    assert tasks[2].depends_on == ["a"]  # b completion isn't a DAG prerequisite


def test_capacity_and_stage_corruption():
    a = task("a", required_resources={"tool:board": 2})
    assert schedule([a], {"r": 0})[2][0].code == "RESOURCE_CAPACITY"
    a, b = task("a"), task("b", depends_on=["a"])
    stages = [Stage(stage_id="s", task_ids=["b", "a", "a", "missing"])]
    codes = {i.code for i in validate_structure([a, b], stages, {}, {"r": 0})}
    assert {"STAGE_RESOURCE_CONFLICT", "STAGE_DEPENDENCY", "STAGE_COVERAGE", "STAGE_REFERENCE"} <= codes


def test_cumulative_capacity():
    tasks = [task(str(i), "PASSIVE", parallel_safe=True, required_resources={"tool:bowl": 1}) for i in range(3)]
    scheduled, stages, issues = schedule(tasks, {"r": 0}, {"tool:bowl": 2})
    assert not issues and [len(s.task_ids) for s in stages] == [2, 1]
    assert scheduled[2].depends_on == ["0"]  # DAG itself enforces capacity, not just stages
    assert not validate_structure(scheduled, stages, {"tool:bowl": 2}, {"r": 0})
    scheduled[2].depends_on = []
    assert "DAG_RESOURCE_CONFLICT" in {i.code for i in validate_structure(scheduled, stages, {"tool:bowl": 2}, {"r": 0})}
