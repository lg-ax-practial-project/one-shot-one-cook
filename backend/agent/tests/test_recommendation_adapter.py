import pytest

from agent.entrypoints import run_menu_recognition_detailed
from agent.tests.test_recommendation_graph import Repository
from playground.recommendation_adapter import start,more


def test_dev_paging_uses_backend_contract_and_does_not_rerun_graph():
    repo=Repository()
    result=run_menu_recognition_detailed({'kind':'RECOMMEND','recommendation':{
        'confirmed_ingredients':['감자','양파'],'selection_mode':'ALL_AVAILABLE'}},repository=repo)
    state={};first=start(state,result,'token',clock=lambda:0)
    second=more(state,'token',clock=lambda:1)
    third=more(state,'token',clock=lambda:2)
    assert first['schema_version']=='recommendation-page/v1'
    assert [len(p['items']) for p in [first,second,third]]==[5,5,2]
    assert [r['recipe_id'] for p in [first,second,third] for r in p['items']]==[r['recipe_id'] for r in result['ranked_candidates']]
    assert repo.calls==1 and second['cache_hit'] and not third['has_more']


@pytest.mark.parametrize('token,now',[('changed',1),('token',901)])
def test_changed_or_expired_dev_session_clears_downstream_state(token,now):
    result=run_menu_recognition_detailed({'kind':'RECOMMEND','recommendation':{
        'confirmed_ingredients':['감자','양파'],'selection_mode':'ALL_AVAILABLE'}},repository=Repository())
    state={'recognition_candidates':[1],'recognition_plan':{'old':True}};other={}
    start(state,result,'token',clock=lambda:0)
    assert 'recognition_recommendation_set' not in other
    with pytest.raises(ValueError):more(state,token,clock=lambda:now)
    assert 'recognition_plan' not in state and 'recognition_candidates' not in state
