from pathlib import Path
from copy import deepcopy
from PIL import Image
from streamlit.testing.v1 import AppTest

from agent.tests.test_recognition import Repository
from agent.recognition.vision import MockVisionProvider
from agent.recognition.graph import recognize_menu
from agent.planning import run_planning
from playground.recognition_state import new_input,invalidate

APP=Path(__file__).resolve().parents[2]/'playground/main.py'


def button(app,label):return next(x for x in app.button if x.label==label)


def setup(monkeypatch,tmp_path):
    import playground.recognition_panel as panel
    Image.new('RGB',(80,60),'green').save(tmp_path/'sample.jpg')
    monkeypatch.setattr(panel,'SAMPLES',tmp_path)
    monkeypatch.setenv('RECOGNITION_VISION_PROVIDER','mock')
    monkeypatch.setenv('PLAYGROUND_IMAGE_DIR',str(tmp_path/'images'))
    calls={'vision':0,'recommend':0,'plan':0}
    import agent.recognition.vision as vision
    class Tracked(MockVisionProvider):
        def analyze(self,*a,**kw):calls['vision']+=1;return super().analyze(*a,**kw)
    monkeypatch.setattr(vision,'MockVisionProvider',Tracked)
    def recommend(data):
        calls['recommend']+=1
        return recognize_menu(data,repository=Repository())
    monkeypatch.setattr(panel,'run_menu_recognition_detailed',recommend)
    def menu_request(data,**options):
        from agent.recognition.menu_flow import run_menu_request
        calls['recommend']+=1;calls['menu_request_options']=options
        return run_menu_request(data,repository=Repository(),allow_external=False)
    monkeypatch.setattr(panel,'run_menu_request',menu_request)
    monkeypatch.setattr(panel,'recipe_base',lambda rid:None)
    def plan(data,**options):
        calls['plan']+=1;calls['payload']=data
        output,trace=run_planning({'recipe_ids':['fixture-prep-a'],'servings':data['servings'],'preferences':{},'appliance_ids':[]},data_mode='fixture')
        return {'contract_version':'planning-3.0','task_drafts':[],'plan':output.model_dump(mode='json'),
                'plan_status':output.plan_status,'execution_trace':trace}
    monkeypatch.setattr(panel,'run_selected_menu_planning',plan)
    app=AppTest.from_file(str(APP)).run(timeout=25)
    app.selectbox(key='recognition_kind').set_value('재료 사진').run(timeout=25)
    app.selectbox(key='recognition_sample').set_value('sample.jpg').run(timeout=25)
    return app,calls


def test_screen_has_no_model_or_provider_controls():
    app=AppTest.from_file(str(APP)).run(timeout=25)
    assert not app.exception
    labels=' '.join(str(w.label) for kind in ['selectbox','text_input','text_area','radio','checkbox','number_input','slider']
                    for w in getattr(app,kind))
    for word in ['모델','Provider','temperature','프롬프트','LLM 사용']:
        assert word not in labels
    assert 'reference_video_model' not in app.session_state and 'recognition_provider' not in app.session_state


def test_sample_ingredient_edit_recommend_select_plan_and_no_rerender_calls(monkeypatch,tmp_path):
    app,calls=setup(monkeypatch,tmp_path)
    app.button(key='recognition_submit').click().run(timeout=25)
    assert not app.exception and not app.error
    assert {k:calls[k] for k in ['vision','recommend','plan']}=={'vision':1,'recommend':0,'plan':0}
    assert app.session_state['recognition_vision']['analysis']['provider']=='mock'
    assert app.session_state['agent_runs'][-1]['stage']=='Recognition · 재료 사진'
    app.text_input(key='recognition_edit').set_value('감자, 양파').run(timeout=25)
    app.multiselect(key='recognition_uncertain_choices').set_value(['대파']).run(timeout=25)
    assert button(app,'확정 재료로 메뉴 추천').disabled
    app.selectbox(key='recognition_selection_mode').set_value('ALL_AVAILABLE').run(timeout=25)
    app.text_input(key='recognition_excluded').set_value('버섯').run(timeout=25)
    button(app,'확정 재료로 메뉴 추천').click().run(timeout=25)
    assert not app.exception and calls['vision']==1 and calls['recommend']==1
    assert app.session_state['recognition_confirmed']==['감자','양파','대파']
    assert app.session_state['agent_runs'][-1]['request']['recommendation']['hard_constraints']=={'excluded_ingredients':['버섯']}
    app.multiselect(key='recognition_selected_ids').set_value(['R1']).run(timeout=25)
    app.button(key='recognition_plan_submit').click().run(timeout=25)
    assert not app.exception and not app.error and calls['plan']==1
    assert calls['payload']['auto_generate'] is True and calls['payload']['guide_mode']=='detailed'
    assert calls['payload']['selected_recipes'][0]['recipe_id']=='R1'
    assert app.session_state['recognition_plan']['plan_status']=='LIMITED'
    assert any('LIMITED' in x.value for x in app.warning)
    # Re-rendering and opening details never call the Agent again.
    app.run(timeout=25)
    assert {k:calls[k] for k in ['vision','recommend','plan']}=={'vision':1,'recommend':1,'plan':1}
    app.number_input(key='recognition_servings').set_value(3).run(timeout=25)
    assert 'recognition_plan' not in app.session_state
    assert {k:calls[k] for k in ['vision','recommend','plan']}=={'vision':1,'recommend':1,'plan':1}


def test_text_input_calls_recognition_once_and_keeps_ranking(monkeypatch,tmp_path):
    app,calls=setup(monkeypatch,tmp_path)
    app.selectbox(key='recognition_kind').set_value('텍스트 (메뉴명·자연어 추천)').run(timeout=25)
    app.text_input(key='recognition_text').set_value('감자 양파 요리').run(timeout=25)
    app.button(key='recognition_submit').click().run(timeout=25)
    assert not app.exception and calls['recommend']==1 and calls['vision']==0
    run=app.session_state['agent_runs'][-1]
    assert run['origin']=='LIVE' and run['request']=={'kind':'TEXT','text':'감자 양파 요리','allow_external':False}  # U-03 default off
    assert isinstance(run['elapsed_sec'],float)
    candidates=app.session_state.get('recognition_candidates',[])
    if candidates:
        table=app.dataframe[0].value
        assert list(table['메뉴'])==[c['menu_name'] for c in candidates]


def test_original_plan_mode_sends_no_auto_generation(monkeypatch,tmp_path):
    app,calls=setup(monkeypatch,tmp_path)
    app.button(key='recognition_submit').click().run(timeout=25)
    app.selectbox(key='recognition_selection_mode').set_value('ALL_AVAILABLE').run(timeout=25)
    button(app,'확정 재료로 메뉴 추천').click().run(timeout=25)
    app.multiselect(key='recognition_selected_ids').set_value(['R1']).run(timeout=25)
    app.selectbox(key='recognition_plan_mode').set_value('원본 레시피 그대로 (LLM 없음)').run(timeout=25)
    app.button(key='recognition_plan_submit').click().run(timeout=25)
    assert not app.exception and 'auto_generate' not in calls['payload']


def test_agent_error_is_shown_and_recorded_without_secrets(monkeypatch,tmp_path):
    import playground.recognition_panel as panel
    app,calls=setup(monkeypatch,tmp_path)
    def broken(data,**options):raise RuntimeError('postgresql://user:pw@host/db sk-secretsecretsecret')
    monkeypatch.setattr(panel,'run_menu_request',broken)
    app.selectbox(key='recognition_kind').set_value('텍스트 (메뉴명·자연어 추천)').run(timeout=25)
    app.text_input(key='recognition_text').set_value('카레').run(timeout=25)
    app.button(key='recognition_submit').click().run(timeout=25)
    assert not app.exception and len(app.error)==1
    shown=str(app.error[0].value)+str(app.session_state['agent_runs'])
    assert 'RuntimeError' in shown and 'postgresql' not in shown and 'sk-secret' not in shown


def test_new_input_clears_vision_candidates_and_plan(monkeypatch,tmp_path):
    app,calls=setup(monkeypatch,tmp_path)
    app.button(key='recognition_submit').click().run(timeout=25)
    app.selectbox(key='recognition_selection_mode').set_value('ALL_AVAILABLE').run(timeout=25)
    button(app,'확정 재료로 메뉴 추천').click().run(timeout=25)
    assert app.session_state['recognition_candidates']
    app.selectbox(key='recognition_kind').set_value('텍스트 (메뉴명·자연어 추천)').run(timeout=25)
    assert not app.exception
    for name in ['recognition_vision','recognition_candidates','recognition_plan']:
        assert name not in app.session_state
    assert calls['vision']==1


def test_redaction_keeps_token_counts():
    from playground.agent_runs import redact,usage
    out=redact({'api_key':'x','input_tokens':5,'nested':[{'DATABASE_URL':'y','text':'Bearer abc.def'}]})
    assert out=={'api_key':'***','input_tokens':5,'nested':[{'DATABASE_URL':'***','text':'***'}]}
    assert usage({'llm_calls':1,'token_usage_complete':False,'input_tokens':3})['input_tokens']=='NOT_MEASURED'
    assert usage({})['llm_calls']=='NOT_MEASURED'


def test_session_invalidation_keeps_only_upstream_data():
    state={'recognition_vision':{'result':1},'recognition_candidates':[1],'recognition_plan':1}
    invalidate(state,'ingredients')
    assert state=={'recognition_vision':{'result':1}}
    new_input(state,'new')
    assert 'recognition_vision' not in state
    assert not new_input(state,'new')


def test_two_sessions_do_not_share_results():
    one={};two={}
    new_input(one,'image-a');one['recognition_vision']={'result':'private-a'}
    new_input(two,'image-b')
    assert 'recognition_vision' not in two
    assert one['recognition_vision']['result']=='private-a'


def test_unregistered_menu_shows_web_recipe_and_plans_it_without_recalling(monkeypatch,tmp_path):
    """Text menu -> NO_MATCH -> Agent common path's web recipe (fakes) -> [웹] choice -> Planning with its snapshot."""
    import playground.recognition_panel as panel
    from agent.recognition.menu_flow import run_menu_request
    from agent.tests.test_menu_flow import Repo, ext, menu_intent
    from agent.tests.test_external_recipe import FakeWeb
    app,calls=setup(monkeypatch,tmp_path)
    web=FakeWeb()
    def menu_request(data,**options):
        calls['recommend']+=1;calls['allow']=options.get('allow_external')
        return run_menu_request(data,repository=Repo(),external_runtime=ext(web),allow_external=options['allow_external'],
                                recognition_runtime=menu_intent())
    monkeypatch.setattr(panel,'run_menu_request',menu_request)
    app.selectbox(key='recognition_kind').set_value('텍스트 (메뉴명·자연어 추천)').run(timeout=25)
    app.checkbox(key='recognition_allow_web').check().run(timeout=25)  # U-03: the user allows the web search
    app.text_input(key='recognition_text').set_value('치킨 가라아게').run(timeout=25)
    app.button(key='recognition_submit').click().run(timeout=25)
    assert not app.exception and calls['recommend']==1 and calls['allow'] is True
    out=app.session_state['recognition_menu_request']
    assert out['decision']=='WEB_FALLBACK' and out['menu_source']['status']=='FOUND'
    shown=' '.join(str(x.value) for x in app.markdown)+' '.join(str(x.value) for x in app.success)
    assert 'recipes.example.com/chicken' in shown and 'FOUND' in shown
    ext_id=out['menu_source']['planning_source']['recipe_id']
    searches=len(web.calls)
    app.run(timeout=25)  # re-render and opening details never call the Agent again
    app.multiselect(key='recognition_selected_ids').set_value([ext_id]).run(timeout=25)
    assert calls['recommend']==1 and len(web.calls)==searches
    app.button(key='recognition_plan_submit').click().run(timeout=25)
    assert not app.exception and calls['plan']==1
    assert calls['payload']['selected_recipes']==[{'recipe_id':ext_id,'recipe_version':1}]


def test_web_fallback_can_be_turned_off(monkeypatch,tmp_path):
    import playground.recognition_panel as panel
    from agent.recognition.menu_flow import run_menu_request
    from agent.tests.test_menu_flow import Repo, ext, menu_intent
    from agent.tests.test_external_recipe import FakeWeb
    app,calls=setup(monkeypatch,tmp_path)
    web=FakeWeb()
    monkeypatch.setattr(panel,'run_menu_request',lambda data,**o:run_menu_request(data,repository=Repo(),external_runtime=ext(web),recognition_runtime=menu_intent(),
                                                                                allow_external=o['allow_external']))
    app.selectbox(key='recognition_kind').set_value('텍스트 (메뉴명·자연어 추천)').run(timeout=25)
    app.checkbox(key='recognition_allow_web').uncheck().run(timeout=25)
    app.text_input(key='recognition_text').set_value('치킨 가라아게').run(timeout=25)
    app.button(key='recognition_submit').click().run(timeout=25)
    out=app.session_state['recognition_menu_request']
    assert not app.exception and web.calls==[] and out['menu_source']['issues']==['DB_NOT_REGISTERED']


def test_catalog_failure_is_shown_in_user_words(monkeypatch,tmp_path):
    # v3 TASK E (PC 12/16): the closed RDS tunnel showed 'Agent 오류 · CATALOG_UNAVAILABLE' in the user area.
    import playground.recognition_panel as panel
    from agent.recognition.errors import RecognitionTemporaryError
    app,calls=setup(monkeypatch,tmp_path)
    def broken(data,**options):raise RecognitionTemporaryError('CATALOG_UNAVAILABLE')
    monkeypatch.setattr(panel,'run_menu_request',broken)
    app.selectbox(key='recognition_kind').set_value('텍스트 (메뉴명·자연어 추천)').run(timeout=25)
    app.text_input(key='recognition_text').set_value('마늘').run(timeout=25)
    app.button(key='recognition_submit').click().run(timeout=25)
    assert not app.exception and len(app.error)==1
    assert '레시피 DB에 연결하지 못했어요' in app.error[0].value and 'CATALOG_UNAVAILABLE' not in app.error[0].value
    assert any('CATALOG_UNAVAILABLE' in c.value for c in app.code)
