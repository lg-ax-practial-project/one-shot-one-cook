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


def dish(rid, title, *names):
    return {'recipe_id':rid,'dish_id':'D'+rid,'version':1,'title':title,'verification':'imported',
            'steps':[{'instruction':'익힌다'}],'ingredients':[{'key':f'k{i}','name':n,'group':'재료'} for i,n in enumerate(names)]}


def role_labels(r, roles):
    return [{'recipe_id':r['recipe_id'],'recipe_version':r['version'],'ingredient_key':i['key'],
             'recipe_content_hash':content_hash(r),'role':roles.get(i['name'],'SUB'),'is_required':roles.get(i['name'])=='MAIN',
             'role_source':'LLM','role_verified':False} for i in r['ingredients']]


def test_d2_selected_ingredients_need_one_main_and_single_selection_must_be_main():
    curry=dish('C','치킨카레','닭다리살','카레가루','감자','양파')
    soup=dish('S','감자수프','감자','양파','우유')
    lab=role_labels(curry,{'닭다리살':'MAIN'})+role_labels(soup,{'감자':'MAIN'})
    ask=lambda sel,**kw: rank_recipes([curry,soup],{'confirmed_ingredients':['닭다리살','카레가루','감자','양파'],
                                      'selection_mode':'MAIN_SELECTED','main_ingredients':sel,'role_mode':'STRICT',**kw},labels=lab)
    assert [r['recipe_id'] for r in ask(['닭다리살','카레가루'])['candidates']]==['C']   # 카레가루 SUB is allowed with a MAIN
    assert not ask(['닭다리살','카레가루'],main_selected_rule='ALL_MAIN')['candidates']   # pre-v1 rule for comparison
    assert not ask(['카레가루'])['candidates']                                         # a single selection must be MAIN
    assert [r['recipe_id'] for r in ask(['감자'])['candidates']]==['S']               # 감자 is SUB in the curry
    assert not ask(['닭다리살','양파'],)['candidates'] or ask(['닭다리살','양파'])['candidates'][0]['recipe_id']=='C'
    both=ask(['감자','닭다리살'])['candidates']
    assert [r['recipe_id'] for r in both]==['C']                                       # soup lacks 닭다리살: every selection must be in the recipe


def first_main(recipes, selected, **kw):
    """STRICT run where each recipe's first ingredient is its (required) MAIN: isolates the constraint logic."""
    lab=[x for r in recipes for x in role_labels(r,{r['ingredients'][0]['name']:'MAIN'})]
    return rank_recipes(recipes,{'confirmed_ingredients':[selected],'selection_mode':'MAIN_SELECTED','main_ingredients':[selected],
                                 'role_mode':'STRICT',**kw},labels=lab)


def test_d3_no_spicy_rejects_confirmed_checks_unknown_and_avoids_substring_false_positives():
    hot=dish('H','떡볶이','가래떡','고추장','어묵')
    mild=dish('M','간장떡볶이','가래떡','간장','소고기')
    kimchi=dish('K','김치떡볶이','가래떡','김치','간장')
    paprika=dish('P','파프리카 떡볶이','가래떡','파프리카','피망','간장')
    wasabi=dish('W','떡 꼬치','가래떡','고추냉이','간장')
    ask=lambda **kw: first_main([hot,mild,kimchi,paprika,wasabi],'가래떡',**kw)
    plain=ask()
    assert {r['recipe_id'] for r in plain['ranked_candidates']}=={'H','M','K','P','W'}
    from agent.recommendation.constraints import spicy_restricted
    assert spicy_restricted({'semantic_query':'아이랑 먹을 안 매운 걸로'}) and spicy_restricted({'preferences':{'spicy':'none'}})
    assert not spicy_restricted({'semantic_query':'아이가 먹을 담백한 요리'}) and not spicy_restricted({'preferences':{'spicy':'hot'}})
    for restriction in ({'preferences':{'spicy':'none'}},{'hard_constraints':{'spicy':'none'}}):
        result=ask(**restriction)
        ids=[r['recipe_id'] for r in result['ranked_candidates']+result['review_candidates']]
        assert 'H' not in ids
        checked={r['recipe_id'] for r in result['ranked_candidates'] if r.get('constraint_check')}
        assert checked=={'K','W'} and 'P' not in checked
        order=[r['recipe_id'] for r in result['ranked_candidates']]
        assert max(order.index(x) for x in ('M','P'))<min(order.index(x) for x in ('K','W'))
    assert not ask(preferences={'target':'child'}).get('safety_notice')


def test_d4_exclusion_aliases_derivatives_and_allergy_candidates_are_separated():
    pork=dish('A','김치찌개','김치','삼겹살','두부')
    tuna=dish('B','참치김치찌개','김치','참치','두부')
    ham=dish('C','햄김치찌개','김치','햄','두부')
    titled=dish('D','돼지김치찌개','김치','두부')
    artichoke=dish('E','돼지감자 김치볶음','김치','돼지감자','간장')
    ask=lambda hard: first_main([pork,tuna,ham,titled,artichoke],'김치',hard_constraints=hard)
    result=ask({'excluded_ingredients':['돼지고기']})
    ranked=[r['recipe_id'] for r in result['ranked_candidates']]
    assert 'A' not in ranked and 'D' not in ranked
    assert set(ranked)=={'B','C','E'} and ranked[-1]=='C' and result['ranked_candidates'][-1]['constraint_check']['status']=='CHECK_REQUIRED'
    shrimp=dish('S','새우카레','감자','새우','카레가루')
    jeot=dish('J','감자조림','감자','새우젓','간장')
    seafood=dish('F','해물카레','감자','모듬해물','카레가루')
    beef=dish('V','소고기카레','감자','소고기','카레가루')
    allergy=first_main([shrimp,jeot,seafood,beef],'감자',hard_constraints={'allergens':['새우']})
    assert [r['recipe_id'] for r in allergy['ranked_candidates']]==['V']
    assert [r['recipe_id'] for r in allergy['allergy_check_candidates']]==['F'] and '성분표' in allergy['safety_notice']
    assert 'F' not in [r['recipe_id'] for r in allergy['candidates']+allergy['estimated_candidates']]
    generic=first_main([dish('O','오이고추 두부무침','두부','오이고추'),dish('Q','오이 두부무침','두부','오이')],'두부',
                       hard_constraints={'excluded_ingredients':['오이']})
    assert [(r['recipe_id'],bool(r.get('constraint_check'))) for r in generic['ranked_candidates']]==[('O',True)]


def test_d4_popularity_cannot_lift_a_check_required_candidate():
    clean=dish('A','김치볶음밥','김치','밥','참치'); check=dish('B','햄김치볶음밥','김치','밥','햄')
    pop=[{'menu_id':'DB','score':100,'status':'MEASURED','source':'NAVER_DATALAB','region':'KR','period_start':'2025-12-01',
          'period_end':'2026-11-30','normalization_version':'v'},
         {'menu_id':'DA','score':1,'status':'MEASURED','source':'NAVER_DATALAB','region':'KR','period_start':'2025-12-01',
          'period_end':'2026-11-30','normalization_version':'v'}]
    result=rank_recipes([check,clean],{'confirmed_ingredients':['김치','밥'],'selection_mode':'ALL_AVAILABLE','popularity_enabled':True,
                        'hard_constraints':{'excluded_ingredients':['돼지고기']}},popularity=pop)
    assert [r['recipe_id'] for r in result['ranked_candidates']]==['A','B']


def test_cuts_varieties_and_prep_compare_as_one_ingredient():
    from agent.recommendation.normalization import ingredient_key
    assert {ingredient_key(x) for x in ['닭', '닭다리살', '닭가슴살', '닭고기']} == {'닭고기'}
    assert {ingredient_key(x) for x in ['소고기', '다진 쇠고기', '채썬쇠고기', '소갈비']} == {'쇠고기'}
    assert {ingredient_key(x) for x in ['배추김치', '신김치', '묵은지']} == {'김치'}
    assert ingredient_key('다진마늘') == '마늘' and ingredient_key('다진파') == '대파'
    # Stock, bones and dish-defining cuts stay distinct.
    assert ingredient_key('닭육수') != '닭고기' and ingredient_key('돼지갈비') != '돼지고기' and ingredient_key('백김치') != '김치'
