from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[2] / "playground" / "main.py"


def button(app, label):
    return next(widget for widget in app.button if widget.label == label)


def test_standalone_uses_shared_engine_once(monkeypatch):
    import playground.appliance_panel as panel
    original, calls = panel.calculate_appliance, []
    def tracked(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(panel, "calculate_appliance", tracked)
    app = AppTest.from_file(str(APP)).run(timeout=20)
    app.selectbox(key="appliance_engine_model_fixture").set_value("fixture:mw").run()
    app.selectbox(key="appliance_condition_example").set_value("microwave").run()
    button(app, "가전 계산 실행").click().run(timeout=20)
    assert not app.exception and not app.error
    result = app.session_state["appliance_engine_result"]
    assert result.validation_status == "FIXTURE_VALIDATED"
    assert result.calculated_setting["duration_sec"] == 126 and result.candidate_setting["duration_sec"] == 130
    assert result.final_setting is None and result.source_refs
    assert len(calls) == 1 and len(app.dataframe) >= 1
    app.number_input[0].set_value(4).run()
    assert len(calls) == 1


def test_whole_planning_uses_selected_fixture_device():
    app = AppTest.from_file(str(APP)).run(timeout=20)
    app.multiselect[0].set_value(["fixture-oven-plan"]).run()
    app.multiselect(key="planning_fixture_devices").set_value(["fixture:oven"]).run()
    button(app, "Planning 실행").click().run(timeout=20)
    assert not app.exception and not app.error
    plan, events = app.session_state["planning_result"]
    assert plan.plan_status == "LIMITED" and plan.appliance_settings[0].validation_status == "FIXTURE_VALIDATED"
    assert len(events) == 7 and len(plan.stages) == 2


def test_live_catalog_is_explicit_and_loaded_once(monkeypatch):
    import playground.appliance_panel as panel
    from agent.planning.appliances import FixtureApplianceProvider
    calls = []
    raw = FixtureApplianceProvider().specs[0]
    class Repository:
        def list_models(self, query):
            calls.append(query)
            return [raw]
    monkeypatch.setattr(panel, "ApplianceRepository", Repository)
    app = AppTest.from_file(str(APP)).run(timeout=20)
    app.radio[0].set_value("live").run()
    button(app, "DB 가전 목록 조회").click().run(timeout=20)
    assert not app.exception and len(calls) == 1
    assert any("개발용" in caption.value and "등록" in caption.value for caption in app.caption)
    assert list(app.multiselect(key="planning_catalog_choices").options) == ["catalog:" + raw["model_code"]]
    app.number_input[0].set_value(3).run()
    assert len(calls) == 1
    button(app, "가전 계산 실행").click().run(timeout=20)
    result = app.session_state["appliance_engine_result"]
    assert result.data_mode == "live" and result.final_setting is None


def test_catalog_error_no_secrets_or_fallback(monkeypatch):
    import playground.appliance_panel as panel
    from agent.planning.repository import CatalogUnavailable
    class Repository:
        def list_models(self, query):
            raise CatalogUnavailable("PRIVATE-DSN-MARKER")
    monkeypatch.setattr(panel, "ApplianceRepository", Repository)
    app = AppTest.from_file(str(APP)).run(timeout=20)
    app.radio[0].set_value("live").run()
    button(app, "DB 가전 목록 조회").click().run(timeout=20)
    assert not app.exception and len(app.error) == 1
    assert "PRIVATE" not in str(app.error[0].value)
    assert "appliance_catalog" not in app.session_state


def test_invalid_engine_condition_clears_result():
    app = AppTest.from_file(str(APP)).run(timeout=20)
    app.selectbox(key="appliance_engine_model_fixture").set_value("fixture:oven").run()
    button(app, "가전 계산 실행").click().run(timeout=20)
    assert "appliance_engine_result" in app.session_state
    app.text_area(key="engine_condition_fixture_oven").set_value('{"weight_g": 0}').run()
    button(app, "가전 계산 실행").click().run(timeout=20)
    assert not app.exception and len(app.error) == 1
    assert "appliance_engine_result" not in app.session_state
