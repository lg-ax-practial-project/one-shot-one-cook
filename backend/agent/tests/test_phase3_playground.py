from pathlib import Path
from streamlit.testing.v1 import AppTest

from agent.tests.test_phase3 import MockLLM
from agent.planning.runtime import RequestRuntime

APP = Path(__file__).resolve().parents[2] / 'playground/main.py'


def button(app,label):
    return next(item for item in app.button if item.label==label)


def test_direct_text_structure_calls_shared_graph_once(monkeypatch):
    import playground.phase3_panel as panel
    llm=MockLLM()
    monkeypatch.setattr(panel,'live_runtime',lambda:RequestRuntime(llm=llm))
    app=AppTest.from_file(str(APP)).run(timeout=25)
    assert button(app,'원문 구조화 실행 (OpenAI)').disabled
    app.radio[0].set_value('live').run(timeout=25)
    button(app,'원문 구조화 실행 (OpenAI)').click().run(timeout=25)
    assert not app.exception and not app.error
    plan,trace=app.session_state['phase3_text_result']
    assert plan.plan_status=='LIMITED' and plan.recipe_analysis and plan.api_usage['llm_calls']==1
    assert 'structure_recipe' in [event['node'] for event in trace]
    app.number_input[0].set_value(4).run(timeout=25)
    assert len(llm.calls)==1


def test_missing_model_is_limited_and_secret_free(monkeypatch):
    monkeypatch.delenv('PLANNING_LLM_MODEL',raising=False)
    monkeypatch.setenv('OPENAI_API_KEY','PRIVATE-NOT-SENT')
    app=AppTest.from_file(str(APP)).run(timeout=25)
    app.radio[0].set_value('live').run(timeout=25)
    button(app,'원문 구조화 실행 (OpenAI)').click().run(timeout=25)
    assert not app.exception
    plan,_=app.session_state['phase3_text_result']
    assert plan.plan_status=='LIMITED' and plan.api_usage['llm_calls']==0
    assert 'PRIVATE-NOT-SENT' not in plan.model_dump_json()


def test_recipe_catalog_loaded_only_on_click(monkeypatch):
    import playground.phase3_panel as panel
    calls=[]
    class Repository:
        def list_recipes(self,query):calls.append(query);return [{'recipe_id':'R','title':'공개 원문','version':1,'base_servings':None}]
    monkeypatch.setattr(panel,'LiveRecipeRepository',Repository)
    app=AppTest.from_file(str(APP)).run(timeout=25)
    app.radio[0].set_value('live').run(timeout=25)
    assert calls==[]
    button(app,'DB 레시피 목록 조회').click().run(timeout=25)
    assert not app.exception and len(calls)==1
    app.number_input[0].set_value(3).run(timeout=25)
    assert len(calls)==1


def test_invalid_text_never_calls_api(monkeypatch):
    import playground.phase3_panel as panel
    calls=[]
    monkeypatch.setattr(panel,'live_runtime',lambda:calls.append('unexpected'))
    app=AppTest.from_file(str(APP)).run(timeout=25)
    app.radio[0].set_value('live').run(timeout=25)
    app.text_area(key='phase3_recipe_text').set_value('').run(timeout=25)
    button(app,'원문 구조화 실행 (OpenAI)').click().run(timeout=25)
    assert not app.exception and app.error and calls==[]
