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
    calls={'vision':0,'recommend':0,'plan':0}
    class Tracked(MockVisionProvider):
        def analyze(self,*a,**kw):calls['vision']+=1;return super().analyze(*a,**kw)
    monkeypatch.setattr(panel,'MockVisionProvider',Tracked)
    def recommend(data):
        calls['recommend']+=1
        return recognize_menu(data,repository=Repository())
    monkeypatch.setattr(panel,'run_menu_recognition_detailed',recommend)
    def plan(data,**options):
        calls['plan']+=1
        output,trace=run_planning({'recipe_ids':['fixture-prep-a'],'servings':data['servings'],'preferences':{},'appliance_ids':[]},data_mode='fixture')
        return {'contract_version':'planning-3.0','task_drafts':[],'plan':output.model_dump(mode='json'),
                'plan_status':output.plan_status,'execution_trace':trace}
    monkeypatch.setattr(panel,'run_selected_menu_planning',plan)
    app=AppTest.from_file(str(APP)).run(timeout=25)
    app.selectbox(key='recognition_provider').set_value('mock').run(timeout=25)
    app.selectbox(key='recognition_kind').set_value('로컬 샘플').run(timeout=25)
    app.selectbox(key='recognition_sample').set_value('sample.jpg').run(timeout=25)
    return app,calls


def test_sample_ingredient_edit_recommend_select_plan_and_no_rerender_calls(monkeypatch,tmp_path):
    app,calls=setup(monkeypatch,tmp_path)
    button(app,'입력 분석').click().run(timeout=25)
    assert not app.exception and calls=={'vision':1,'recommend':0,'plan':0}
    assert app.session_state['recognition_vision']['analysis']['provider']=='mock'
    app.text_input(key='recognition_edit').set_value('감자, 양파').run(timeout=25)
    app.multiselect(key='recognition_uncertain_choices').set_value(['대파']).run(timeout=25)
    assert button(app,'확정 재료로 메뉴 추천').disabled
    app.selectbox(key='recognition_selection_mode').set_value('ALL_AVAILABLE').run(timeout=25)
    button(app,'확정 재료로 메뉴 추천').click().run(timeout=25)
    assert not app.exception and calls['vision']==1 and calls['recommend']==1
    assert app.session_state['recognition_confirmed']==['감자','양파','대파']
    app.multiselect(key='recognition_selected_ids').set_value(['R1']).run(timeout=25)
    button(app,'선택 메뉴 Planning 실행').click().run(timeout=25)
    assert not app.exception and not app.error and calls['plan']==1
    assert app.session_state['recognition_plan']['plan_status']=='LIMITED'
    assert any('LIMITED' in x.value for x in app.subheader)
    app.number_input(key='recognition_servings').set_value(3).run(timeout=25)
    assert 'recognition_plan' not in app.session_state
    assert calls=={'vision':1,'recommend':1,'plan':1}


def test_new_input_clears_vision_candidates_and_plan(monkeypatch,tmp_path):
    app,calls=setup(monkeypatch,tmp_path)
    button(app,'입력 분석').click().run(timeout=25)
    app.selectbox(key='recognition_selection_mode').set_value('ALL_AVAILABLE').run(timeout=25)
    button(app,'확정 재료로 메뉴 추천').click().run(timeout=25)
    assert app.session_state['recognition_candidates']
    app.selectbox(key='recognition_kind').set_value('메뉴명').run(timeout=25)
    assert not app.exception
    for name in ['recognition_vision','recognition_candidates','recognition_plan']:
        assert name not in app.session_state
    assert calls['vision']==1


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
