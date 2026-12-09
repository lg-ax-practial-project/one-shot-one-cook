from pathlib import Path
from threading import Event

from streamlit.testing.v1 import AppTest

from agent.reference_video.search import VideoError
from playground.video_adapter import DevelopmentVideoJobs, applicable_result, playback, selected_job_key


def result():
    return {'recipe_id':'DB-R','recipe_version':1,'video':{'title':'참고','url':'https://www.youtube.com/watch?v=abcdefghijk','duration_sec':300},
            'step_map':[{'recipe_step_id':'s1','video_start_sec':10,'video_end_sec':20}],
            'api_counts':{'gemini_calls':1},'youtube_api_counts':{'search_calls':1,'details_calls':1}}


def test_background_dedup_and_late_selection_guard():
    jobs=DevelopmentVideoJobs();entered=Event();release=Event();finished=Event();calls=[]
    def operation(update):
        calls.append(1);update('ANALYZING');entered.set();release.wait(5);finished.set();return result()
    try:
        first=jobs.submit('key',operation);assert entered.wait(2)
        assert jobs.submit('key',operation)==first and jobs.snapshot('key')['status']=='RUNNING'
        assert len(calls)==1
        snapshot={'status':'DONE','result':result()}
        assert applicable_result(snapshot,selection_token='old',current_token='new',recipe_id='DB-R',version=1) is None
        assert applicable_result(snapshot,selection_token='same',current_token='same',recipe_id='DB-R',version=2) is None
    finally:release.set();assert finished.wait(2)


def test_timeout_does_not_apply_late_result_or_resubmit():
    now=[0];jobs=DevelopmentVideoJobs(clock=lambda:now[0],timeout=10);entered=Event();release=Event();finished=Event()
    def operation(update):
        entered.set();release.wait(5);finished.set();return result()
    first=jobs.submit('key',operation);assert entered.wait(2)
    now[0]=11;assert jobs.snapshot('key')['error']=='VIDEO_JOB_TIMEOUT'
    release.set();assert finished.wait(2)
    assert jobs.snapshot('key')['result'] is None
    assert jobs.submit('key',operation)==first


def test_playback_is_version_bound_and_adaptation_defaults_to_whole_video():
    assert playback(result(),'s1',recipe_id='DB-R',version=1)['mode']=='WHOLE_VIDEO'
    assert playback(result(),'s1',recipe_id='DB-R',version=1,adapted=False)['start_sec']==10
    assert playback(result(),'missing',recipe_id='DB-R',version=1,adapted=False)['mode']=='WHOLE_VIDEO'
    assert playback(result(),'s1',recipe_id='new',version=1) is None
    assert selected_job_key('DB-R',1,'model')!=selected_job_key('DB-R',2,'model')


def test_streamlit_remains_interactive_during_worker_and_old_menu_result_not_applied(monkeypatch):
    import playground.video_panel as panel
    jobs=DevelopmentVideoJobs();entered=Event();release=Event()
    monkeypatch.setenv('APP_ENV','test')
    monkeypatch.setattr(panel,'video_jobs',lambda:jobs)
    def operation(*args,**kwargs):
        def run(update):entered.set();release.wait(10);return result()
        return run
    monkeypatch.setattr(panel,'recipe_operation',operation)
    app=AppTest.from_file(str(Path(__file__).resolve().parents[2]/'playground/main.py')).run(timeout=20)
    app.text_input(key='reference_video_model').set_value('test-model').run(timeout=20)
    app.session_state['recognition_candidates']=[{'recipe_id':'DB-R','recipe_version':1,'menu_name':'밥','review_status':'UNREVIEWED'}]
    app.run(timeout=20)
    try:
        app.multiselect(key='recognition_selected_ids').set_value(['DB-R']).run(timeout=20)
        assert entered.wait(2)
        assert jobs.snapshot(selected_job_key('DB-R',1,'test-model'))['status']=='RUNNING'
        app.selectbox(key='cooking_source').set_value('TEST_FIXTURE 계획').run(timeout=20)
        app.button(key='cooking_build_test').click().run(timeout=20)
        app.button(key='cooking_session_start').click().run(timeout=20)
        assert app.session_state['cooking_adapter'].state['session_status']=='cooking'
        assert jobs.snapshot(selected_job_key('DB-R',1,'test-model'))['status']=='RUNNING'
        app.multiselect(key='recognition_selected_ids').set_value([]).run(timeout=20)
        assert not app.exception
        assert 'video_results' not in app.session_state
    finally:release.set()


def test_mock_cooking_video_start_position_and_no_resubmission(monkeypatch):
    import playground.video_panel as panel
    monkeypatch.setenv('APP_ENV','test')
    monkeypatch.setattr(panel,'video_jobs',lambda:(_ for _ in ()).throw(AssertionError('Cooking must not submit a video job')))
    app=AppTest.from_file(str(Path(__file__).resolve().parents[2]/'playground/main.py')).run(timeout=20)
    app.selectbox(key='cooking_source').set_value('TEST_FIXTURE 계획').run(timeout=20)
    app.button(key='cooking_build_test').click().run(timeout=20)
    app.checkbox(key='cooking_mock_video').check().run(timeout=20)
    app.button(key='cooking_session_start').click().run(timeout=20)
    task=app.session_state['cooking_adapter'].state['tasks'][0]['task_id']
    app.button(key='cooking_task_start_'+task).click().run(timeout=20)
    assert not app.exception and len(app.get('video'))==1
    assert app.get('video')[0].proto.start_time==10
    assert any('MOCK 영상 매핑' in w.value for w in app.warning)


def test_shared_video_composite_menu_falls_back_to_base_dish(monkeypatch):
    import agent.entrypoints as entrypoints
    import playground.video_adapter as adapter
    from agent.reference_video.search import VideoCandidate
    video = {'video_id': 'abcdefghijk', 'title': '치킨 가라아게 카레', 'url': 'https://www.youtube.com/watch?v=abcdefghijk',
             'duration_sec': 300}
    monkeypatch.setattr(adapter, 'YouTubeClient', lambda: type('C', (), {'counts': {}})())
    monkeypatch.setattr(adapter, 'shared_candidate', lambda client, url: [video])
    monkeypatch.setattr(VideoCandidate, 'model_validate', classmethod(lambda cls, value: value))
    monkeypatch.setattr(adapter, 'GeminiVideoProvider', lambda model: None)
    monkeypatch.setattr(adapter, 'identify_shared_video', lambda v, p: {'identity': {'menu_name': '치킨 가라아게 카레'}, 'api_counts': {}})
    asked = []
    def lookup(request):
        asked.append(request['text'])
        return {'status': 'CANDIDATES', 'candidates': [{'recipe_id': 'MF-8-v1'}]} if request['text'] == '카레' else {'status': 'NO_MATCH', 'candidates': []}
    monkeypatch.setattr(entrypoints, 'run_menu_recognition_detailed', lookup)
    result = adapter.shared_operation('https://www.youtube.com/watch?v=abcdefghijk', 'm')(lambda *a: None)
    assert asked == ['치킨 가라아게 카레', '카레']
    assert result['db_lookup']['lookup_basis'] == 'BASE_DISH' and result['db_lookup']['identified_menu'] == '치킨 가라아게 카레'
    monkeypatch.setattr(entrypoints, 'run_menu_recognition_detailed', lambda r: {'status': 'CANDIDATES', 'candidates': [{'recipe_id': 'X'}]})
    exact = adapter.shared_operation('https://www.youtube.com/watch?v=abcdefghijk', 'm')(lambda *a: None)
    assert 'lookup_basis' not in exact['db_lookup']
