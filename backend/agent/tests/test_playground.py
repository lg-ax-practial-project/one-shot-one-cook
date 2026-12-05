from pathlib import Path
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[2] / "playground" / "main.py"


def test_app_runs_and_displays_plan_once(monkeypatch):
    from agent.planning import run_planning
    calls = []
    def tracked(*args, **kwargs):
        calls.append(1)
        return run_planning(*args, **kwargs)
    monkeypatch.setattr("agent.planning.run_planning", tracked)
    app = AppTest.from_file(str(APP)).run(timeout=20)
    assert not app.exception
    next(b for b in app.button if b.label == 'Planning 실행').click().run(timeout=20)
    assert not app.exception and not app.error
    assert len(calls) == 1
    assert any("LIMITED" in header.value and "fixture" in header.value for header in app.subheader)
    plan, events = app.session_state["planning_result"]
    assert len(events) == 7 and plan.data_mode == "fixture"
    assert len(app.get("graphviz_chart")) == 1
    app.number_input[0].set_value(4).run()
    assert len(calls) == 1  # UI rerenders don't rerun graph


def test_invalid_json_clears_previous_result():
    app = AppTest.from_file(str(APP)).run(timeout=20)
    next(b for b in app.button if b.label == 'Planning 실행').click().run(timeout=20)
    app.text_area[0].set_value("{broken").run()
    next(b for b in app.button if b.label == 'Planning 실행').click().run(timeout=20)
    assert not app.exception and len(app.error) == 1
    assert "planning_result" not in app.session_state


def test_live_mode_and_operational_input_validation():
    app = AppTest.from_file(str(APP)).run(timeout=20)
    app.radio[0].set_value("live").run()
    app.text_area[2].set_value('{"recipe_ids": [], "servings": 2, "appliance_ids": []}').run()
    next(b for b in app.button if b.label == 'Planning 실행').click().run(timeout=20)
    assert not app.exception
    plan, events = app.session_state["planning_result"]
    assert plan.plan_status == "BLOCKED" and plan.data_mode == "live"
    assert [e["node"] for e in events] == ["load_context", "blocked", "validate_plan"]


def test_trace_has_no_request_values(request_data):
    from agent.planning import run_planning
    plan, events = run_planning({**request_data, "job_id": "PRIVATE-JOB-MARKER", "session_id": "PRIVATE-SESSION-MARKER"}, data_mode="fixture")
    assert "PRIVATE" not in str(events) + plan.model_dump_json()
