from copy import deepcopy

import pytest

from agent.entrypoints import run_menu_recognition_detailed
from agent.recognition.quality import ingredient_key, ingredient_score, ingredient_order, title_order
from agent.recognition.retrieval import validate_candidates
from agent.recognition.candidate_review import propose


@pytest.mark.parametrize('left,right,equal', [
    ('셀러리','샐러리',True), ('계란','달걀',True), ('미니파프리카','미니 파프리카',True),
    ('다진마늘','다진 마늘',True), ('돼지고기','삼겹살',False), ('우유','두유',False),
    ('달걀','달걀흰자',False), ('대파','쪽파',False), ('파프리카','미니 파프리카',False),
    ('소금','설탕',False),
])
def test_comparison_aliases_do_not_merge_subtypes_or_substitutes(left,right,equal):
    assert (ingredient_key(left)==ingredient_key(right)) is equal


def row(rid, title, ingredients):
    return {'recipe_id':rid,'dish_id':'dish-'+rid,'version':1,'title':title,
            'verification':'imported','ingredients':[{'key':str(i),**item} for i,item in enumerate(ingredients)],
            'steps':[{'instruction':'원문 조리 단계'}]}


class Repository:
    max_distance=.5
    def __init__(self, rows):self.rows={r['recipe_id']:deepcopy(r) for r in rows}
    def get_original(self,rid):return deepcopy(self.rows.get(rid))
    def get_curated(self,rid):return None


def test_alias_match_preserves_raw_names_and_does_not_list_owned_as_missing():
    raw=row('R','채소요리',[{'name':'샐러리'},{'name':'미니파프리카'},{'name':'계란'},{'name':'소금'}])
    repo=Repository([raw])
    candidates=validate_candidates(repo,[raw],'exact_id',['셀러리','미니 파프리카','달걀'])
    assert candidates[0].matched_ingredients==['샐러리','미니파프리카','계란']
    assert candidates[0].additional_ingredients==['소금']
    assert repo.rows['R']==raw


def test_multi_ingredient_candidate_beats_single_match_even_with_vector_advantage():
    multi=row('M','채소볶음',[{'name':'감자'},{'name':'양파'},{'name':'소금'}])
    single={**row('S','감자요리',[{'name':'감자'}]),'cosine_distance':.01}
    assert sorted([single,multi],key=lambda r:ingredient_order(r,['감자','양파']))[0]['recipe_id']=='M'


def test_missing_core_and_basic_seasonings_are_distinct_and_not_assumed_owned():
    raw=row('R','카레',[{'name':'카레','group':'주재료'},{'name':'감자','group':'부재료'},
                      {'name':'소금','group':'양념'},{'name':'우유','group':'양념'}])
    _,matched,missing,detail=ingredient_score(raw,['감자'])
    assert matched==['감자'] and set(missing)=={'카레','소금','우유'}
    assert detail['missing_explicit_core']==['카레']
    assert detail['missing_basic_seasonings']==['소금']
    assert not detail['ready_to_cook_claimed']


def test_unknown_core_is_not_inferred_from_title_or_ingredient_order():
    detail=ingredient_score(row('R','감자요리',[{'name':'감자','group':'재료'}]),['감자'])[3]
    assert detail['explicit_core_coverage'] is None
    assert '주재료 분류 미확인' in detail['reason']


def test_exact_and_alias_titles_survive_many_earlier_recipe_ids():
    variants=[row('A'+str(i),'카레소스 요리 '+str(i),[]) for i in range(40)]
    exact=row('Z','카레라이스',[])
    assert sorted(variants+[exact],key=lambda r:title_order(r,'카레라이스'))[0] is exact
    assert sorted(variants+[exact],key=lambda r:title_order(r,'카레'))[0] is exact
    egg=row('Z2','계란말이',[])
    assert sorted([row('A','쑥호두달걀말이',[]),egg],key=lambda r:title_order(r,'달걀말이'))[0] is egg


def test_unreviewed_representative_does_not_gain_bonus():
    detail=ingredient_score(row('MF-8-v1','카레라이스',[{'name':'감자'}]),['감자'])[3]
    assert detail['reviewed_representative'] is False


class SearchRepository(Repository):
    def search_titles(self,text):return []
    def vector_search(self,*args):raise AssertionError('unknown menu must not trigger semantic substitution')


@pytest.mark.parametrize('query',['치킨 가라아게','화성돌가루찜'])
def test_unknown_menu_is_no_match_without_semantic_substitution(query):
    from agent.recognition.runtime import recognition_runtime
    from agent.tests.test_recognition_text_conditions import LLM
    # G01: an unknown name goes to the intent step (one call); a MENU answer is looked up by title only.
    result=run_menu_recognition_detailed({'kind':'TEXT','text':query},repository=SearchRepository([]),
                                         runtime=recognition_runtime(llm=LLM(intent='MENU',menu_name=query)))
    assert result['status']=='NO_MATCH' and not result['candidates']
    assert result['statistics']['embedding_calls']==0


class IngredientRepository(Repository):
    def recommendation_data(self,request,runtime):return {'recipes':list(self.rows.values()),'labels':[],'popularity':[]}
    def ingredient_search(self,names):return list(self.rows.values())
    def vector_search(self,*args):raise AssertionError('enough DB candidates must not request embedding')


def test_db_combinations_use_no_embedding_and_expose_explanations_in_existing_statistics():
    rows=[row(str(i),'요리'+str(i),[{'name':'감자','group':'주재료'},{'name':'양파','group':'부재료'},{'name':'소금','group':'양념'}]) for i in range(4)]
    result=run_menu_recognition_detailed({'kind':'INGREDIENTS','ingredients':[{'name':'감자'},{'name':'양파'}]},repository=IngredientRepository(rows))
    assert len(result['candidates'])==3 and result['statistics']['embedding_calls']==0
    assert all(len(c['matched_ingredients'])==2 for c in result['candidates'])
    assert len(result['statistics']['recommendation_details'])==3


def test_representative_export_is_only_a_proposal_and_preserves_source():
    rows=[row('R1','카레라이스',[]),row('R2','특별 카레 요리',[])]
    original=deepcopy(rows)
    result=propose(rows)
    assert rows==original and result['review_required']
    assert all(c['review_status']=='CANDIDATE' and not c['ranking_bonus_applied'] for c in result['candidates'])
    assert not result['popularity_data_available'] and result['database_writes']==0
