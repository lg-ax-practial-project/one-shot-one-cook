import json
import pytest
from agent import development_budget as budget
from agent.planning.runtime import ExternalFailure


def test_persistent_development_limit_counts_before_calls_and_never_retries_past_cap(tmp_path,monkeypatch):
    monkeypatch.setattr(budget,'__file__',str(tmp_path/'agent/development_budget.py'))
    path=tmp_path/'.local/usage.json'
    for _ in range(40):budget.reserve('planning_llm',path=path)
    with pytest.raises(ExternalFailure,match='BUDGET_EXHAUSTED'):budget.reserve('planning_llm',path=path)
    assert json.loads(path.read_text())['counts']['planning_llm']==40
    assert not path.with_suffix('.lock').exists()
    with pytest.raises(ExternalFailure,match='BUDGET_EXHAUSTED'):budget.reserve('gemini_video',path=path)


def test_budget_is_opt_in_and_rejects_persistent_outputs_outside_local(tmp_path,monkeypatch):
    monkeypatch.setattr(budget,'__file__',str(tmp_path/'agent/development_budget.py'))
    monkeypatch.delenv('ONESHOT_DEV_BUDGET_FILE',raising=False)
    budget.reserve('planning_llm')
    with pytest.raises(ExternalFailure,match='BUDGET_PATH'):budget.reserve('planning_llm',path=tmp_path/'outside.json')
    assert not (tmp_path/'outside.json').exists()
