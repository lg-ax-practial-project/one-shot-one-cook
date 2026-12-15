from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest

APP=Path(__file__).resolve().parents[2]/'playground/main.py'


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv('APP_ENV','test');monkeypatch.setenv('COOKING_ENGINE','graph')
    monkeypatch.setenv('COOKING_GENERIC_PHOTO','1')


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


def test_optional_check_is_unavailable_and_new_plan_resets_state(monkeypatch):
    monkeypatch.setenv('COOKING_GENERIC_PHOTO','0')  # public contract path
    app=setup('F1');click(app,'cooking_session_start');prep=key_for(app,':prep')
    click(app,'cooking_task_start_'+prep)
    # A step without checkpoint data offers no photo request and never calls a provider.
    assert not any(b.key=='cooking_check_'+prep for b in app.button)
    assert any('사진 확인 기준이 없습니다' in c.value for c in app.caption)
    app.selectbox(key='cooking_scenario').set_value('F3').run(timeout=30)
    assert 'cooking_adapter' not in app.session_state and 'cooking_case' not in app.session_state
    assert not app.exception


def test_generic_step_can_upload_and_displays_advice_without_completion_button(photo_samples):
    app=setup('F1');click(app,'cooking_session_start');prep=key_for(app,':prep')
    click(app,'cooking_task_start_'+prep)
    assert any('사진으로 현재 단계의 겉모습' in c.value for c in app.caption)
    assert app.button(key='cooking_check_'+prep).disabled
    app.selectbox(key='cooking_photo_sample_'+prep).set_value('sample.jpg').run(timeout=30)
    click(app,'cooking_check_'+prep)
    response=app.session_state['cooking_response']
    assert response['event_result']['code']=='CHECK_EXPECTED_STATE' and response['external_api_calls']==1
    assert response['check_result'] is None
    assert any(w.value.startswith('일반 사진 확인 · 보이는 상태에 대한 참고 안내입니다.') for w in app.warning)
    assert not any((b.key or '').startswith(('cooking_vision_done_','cooking_vision_extend_')) for b in app.button)
    adapter=app.session_state['cooking_adapter'];count=adapter.invocations
    click(app,'cooking_check_'+prep)
    assert adapter.invocations==count
    assert adapter.progress(prep)['state']=='active' and all(c['code'].startswith('GENERIC_') for c in adapter.progress(prep)['checks'])
    app.selectbox(key='cooking_scenario').set_value('F3').run(timeout=30)
    assert 'cooking_adapter' not in app.session_state and 'cooking_case' not in app.session_state
    assert not app.exception


@pytest.fixture
def photo_samples(tmp_path,monkeypatch):
    from io import BytesIO
    from PIL import Image
    out=BytesIO();Image.new('RGB',(64,48),(220,220,220)).save(out,'JPEG')
    (tmp_path/'sample.jpg').write_bytes(out.getvalue())
    import playground.cooking_photo as photo
    monkeypatch.setattr(photo,'SAMPLES',tmp_path)
    monkeypatch.setattr(photo,'BACKEND',tmp_path)  # Local photo store under the test directory.
    return tmp_path


def to_wait(app):
    click(app,'cooking_session_start');prep=key_for(app,':prep');wait=key_for(app,':wait')
    click(app,'cooking_task_start_'+prep);click(app,'cooking_complete_'+prep);click(app,'cooking_task_start_'+wait)
    return wait


def test_photo_check_mock_extension_and_hash_reuse(photo_samples):
    app=setup('F1');wait=to_wait(app)
    app.selectbox(key='cooking_vision_scenario').set_value('not_yet').run(timeout=30)
    app.selectbox(key='cooking_photo_sample_'+wait).set_value('sample.jpg').run(timeout=30)
    click(app,'cooking_check_'+wait)
    assert not app.exception
    response=app.session_state['cooking_response']
    assert response['event_result']['code']=='CHECK_NOT_YET' and response['external_api_calls']==1
    assert any('TEST_FIXTURE 체크 지점' in c.value for c in app.caption)
    count=app.session_state['cooking_adapter'].invocations
    click(app,'cooking_check_'+wait)  # Same photo + same task_revision: cached, no new Agent/provider call.
    assert app.session_state['cooking_adapter'].invocations==count
    check=app.session_state['cooking_adapter'].progress(wait)['checks'][-1]
    click(app,'cooking_vision_extend_'+check['check_id'])
    ext=app.session_state['cooking_adapter'].progress(wait)['extensions'][-1]
    assert ext['status']=='CONFIRMED' and ext['confirmed_extra_sec']==60 and not app.exception


def test_photo_check_retake_completion_and_stale_tool(photo_samples):
    app=setup('F1');wait=to_wait(app)
    app.selectbox(key='cooking_vision_scenario').set_value('blur').run(timeout=30)
    app.selectbox(key='cooking_photo_sample_'+wait).set_value('sample.jpg').run(timeout=30)
    click(app,'cooking_check_'+wait)
    assert app.session_state['cooking_response']['check_result']['assessment']=='RETAKE_REQUIRED'
    assert any('재촬영 안내' in w.value for w in app.warning)
    app.selectbox(key='cooking_vision_scenario').set_value('expected').run(timeout=30)
    app.session_state['cooking_photo_cache'].clear()
    click(app,'cooking_check_'+wait)
    adapter=app.session_state['cooking_adapter'];check=adapter.progress(wait)['checks'][-1]
    click(app,'cooking_timer_'+wait)  # task_revision changes after the photo.
    click(app,'cooking_vision_stale_'+check['check_id'])
    assert app.session_state['cooking_response']['event_result']['code']=='STALE_CHECK_RESULT'
    click(app,'cooking_vision_done_'+check['check_id'])
    assert app.session_state['cooking_response']['event_result']['code']=='STALE_CHECK_RESULT'
    assert adapter.progress(wait)['state']=='active' and not app.exception


def test_photo_provider_error_is_not_quality(photo_samples):
    app=setup('F1');wait=to_wait(app)
    app.selectbox(key='cooking_vision_scenario').set_value('temporary_error').run(timeout=30)
    app.selectbox(key='cooking_photo_sample_'+wait).set_value('sample.jpg').run(timeout=30)
    click(app,'cooking_check_'+wait)
    result=app.session_state['cooking_response']['event_result']
    assert result['code']=='PROVIDER_TEMPORARY' and result['retryable'] is True
    assert any('일시 오류' in e.value for e in app.error) and not app.exception


def test_question_box_answers_without_changing_state():
    app=setup();click(app,'cooking_session_start')
    prep=key_for(app,':prep');click(app,'cooking_task_start_'+prep)
    before=app.session_state['cooking_adapter'].serialize();count=app.session_state['cooking_adapter'].invocations
    app.text_input(key='cooking_question_text').set_value('다 했어').run(timeout=30)
    click(app,'cooking_question_ask')
    saved = app.session_state['cooking_question_result']
    assert saved['context'] == (state(app)['session_id'], state(app)['plan_version'], prep)
    result = saved['response']
    assert not app.exception and result['intent']=='DONE' and result['suggested_event']['task_id']==prep
    adapter=app.session_state['cooking_adapter']
    assert adapter.serialize()==before and adapter.invocations==count and adapter.progress(prep)['state']=='active'
    assert any(message.value == result['answer'] for message in app.info)
    click(app, 'cooking_timer_' + prep)
    assert not app.exception and state(app)['plan_version'] != saved['context'][1]
    assert all(message.value != result['answer'] for message in app.info)


def test_previous_session_answer_hidden_even_with_same_task_and_version():
    app = setup()
    click(app, 'cooking_session_start')
    prep = key_for(app, ':prep')
    click(app, 'cooking_task_start_' + prep)
    app.session_state['cooking_question_result'] = {
        'context': ('previous-session', state(app)['plan_version'], prep),
        'response': {'answer': 'previous answer'},
    }
    app.run(timeout=30)
    assert not app.exception and all(message.value != 'previous answer' for message in app.info)


def test_switching_parallel_question_target_hides_answer():
    app = setup('F3')
    click(app, 'cooking_session_start')
    prep = key_for(app, 'prep-a:prep')
    click(app, 'cooking_task_start_' + prep)
    click(app, 'cooking_complete_' + prep)
    for suffix in [':wait', 'prep-b:prep']:
        click(app, 'cooking_task_start_' + key_for(app, suffix))
    app.text_input(key='cooking_question_text').set_value('지금 뭐 해야 해?').run(timeout=30)
    click(app, 'cooking_question_ask')
    saved = app.session_state['cooking_question_result']
    answer = saved['response']['answer']
    assert any(message.value == answer for message in app.info)
    selector = app.selectbox(key='cooking_question_task')
    selector.set_value(next(key for key in selector.options if key != selector.value)).run(timeout=30)
    assert not app.exception and state(app)['plan_version'] == saved['context'][1]
    assert all(message.value != answer for message in app.info)
