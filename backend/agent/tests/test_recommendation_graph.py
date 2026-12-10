from copy import deepcopy

import pytest

from agent.entrypoints import run_menu_recognition_detailed
from agent.recognition.recommendation_schemas import RecommendationRequest
from agent.recommendation.labels import content_hash


class Repository:
    def __init__(self):
        self.calls=0
        self.rows=[{'recipe_id':f'R{i}','dish_id':f'D{i}','version':1,'title':f'감자요리{i}',
                    'verification':'imported','steps':[{'instruction':'익힌다'}],
                    'ingredients':[{'key':'p','name':'감자','group':'주재료'},
                                   {'key':'o','name':'양파','group':'부재료'}]} for i in range(12)]
    def recommendation_data(self,request,runtime):
        self.calls+=1
        return {'recipes':deepcopy(self.rows),'labels':[],'popularity':[]}


def run(body,repo=None,**options):
    return run_menu_recognition_detailed({'kind':'RECOMMEND','recommendation':body},repository=repo or Repository(),**options)


def test_structured_recommendation_is_a_real_graph_branch_with_zero_ai():
    result=run({'confirmed_ingredients':['감자','양파'],'selection_mode':'ALL_AVAILABLE'})
    assert result['schema_version']=='recommendation/v1' and result['status']=='CANDIDATES'
    assert len(result['ranked_candidates'])==12 and len(result['estimated_candidates'])==12
    assert not result['candidates']
    assert [e['node'] for e in result['execution_trace']]==['validate_input','recommendation_prepare','recommendation_retrieve','recommendation_rank','recommendation_review','recommendation_finalize']
    assert all(result['statistics'][k]==0 for k in ['vision_calls','llm_calls','embedding_calls'])


def test_multiple_ingredients_wait_before_repository_and_can_resume():
    repo=Repository()
    pending=run({'confirmed_ingredients':['감자','양파']},repo)
    assert pending['status']=='WAIT_INPUT' and repo.calls==0
    assert pending['selection']['modes']==['MAIN_SELECTED','ALL_AVAILABLE']
    resumed=run({'confirmed_ingredients':['감자','양파'],'selection_mode':'MAIN_SELECTED','main_ingredients':['감자']},repo)
    assert resumed['status']=='CANDIDATES' and repo.calls==1


def test_single_ingredient_default_and_compatibility_selection_are_distinct():
    single=run({'confirmed_ingredients':['감자']})
    assert single['selection']=={'origin':'DEFAULT_SINGLE_INGREDIENT','user_confirmed':False}
    compat=run({'confirmed_ingredients':['감자','양파'],'selection_mode':'ALL_AVAILABLE'},compatibility=True)
    assert compat['selection']=={'origin':'COMPATIBILITY','user_confirmed':False}


def test_out_of_scope_never_searches_and_unknown_constraints_are_held():
    repo=Repository();result=run({'intent':'OUT_OF_SCOPE'},repo)
    assert result['status']=='OUT_OF_SCOPE' and repo.calls==0
    held=run({'confirmed_ingredients':['감자'],'hard_constraints':{'no_frying':True}})
    assert held['status']=='REVIEW_REQUIRED' and not held['ranked_candidates']


@pytest.mark.parametrize('body',[{'confirmed_ingredients':['감자'],'selection_mode':'MAIN_SELECTED','main_ingredients':['당근']},
                                 {'hard_constraints':{'excluded_ingredients':'감자'}},
                                 {'confirmed_ingredients':['']}, {'selection_mode':'MAIN_SELECTED'}])
def test_invalid_structured_conditions_fail_before_execution(body):
    with pytest.raises(ValueError):RecommendationRequest.model_validate(body)


def test_strict_without_labels_never_silently_falls_back(monkeypatch):
    monkeypatch.setenv('RECOMMEND_ROLE_MODE','STRICT')
    result=run({'confirmed_ingredients':['감자']})
    assert result['status']=='REVIEW_REQUIRED' and not result['ranked_candidates']


@pytest.mark.parametrize('scenario',['accept','reject','invalid','timeout'])
def test_batch_review_never_forges_scores_ids_or_unreviewed_pages(monkeypatch,scenario):
    from agent.recognition.runtime import recognition_runtime
    from agent.planning.runtime import ExternalFailure
    monkeypatch.setenv('RECOGNITION_LLM_REVIEW_MODE','ALWAYS')
    class Provider:
        model='fixture'
        def ready(self):pass
        def structured(self,prompt,data,schema,timeout):
            if scenario=='timeout':raise ExternalFailure('FIXTURE_TIMEOUT')
            decisions=[{'candidate_id':r['candidate_id'],'decision':'REJECT' if scenario=='reject' else 'ACCEPT','reason':'의미 검토'} for r in data['candidates']]
            if scenario=='invalid':decisions[0]['candidate_id']='invented'
            return {'decisions':decisions},{'input_tokens':10,'output_tokens':10}
    result=run({'confirmed_ingredients':['감자','양파'],'selection_mode':'ALL_AVAILABLE'},runtime=recognition_runtime(llm=Provider()))
    assert result['statistics']['llm_calls']==1
    if scenario=='accept':
        assert len(result['ranked_candidates'])==10 and all(r['fit_score']==100 and r['llm_review_status']=='ACCEPT' for r in result['ranked_candidates'])
        assert len(result['review_candidates'])==2
    else:
        assert not result['ranked_candidates']


def test_zero_ingredients_without_taste_or_measured_popularity_asks_instead_of_listing(monkeypatch):
    repo=Repository();result=run({'confirmed_ingredients':[]},repo)
    assert result['status']=='WAIT_INPUT' and result['issues']==['INGREDIENTS_OR_PREFERENCES_REQUIRED']
    assert repo.calls==0 and not result['ranked_candidates']
    monkeypatch.setenv('RECOGNITION_POPULARITY_ENABLED','true')
    unmeasured=run({'confirmed_ingredients':[]},repo)
    assert unmeasured['status']=='WAIT_INPUT' and repo.calls==1 and not unmeasured['ranked_candidates']
