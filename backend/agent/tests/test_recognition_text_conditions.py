"""TEXT requests: explicit conditions (evaluation-policy-v1 D3/D4), no menu substitution, branches."""
from copy import deepcopy

import pytest

from agent.entrypoints import run_menu_recognition_detailed
from agent.recognition.runtime import recognition_runtime


def recipe(rid, title, *names):
    return {'recipe_id':rid,'dish_id':'D'+rid,'version':1,'title':title,'verification':'imported',
            'ingredients':[{'key':f'k{i}','name':n,'group':'재료'} for i,n in enumerate(names)],
            'steps':[{'instruction':'끓인다.'}]}


class Catalog:
    data_mode='live';max_distance=.5
    def __init__(self,*rows):
        self.rows={r['recipe_id']:r for r in rows};self.vector_calls=0
    def search_titles(self,text):
        return [deepcopy(r) for r in self.rows.values() if text.replace(' ','') in r['title'].replace(' ','')]
    def by_title(self,text,exact=True):return self.search_titles(text)
    def by_id(self,q):return []
    def get_original(self,rid):return deepcopy(self.rows.get(rid))
    def get_curated(self,rid):return None
    def vector_search(self,q,runtime,limit=3):
        self.vector_calls+=1;return [{**deepcopy(r),'cosine_distance':.1} for r in self.rows.values()]
    def recommendation_data(self,request,runtime):
        return {'recipes':[deepcopy(r) for r in self.rows.values()],'labels':[],'popularity':[]}


class LLM:
    model='fake'
    def __init__(self,**intent):
        self.intent={'menu_name':None,'ingredients':[],'excluded_ingredients':[],'allergens':[],
                     'required_ingredients':[],'no_spicy':False,**intent}
    def ready(self):pass
    def structured(self,system,data,schema,timeout):return deepcopy(self.intent),{}


def run(text,catalog,**intent):
    return run_menu_recognition_detailed({'kind':'TEXT','text':text},repository=catalog,
                                         runtime=recognition_runtime(llm=LLM(**intent)))


STEWS=[recipe('A','김치찌개','김치','돼지고기','두부'),recipe('B','참치김치찌개','김치','참치','두부'),
       recipe('C','햄김치찌개','김치','햄','두부')]


def test_excluded_ingredient_from_text_removes_confirmed_and_ranks_unknown_last():
    result=run('김치찌개 먹고 싶은데 돼지고기는 빼줘',Catalog(*STEWS),intent='MENU',menu_name='김치찌개',excluded_ingredients=['돼지고기'])
    assert [c['recipe_id'] for c in result['candidates']]==['B','C']
    conditions=result['statistics']['text_conditions']
    assert conditions['excluded']==['A'] and conditions['check_required'][0]['recipe_id']=='C'


def test_allergy_unconfirmed_recipes_are_never_offered():
    catalog=Catalog(recipe('S','새우카레','새우','카레가루'),recipe('F','해물카레','모듬해물','카레가루'),recipe('K','카레라이스','감자','카레가루'))
    result=run('새우 알레르기 있어. 카레 추천해줘',catalog,intent='MENU',menu_name='카레',allergens=['새우'])
    assert [c['recipe_id'] for c in result['candidates']]==['K'] and 'ALLERGY_CHECK_REQUIRED' in result['issues']
    assert result['statistics']['text_conditions']['allergy_check'][0]['recipe_id']=='F'


def test_required_ingredient_and_unknown_menu_is_not_substituted():
    catalog=Catalog(recipe('G','갈비찜','소갈비','무'),recipe('P','돼지갈비찜','돼지갈비','무'),recipe('R','해장라면','라면'))
    result=run('소갈비로 갈비찜 하고 싶어',catalog,intent='MENU',menu_name='갈비찜',required_ingredients=['소갈비'])
    assert [c['recipe_id'] for c in result['candidates']]==['G']
    missing=run('짜장면 만들고 싶어',catalog,intent='MENU',menu_name='짜장면')
    assert missing['status']=='NO_MATCH' and not missing['candidates'] and catalog.vector_calls==0


@pytest.mark.parametrize('intent,issue',[('RECOMMEND','RECOMMENDATION_DETAILS_REQUIRED'),('UNRELATED','UNRELATED_INPUT')])
def test_general_and_unrelated_requests_get_their_own_issue(intent,issue):
    result=run('오늘 뭐 해먹지?',Catalog(*STEWS),intent=intent)
    assert result['status']=='LIMITED' and issue in result['issues'] and not result['candidates']


def test_ungrounded_condition_and_menu_with_listed_items_are_handled():
    assert run('김치찌개 먹고 싶어',Catalog(*STEWS),intent='MENU',menu_name='김치찌개',excluded_ingredients=['참치'])['issues']==['TEXT_INTENT_UNGROUNDED']
    tolerant=run('김치 있는데 김치찌개 먹고 싶어',Catalog(*STEWS),intent='MENU',menu_name='김치찌개',ingredients=[{'name':'김치'}])
    assert tolerant['status']=='CANDIDATES'


def test_seasoning_only_ingredients_ask_for_a_main_ingredient():
    result=run_menu_recognition_detailed({'kind':'INGREDIENTS','ingredients':[{'name':n} for n in ['소금','설탕','식용유']]},
                                         repository=Catalog(*STEWS))
    assert result['status']=='LIMITED' and result['issues']==['NON_SEASONING_INGREDIENT_REQUIRED']
    direct=run_menu_recognition_detailed({'kind':'RECOMMEND','recommendation':{'confirmed_ingredients':['소금','설탕'],
                                          'selection_mode':'ALL_AVAILABLE'}},repository=Catalog(*STEWS))
    assert direct['status']=='WAIT_INPUT'


def test_structured_preferences_do_not_force_semantic_gating():
    from agent.recognition.recommendation_schemas import RecommendationRequest
    assert RecommendationRequest(preferences={'spicy':'none','target':'child'}).semantic_query is None
    assert RecommendationRequest(preferences={'style':'soup'}).semantic_query is None
    assert RecommendationRequest(preferences={'mood':'비 오는 날'}).semantic_query=='mood: 비 오는 날'
