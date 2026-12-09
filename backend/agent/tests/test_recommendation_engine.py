import ast
from copy import deepcopy
from pathlib import Path

import pytest

from agent.recommendation.engine import rank_recipes, roles_for
from agent.recommendation.labels import content_hash


def recipe(rid='R', ingredients=None):
    return {'recipe_id':rid,'dish_id':'D'+rid,'version':1,'title':'감자요리','verification':'imported',
            'steps':[{'instruction':'익힌다'}], 'ingredients':ingredients or [
                {'key':'p','name':'감자','group':'주재료'}, {'key':'o','name':'양파','group':'부재료'},
                {'key':'s','name':'소금','group':'양념'}]}


def request(**changes):
    return {'confirmed_ingredients':['감자','양파'],'selection_mode':'ALL_AVAILABLE',**changes}


def labels(r, **changes):
    return [{'recipe_id':r['recipe_id'],'recipe_version':r['version'],'ingredient_key':i['key'],
             'recipe_content_hash':content_hash(r),'role':{'p':'MAIN','o':'SUB','s':'SEASONING'}[i['key']],
             'is_required':True,'role_source':'LLM','role_verified':False,**changes} for i in r['ingredients']]


def test_strict_fit_deduplicates_aliases_and_excludes_water_seasoning():
    r=recipe(); result=rank_recipes([r],request(confirmed_ingredients=['감자','양파','양 파','소금','물'],role_mode='STRICT'),labels=labels(r))
    row=result['candidates'][0]
    assert row['fit_score']==100 and row['matched_core_count']==2 and row['fit_tier']=='A'
    assert row['role_basis']=='LLM' and row['llm_review_status']=='NOT_REVIEWED'
    assert row['quantity_sufficiency']=='NOT_VERIFIED'


def test_heuristic_and_strict_never_mix_and_stale_labels_cannot_qualify():
    r=recipe()
    assert rank_recipes([r],request())['estimated_candidates'][0]['role_basis']=='HEURISTIC'
    strict=rank_recipes([r],request(role_mode='STRICT'))
    assert not strict['ranked_candidates'] and strict['review_candidates']
    assert not rank_recipes([r],request(role_mode='STRICT'),labels=labels(r,recipe_content_hash='0'*64))['candidates']
    assert not rank_recipes([r],request(role_mode='STRICT'),labels=labels(r,recipe_version=2))['candidates']


def test_required_group_is_not_main_and_explicit_main_must_be_main():
    # Title fallback (see test below) is excluded here: the title does not name the ingredient.
    r={**recipe(ingredients=[{'key':'p','name':'감자','group':'필수 재료'}]),'title':'기본 볶음'}
    facts,_=roles_for(r,[], 'HEURISTIC')
    assert facts[0]['role']=='SUB' and facts[0]['required'] is True
    result=rank_recipes([r],request(confirmed_ingredients=['감자'],selection_mode='MAIN_SELECTED',main_ingredients=['감자']))
    assert not result['ranked_candidates'] and result['review_candidates']
    r=recipe();result=rank_recipes([r],request(selection_mode='MAIN_SELECTED',main_ingredients=['양파']),labels=labels(r))
    assert not result['ranked_candidates']


@pytest.mark.parametrize('hard', [{'excluded_ingredients':['감자']},{'required_ingredients':['고기']}])
def test_hard_ingredient_constraints_are_never_relaxed(hard):
    result=rank_recipes([recipe()],request(hard_constraints=hard))
    assert not result['ranked_candidates'] and result['rejected_count']==1


def test_unknown_hard_condition_is_held_not_auto_satisfied():
    result=rank_recipes([recipe()],request(hard_constraints={'no_frying':True}))
    assert not result['ranked_candidates'] and result['review_candidates'][0]['reasons']==['CONDITION_UNVERIFIED:no_frying']


def test_only_seasoning_matches_never_recommend():
    assert not rank_recipes([recipe()],request(confirmed_ingredients=['소금','물']))['ranked_candidates']


def test_zero_denominator_and_unknown_required_never_score_100():
    r=recipe(); lab=labels(r)
    for row in lab:row['is_required']=False
    result=rank_recipes([r],request(role_mode='STRICT'),labels=lab)
    assert not result['candidates'] and result['review_candidates'][0]['fit_score'] is None
    lab[0]['is_required']=None
    assert not rank_recipes([r],request(role_mode='STRICT'),labels=lab)['candidates']


def pop(r,score,status='MEASURED',version='v1'):
    return {'menu_id':r['dish_id'],'score':score,'status':status,'source':'NAVER_DATALAB','region':'KR',
            'period_start':'2026-11-01','period_end':'2026-11-30','normalization_version':version,
            'raw_ratio':1,'anchor_keyword':'감자','raw_data':{'ratio':1}}


def test_popularity_uses_comparable_measured_only_and_median_is_not_measured():
    a,b,c=recipe('A'),recipe('B'),recipe('C')
    result=rank_recipes([a,b,c],request(popularity_enabled=True),popularity=[pop(a,10),pop(b,90)])
    rows=result['ranked_candidates']
    assert [r['recipe_id'] for r in rows]==['B','C','A']
    missing=rows[1]
    assert missing['popularity_score'] is None and missing['popularity_status']=='UNMEASURED'
    assert missing['popularity_sort_value']==50 and missing['popularity_sort_basis']=='COHORT_MEDIAN'
    mixed=rank_recipes([a,b],request(popularity_enabled=True),popularity=[pop(a,10),pop(b,90,version='v2')])
    assert not mixed['popularity_comparable']
    failed=rank_recipes([a,b],request(popularity_enabled=True),popularity=[pop(b,90,status='FAILED')])
    assert not failed['popularity_comparable']


def test_popularity_never_overrides_tier_or_hard_constraints():
    a=recipe('A');b=recipe('B');b['ingredients'] += [{'key':'c','name':'당근','group':'부재료'},{'key':'d','name':'브로콜리','group':'부재료'}]
    result=rank_recipes([b,a],request(popularity_enabled=True),popularity=[pop(b,100),pop(a,0)])
    assert result['ranked_candidates'][0]['recipe_id']=='A'
    result=rank_recipes([a],request(popularity_enabled=True,hard_constraints={'excluded_ingredients':['감자']}),popularity=[pop(a,100)])
    assert not result['ranked_candidates']


def test_semantics_are_separate_and_unverified_taste_cannot_pass():
    r=recipe();r['cosine_distance']=.2
    normal=rank_recipes([r],request(semantic_query='담백한 음식'))['estimated_candidates'][0]
    assert normal['fit_score']==100 and normal['semantic_score']==.8
    r['cosine_distance']=.9
    assert not rank_recipes([r],request(semantic_query='담백한 음식'))['ranked_candidates']


def test_engine_does_not_mutate_input_and_has_no_graph_db_http_imports():
    r=recipe();before=deepcopy(r);rank_recipes([r],request());assert r==before
    directory=Path(__file__).parents[1]/'recommendation'
    for path in directory.glob('*.py'):
        tree=ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            names=[x.name for x in node.names] if isinstance(node,ast.Import) else [node.module or ''] if isinstance(node,ast.ImportFrom) else []
            assert not any(x.startswith(('fastapi','psycopg','langgraph','httpx','agent.recognition','app.')) for x in names)


def test_heuristic_main_falls_back_to_title_named_ingredient_only_without_group_main():
    recipe={'recipe_id':'R1','dish_id':'D1','version':1,'title':'연어오븐구이','verification':'imported',
            'steps':[{'instruction':'굽는다'}],
            'ingredients':[{'key':'s','name':'연어','group':''},{'key':'o','name':'양파','group':''},
                           {'key':'p','name':'파','group':''}]}
    facts,basis=roles_for(recipe,[],'HEURISTIC')
    assert basis=='HEURISTIC' and {f['name']:f['role'] for f in facts}=={'연어':'MAIN','양파':'SUB','파':'SUB'}
    grouped={**recipe,'ingredients':[{**recipe['ingredients'][0],'group':'부재료'},{**recipe['ingredients'][1],'group':'주재료'}]}
    facts,_=roles_for(grouped,[],'HEURISTIC')
    assert {f['name']:f['role'] for f in facts}=={'연어':'SUB','양파':'MAIN'}
    assert roles_for(recipe,[],'STRICT')==(None,'UNKNOWN')


def test_pantry_seasonings_are_listed_apart_and_do_not_count_as_missing_core():
    r={**recipe(ingredients=[{'key':'p','name':'감자','group':'주재료'},{'key':'o','name':'양파','group':'재료'},
                             {'key':'g','name':'간장','group':'재료'},{'key':'s','name':'[절임용] 소금 약간','group':'재료'},
                             {'key':'w','name':'물','group':'재료'},{'key':'c','name':'당근','group':'재료'}])}
    facts,_=roles_for(r,[],'HEURISTIC')
    assert {f['name']:f['role'] for f in facts}['간장']=='SEASONING'
    row=rank_recipes([r],request(selection_mode='MAIN_SELECTED',main_ingredients=['감자']))['ranked_candidates'][0]
    assert row['missing_ingredients']==['당근']
    assert row['missing_seasonings']==['간장','[절임용] 소금 약간','물']
    assert row['fit_components']['required_count']==3


def _dish(rid, title, names, distance=None):
    row={'recipe_id':rid,'dish_id':'D'+rid,'version':1,'title':title,'verification':'imported',
         'steps':[{'instruction':'조리'}]*6,'ingredients':[{'key':str(i),'name':n,'group':'재료'} for i,n in enumerate(names)]}
    if distance is not None:row['cosine_distance']=distance
    return row


def test_taste_keywords_filter_irrelevant_candidates_and_admit_unretrieved_matches():
    rows=[_dish('A','매운락교무침',['락교','고춧가루'],.3),_dish('B','김치찌개',['김치','돼지고기','고춧가루']),
          _dish('C','된장국',['된장','두부']),_dish('D','설탕시럽',['설탕'],.2)]
    result=rank_recipes(rows,{'confirmed_ingredients':[],'semantic_query':'매콤한 국물 요리'})
    assert [r['menu_name'] for r in result['ranked_candidates']]==['김치찌개']
    top=result['ranked_candidates'][0]
    assert top['recommendation_status']=='ESTIMATED' and top['preference_hits']==['국물','매운맛']
    assert '취향 국물·매운맛' in top['reasons'][0]


def test_negative_taste_never_admits_alone_and_korean_token_rules():
    from agent.recommendation.engine import preference_terms
    assert preference_terms({'semantic_query':'한국 음식'})==[]
    assert preference_terms({'semantic_query':'아이가 먹을 순한 국'})==['국물','순한맛']
    rows=[_dish('A','감자조림',['감자','간장']),_dish('B','떡볶이',['떡','고추장'],.1)]
    assert [r['menu_name'] for r in rank_recipes(rows,{'confirmed_ingredients':[],'semantic_query':'순한 음식'})['ranked_candidates']]==[]


def test_dessert_term_excludes_meat_and_seafood_dishes():
    rows=[_dish('A','고등어 강정',['고등어','물엿']),_dish('B','잣 호두 강정',['잣','호두','물엿'])]
    assert [r['menu_name'] for r in rank_recipes(rows,{'confirmed_ingredients':[],'semantic_query':'달콤한 디저트'})['ranked_candidates']]==['잣 호두 강정']
