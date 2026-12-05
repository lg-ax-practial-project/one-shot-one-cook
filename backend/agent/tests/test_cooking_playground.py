from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest

APP=Path(__file__).resolve().parents[2]/'playground/main.py'


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv('APP_ENV','test');monkeypatch.setenv('COOKING_ENGINE','graph')


def click(app,key):return app.button(key=key).click().run(timeout=30)


def setup(scenario='F1'):
    app=AppTest.from_file(str(APP)).run(timeout=30)
    app.selectbox(key='cooking_source').set_value('TEST_FIXTURE 계획').run(timeout=30)
    app.selectbox(key='cooking_scenario').set_value(scenario).run(timeout=30)
    click(app,'cooking_build_test')
    assert not app.exception
    return app


def state(app):return app.session_state['cooking_adapter'].state
def key_for(app,suffix):return next(t['task_id'] for t in state(app)['tasks'] if t['task_id'].endswith(suffix))


def test_buttons_complete_without_photo_and_rerender_does_not_repeat_events():
    app=setup();click(app,'cooking_session_start')
    prep=key_for(app,':prep');wait=key_for(app,':wait')
    click(app,'cooking_task_start_'+prep)
    adapter=app.session_state['cooking_adapter'];count=adapter.invocations
    app.number_input(key='cooking_clock_seconds').set_value(10).run(timeout=30)
    assert app.session_state['cooking_adapter'].invocations==count
    click(app,'cooking_complete_'+prep);click(app,'cooking_task_start_'+wait);click(app,'cooking_complete_'+wait)
    assert not app.exception and not app.error and state(app)['session_status']=='finished'
    assert any('모든 필수 작업' in x.value for x in app.success)
    assert all(not t['checks'] for t in state(app)['tasks'])


@pytest.mark.parametrize('scenario',['F7','F8'])
def test_nonready_start_is_disabled(scenario):
    app=setup(scenario)
    assert app.button(key='cooking_session_start').disabled
    assert any('PLAN_NOT_READY' in e.value for e in app.error)
    assert 'cooking_adapter' not in app.session_state


def test_parallel_tasks_are_displayed_as_multiple_current_actions():
    app=setup('F3');click(app,'cooking_session_start')
    prep=key_for(app,'prep-a:prep');wait=key_for(app,':wait');other=key_for(app,'prep-b:prep')
    click(app,'cooking_task_start_'+prep);click(app,'cooking_complete_'+prep)
    click(app,'cooking_task_start_'+wait);click(app,'cooking_task_start_'+other)
    assert not app.exception and len(app.session_state['cooking_adapter'].view()['current_actions'])==2


def test_appliance_approval_start_and_duplicate_are_distinct():
    app=setup('F2');click(app,'cooking_session_start');key=key_for(app,':heat-a')
    click(app,'cooking_approve_'+key)
    assert state(app)['tasks'][0]['started_at'] is None
    count=len(app.session_state['cooking_adapter'].outbox)
    click(app,'cooking_replay')
    assert app.session_state['cooking_response']['event_result']['status']=='DUPLICATE'
    assert len(app.session_state['cooking_adapter'].outbox)==count==1
    click(app,'cooking_settings_ack_'+key);click(app,'cooking_task_start_'+key)
    assert state(app)['tasks'][0]['started_at'] is None
    click(app,'cooking_device_start_'+key)
    assert not app.exception and state(app)['tasks'][0]['started_at'] is not None


def test_safety_minimum_and_restoration_keep_start_time():
    app=setup('F5');click(app,'cooking_session_start');prep=key_for(app,':prep');wait=key_for(app,':wait')
    click(app,'cooking_task_start_'+prep);click(app,'cooking_complete_'+prep);click(app,'cooking_task_start_'+wait)
    start=next(t['started_at'] for t in state(app)['tasks'] if t['task_id']==wait)
    click(app,'cooking_save_snapshot');click(app,'cooking_complete_'+wait)
    assert any('SAFETY_MINIMUM_UNMET' in x.value for x in app.error)
    click(app,'cooking_restore_snapshot')
    assert next(t['started_at'] for t in state(app)['tasks'] if t['task_id']==wait)==start
    click(app,'cooking_clock_advance')
    check=next(c for t in state(app)['tasks'] for c in t['checks'] if c['check_status']=='PENDING_CONFIRMATION')
    click(app,'cooking_confirm_'+check['check_id']);click(app,'cooking_complete_'+wait)
    assert not app.exception and not app.error and state(app)['session_status']=='finished'


def test_optional_check_is_unavailable_and_new_plan_resets_state():
    app=setup('F1');click(app,'cooking_session_start');prep=key_for(app,':prep')
    click(app,'cooking_task_start_'+prep);click(app,'cooking_check_'+prep)
    assert app.session_state['cooking_response']['event_result']['code']=='CHECK_NOT_AVAILABLE'
    app.selectbox(key='cooking_scenario').set_value('F3').run(timeout=30)
    assert 'cooking_adapter' not in app.session_state and 'cooking_case' not in app.session_state
    assert not app.exception
