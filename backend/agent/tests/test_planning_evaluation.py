"""Planning evaluation tools: budgeted recording, exact replay, frozen snapshots, label metrics. No API, no DB."""
import json

import pytest

from agent.planning.evaluation import runner
from agent.planning.evaluation.recorder import CallBudget, RecordingProvider, ReplayProvider
from agent.planning.evaluation.snapshot import RECIPE_DIR, SnapshotRepository, content_hash, safe_name
from agent.planning.runtime import ExternalFailure
from agent.tests.test_autogen import Provider, original


class Repository(SnapshotRepository):
    def __init__(self):
        super().__init__(directory=RECIPE_DIR.parent / "missing", extra={"unit-source": original()})


CASE = {"case_id": "U01", "set": "dev", "recipe_ids": ["unit-source"], "servings": 2,
        "base_servings": {"unit-source": 4}, "live": True}
LABEL = {"unit-source": {"step_count": 2, "needs_core_temp": True, "core_temp_c": 75, "heat_steps": [1],
                         "cut_steps": [1], "step_only_ingredients": [], "cookable": True}}


def test_recording_then_exact_replay_reproduces_the_plan(tmp_path):
    path = tmp_path / "rec.jsonl"
    budget = CallBudget(3)
    recorded = runner.run_case(CASE, RecordingProvider(Provider(), path, budget), Repository())
    assert budget.used == 1 and recorded["output"]["plan_status"] == "READY"
    replay = ReplayProvider([path], "unit-test-no-api")
    replayed = runner.run_case(CASE, replay, Repository())
    assert replay.events == [{"match": "exact", "loose_key": "proposal:unit-source"}]
    strip = lambda r: {k: v for k, v in r["output"]["plan"].items() if k != "api_usage"}
    assert strip(replayed) == strip(recorded)


def test_budget_stops_paid_calls_before_the_request(tmp_path):
    budget = CallBudget(0)
    with pytest.raises(ExternalFailure) as exc:
        RecordingProvider(Provider(), tmp_path / "r.jsonl", budget).structured("s", {"recipes": []}, {}, 1)
    assert exc.value.code == "EVAL_BUDGET_EXHAUSTED" and not (tmp_path / "r.jsonl").exists()


def test_replay_miss_is_explicit_and_loose_match_is_flagged(tmp_path):
    path = tmp_path / "rec.jsonl"
    RecordingProvider(Provider(), path, CallBudget(1)).structured("s", {"recipes": [{"recipe_id": "a"}]}, {}, 1)
    strict = ReplayProvider([path], "m")
    with pytest.raises(ExternalFailure):
        strict.structured("other prompt", {"recipes": [{"recipe_id": "a"}]}, {}, 1)
    loose = ReplayProvider([path], "m", allow_loose=True)
    loose.structured("other prompt", {"recipes": [{"recipe_id": "a"}]}, {}, 1)
    assert loose.events[-1]["match"] == "loose"


def test_metrics_compare_against_labels_with_denominators(tmp_path):
    result = runner.run_case(CASE, Provider(), Repository())
    rows = runner.summarize([result], LABEL)
    row = rows[0]
    assert row["m_heat_step_recall"] == [[1, 1]] and row["m_core_gate"] == [True]
    aggregate = runner.aggregate(rows)
    assert aggregate["ready"] == {"count": 1, "denominator": 1, "ratio": 1.0}
    assert aggregate["core_gate_missing"] == {"count": 0, "denominator": 1}


def test_frozen_snapshots_are_hash_checked_and_ids_cannot_escape():
    for path in RECIPE_DIR.glob("*.json"):
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert content_hash(raw["recipe"]) == raw["content_sha256"]
        assert path.name == safe_name(raw["recipe"]["recipe_id"])
    with pytest.raises(ValueError):
        safe_name("../x")


def test_cases_and_labels_reference_frozen_snapshots():
    data = runner.CASES.parent
    cases = json.loads((data / "cases.json").read_text(encoding="utf-8"))["cases"]
    labels = json.loads((data / "labels.json").read_text(encoding="utf-8"))
    repository = SnapshotRepository()
    assert labels["human_reviewed"] is False
    for case in cases:
        assert all(repository.get_original(rid) for rid in case["recipe_ids"])
    assert sum(c["live"] for c in cases) == 15
    assert len({c["case_id"] for c in cases}) == len(cases)
