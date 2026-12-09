from copy import deepcopy
from io import BytesIO
import json
import os
import time
from pathlib import Path
from contextlib import contextmanager

import httpx
from PIL import Image
import pytest
from pydantic import ValidationError

from agent.entrypoints import run_ingredient_recognition,run_menu_recognition_detailed,run_selected_menu_planning
from agent.recognition.errors import RecognitionPermanentError,RecognitionTemporaryError
from agent.recognition.images import DevelopmentImageStore
from agent.recognition.runtime import recognition_runtime,RecognitionLimits
from agent.recognition.vision import OpenAIVisionProvider,MockVisionProvider
from agent.recognition.validator import finalize_observation
from agent.recognition.schemas import MenuRecognitionInput,MenuRecognitionOutput
from agent.recognition.retrieval import CatalogRepository,validate_candidates
from agent.planning.runtime import RequestRuntime


def observation(**changes):
    return {'quality_issues':[],'analysis_possible':True,'has_ingredients':True,
            'ingredients':[{'name':'감자'}],'uncertain_ingredients':[],
            'proposed_status':'SUCCESS','retake':None,**changes}


@pytest.fixture
def image_store(tmp_path,monkeypatch):
    monkeypatch.setenv('APP_ENV','test')
    store=DevelopmentImageStore(tmp_path)
    data=BytesIO();Image.new('RGB',(90,60),'green').save(data,'PNG')
    return store,store.save(data.getvalue())


def openai_client(handler,monkeypatch):
    monkeypatch.setenv('RECOGNITION_VISION_MODEL','test-image-model')
    return OpenAIVisionProvider(httpx.Client(transport=httpx.MockTransport(handler)))


def openai_response(raw):
    return httpx.Response(200,json={'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':json.dumps(raw)}]}]})


def test_openai_uses_inline_prepared_image_and_schema(image_store,monkeypatch):
    store,ref=image_store;calls=[]
    def handle(request):
        body=json.loads(request.content);calls.append(body)
        assert body['text']['format']['strict'] is True and body['store'] is False
        assert body['input'][0]['content'][1]['image_url'].startswith('data:image/jpeg;base64,')
        assert ref not in request.content.decode()
        return openai_response(observation())
    output=run_ingredient_recognition({'image_ref':ref},resolver=store,provider=openai_client(handle,monkeypatch),detailed=True)
    assert output['result']['status']=='SUCCESS' and len(calls)==1
    assert output['analysis']['actual_api_calls']==1


@pytest.mark.parametrize('status,body,code,retry',[
    (401,{},'PROVIDER_AUTHENTICATION',False),(403,{},'PROVIDER_AUTHENTICATION',False),
    (400,{},'PROVIDER_MODEL_INVALID',False),(404,{},'PROVIDER_MODEL_INVALID',False),
    (402,{},'PROVIDER_QUOTA_EXHAUSTED',False),(429,{},'PROVIDER_QUOTA_EXHAUSTED',False),
    (429,{'error':{'code':'rate_limit_exceeded'}},'PROVIDER_RATE_LIMIT',True),
    (429,{'error':{'code':'insufficient_quota'}},'PROVIDER_QUOTA_EXHAUSTED',False),
    (503,{},'PROVIDER_TEMPORARY',True),(504,{},'PROVIDER_TEMPORARY',True)])
def test_openai_error_classification_and_bounded_retries(image_store,monkeypatch,status,body,code,retry):
    store,ref=image_store;calls=[]
    provider=openai_client(lambda request:(calls.append(1) or httpx.Response(status,json=body)),monkeypatch)
    with pytest.raises(RecognitionPermanentError) as e:
        run_ingredient_recognition({'image_ref':ref},resolver=store,provider=provider)
    assert e.value.code==code and e.value.retryable==retry
    assert len(calls)==(2 if retry else 1)


def test_invalid_schema_recovers_once(image_store,monkeypatch):
    store,ref=image_store;calls=[]
    def handle(request):
        calls.append(1)
        return openai_response({'bad':'output'} if len(calls)==1 else observation())
    result=run_ingredient_recognition({'image_ref':ref},resolver=store,provider=openai_client(handle,monkeypatch),detailed=True)
    assert result['result']['status']=='SUCCESS' and len(calls)==2
    assert result['analysis']['statistics']['retries']==1


def test_persistently_invalid_schema_is_not_retake(image_store,monkeypatch):
    store,ref=image_store;calls=[]
    provider=openai_client(lambda request:(calls.append(1) or openai_response(observation(ingredients=[]))),monkeypatch)
    with pytest.raises(RecognitionPermanentError,match='PROVIDER_RESPONSE_INVALID'):
        run_ingredient_recognition({'image_ref':ref},resolver=store,provider=provider)
    assert len(calls)==2


def test_missing_openai_key_costs_zero_calls(image_store,monkeypatch):
    store,ref=image_store;monkeypatch.delenv('OPENAI_API_KEY',raising=False)
    monkeypatch.setenv('RECOGNITION_VISION_MODEL','test-model')
    runtime=recognition_runtime()
    with pytest.raises(RecognitionPermanentError,match='CONFIGURATION_ERROR'):
        run_ingredient_recognition({'image_ref':ref},resolver=store,provider=OpenAIVisionProvider(),runtime=runtime)
    assert runtime.counts['vision_calls']==0


@pytest.mark.parametrize('changes',[
    {'ingredients':[]}, {'has_ingredients':False}, {'analysis_possible':False},
    {'proposed_status':'NOT_INGREDIENT'}, {'quality_issues':['NOT_INGREDIENT']},
    {'uncertain_ingredients':[{'name':'감자','reason':'가림'}]},
])
def test_observation_contradictions_fail(changes):
    with pytest.raises((RecognitionPermanentError,ValidationError)):
        finalize_observation(observation(**changes))


@pytest.mark.parametrize('code',['BLUR','LOW_LIGHT','OCCLUDED','TOO_FAR','GLARE','UNIDENTIFIABLE'])
def test_quality_retake_states(code):
    raw=observation(ingredients=[],analysis_possible=False,quality_issues=[code],proposed_status='RETAKE_REQUIRED',
        retake={'reason_code':code,'reason':'구분하기 어렵습니다.','guidance':'다시 촬영해 주세요.'})
    assert finalize_observation(raw).status=='RETAKE_REQUIRED'


def test_clear_nonfood_is_business_result():
    assert finalize_observation(observation(ingredients=[],has_ingredients=False,proposed_status='NOT_INGREDIENT')).status=='NOT_INGREDIENT'


class Repository:
    data_mode='live';max_distance=.5
    def __init__(self):
        self.original={'recipe_id':'R1','dish_id':'D1','version':1,'title':'감자전','verification':'imported',
            'ingredients':[{'key':'p','name':'감자','group':'주재료'},{'key':'s','name':'소금','group':'양념'}],
            'steps':[{'instruction':'감자를 익힌다.'}]}
        self.vector_calls=0;self.reads=0
    def by_id(self,q):return [deepcopy(self.original)] if q in {'R1','D1'} else []
    def by_title(self,q,exact=True):return [deepcopy(self.original)] if q=='감자전' else []
    def get_original(self,rid):self.reads+=1;return deepcopy(self.original) if rid=='R1' else None
    def get_curated(self,rid):return None
    def recommendation_data(self,request,runtime):
        return {'recipes':[deepcopy(self.original)],'labels':[],'popularity':[]}
    def vector_search(self,q,runtime):
        self.vector_calls+=1
        return [{**deepcopy(self.original),'cosine_distance':.2}]


@pytest.mark.parametrize('query',[{'kind':'MENU_ID','menu_id':'R1'},{'kind':'MENU_ID','menu_id':'D1'},
                                    {'kind':'TEXT','text':'감자전'}])
def test_exact_lookup_uses_no_external_calls(query):
    repo=Repository();result=run_menu_recognition_detailed(query,repository=repo)
    assert result['status']=='CANDIDATES' and repo.vector_calls==0
    assert result['statistics']['llm_calls']==result['statistics']['embedding_calls']==0
    assert result['candidates'][0]['review_status']=='UNREVIEWED'
    assert result['execution_trace'][-1]['node']=='finalize'


@pytest.mark.parametrize('query',[{'kind':'TEXT','text':'감자, 양파, 당근'},
                                    {'kind':'INGREDIENTS','ingredients':[{'name':'감자'}]}])
def test_confirmed_ingredients_do_not_reanalyze_images(query):
    repo=Repository();result=run_menu_recognition_detailed(query,repository=repo)
    assert repo.vector_calls==0 and result['statistics']['vision_calls']==0
    candidate=result['candidates'][0]
    assert candidate['matched_ingredients']==['감자'] and candidate['additional_ingredients']==['소금']
    assert candidate['cosine_distance'] is None and candidate['retrieval_method']=='exact_id'
    assert result['statistics']['policy_version']=='recommendation/v4.4'


def test_image_graph_stops_before_search(image_store):
    store,ref=image_store;repo=Repository()
    result=run_menu_recognition_detailed({'kind':'IMAGE','image_ref':ref},repository=repo,resolver=store,provider=MockVisionProvider())
    assert result['status']=='INGREDIENT_RESULT' and not result['candidates'] and repo.vector_calls==0
    assert [x['node'] for x in result['execution_trace']]==['validate_input','inspect_image','validate_vision','finalize']


@pytest.mark.parametrize('text',['날씨 알려줘','주식 추천해줘','코딩 설명'])
def test_unrelated_text_never_calls_ai(text):
    result=run_menu_recognition_detailed({'kind':'TEXT','text':text},repository=Repository())
    assert result['status']=='LIMITED' and result['statistics']['llm_calls']==0


@pytest.mark.parametrize('row',[{'recipe_id':'missing'}, {'recipe_id':'R1','version':2,'dish_id':'D1'},
    {'recipe_id':'R1','version':1,'dish_id':'wrong'}, {'recipe_id':'R1','version':1,'dish_id':'D1','cosine_distance':.8}])
def test_candidates_revalidate_identity_version_score(row):
    assert validate_candidates(Repository(),[row],'vector',['감자'])==[]


def test_existing_embedding_shape_and_threshold_reused():
    repo=CatalogRepository()
    from app.services import catalog_embedding
    from app.repositories.catalog import PILOT_MAX_COSINE_DISTANCE
    assert repo.embedding_function is catalog_embedding.query_vector
    assert repo.embedding_model==catalog_embedding.MODEL and repo.dimensions==1536
    assert repo.max_distance==PILOT_MAX_COSINE_DISTANCE==.5


def test_version_change_blocks_before_planning():
    with pytest.raises(RecognitionPermanentError,match='RECIPE_VERSION_CHANGED'):
        run_selected_menu_planning({'recipe_ids':['R1'],'selected_recipes':[{'recipe_id':'R1','recipe_version':2}],
            'servings':2,'preferences':{},'appliance_ids':[]},repository=Repository(),runtime=RequestRuntime())


def test_selected_menu_preserves_conditions_and_pins_snapshot(monkeypatch):
    import agent.entrypoints
    captured=[]
    def plan(data,**options):
        captured.append((data,options));return {'plan_status':'LIMITED'}
    monkeypatch.setattr(agent.entrypoints,'run_plan_detailed',plan)
    repo=Repository()
    payload={'recipe_ids':['R1'],'selected_recipes':[{'recipe_id':'R1','recipe_version':1}],
        'servings':4,'preferences':{'R1':{'spicy':'low','salt':'normal'}},'appliance_ids':['owned']}
    result=run_selected_menu_planning(payload,repository=repo,capacities={'tool:board':2},runtime=RequestRuntime())
    assert result['plan_status']=='LIMITED'
    data,options=captured[0]
    assert data['servings']==4 and data['appliance_ids']==['owned'] and data['preferences']['R1']['spicy']=='low'
    repo.original['version']=2
    assert options['repository'].get_original('R1')['version']==1
    assert options['capacities']=={'tool:board':2}


def test_multiple_selected_menus_keep_order_and_limit(monkeypatch):
    from agent.recognition.planning import SelectedMenuInput
    base={'recipe_ids':['R1','R2'],'selected_recipes':[{'recipe_id':'R1','recipe_version':1},{'recipe_id':'R2','recipe_version':1}],
        'servings':2,'preferences':{},'appliance_ids':[]}
    assert len(SelectedMenuInput.model_validate(base).selected_recipes)==2
    with pytest.raises(ValidationError):SelectedMenuInput.model_validate({**base,'servings':5})
    with pytest.raises(ValidationError):SelectedMenuInput.model_validate({**base,'selected_recipes':list(reversed(base['selected_recipes']))})


def test_request_cache_and_deadline(image_store):
    store,ref=image_store;provider=MockVisionProvider();runtime=recognition_runtime()
    for _ in range(2):run_ingredient_recognition({'image_ref':ref},resolver=store,provider=provider,runtime=runtime)
    assert runtime.counts['vision_calls']==1
    class Slow(MockVisionProvider):
        def analyze(self,*args,**kwargs):time.sleep(.5);return super().analyze(*args,**kwargs)
    runtime=recognition_runtime(limits=RecognitionLimits(seconds=.2))
    started=time.perf_counter()
    with pytest.raises(RecognitionTemporaryError,match='PROVIDER_TIMEOUT'):
        run_ingredient_recognition({'image_ref':ref},resolver=store,provider=Slow(),runtime=runtime)
    assert time.perf_counter()-started<.4 and runtime.counts['vision_calls']==1


def test_development_store_cleanup_is_bounded(image_store,tmp_path):
    store,ref=image_store;p=store.path_for(ref)
    os.utime(p,(0,0));other=tmp_path/'keep.txt';other.write_text('keep')
    assert store.cleanup()==1 and other.exists()


def test_cli_image_uses_shared_resolver(tmp_path,monkeypatch,capsys):
    from agent.recognition.cli import main
    from agent.recognition import cli
    image=tmp_path/'sample.png';Image.new('RGB',(40,40),'green').save(image)
    monkeypatch.setattr(cli,'BACKEND',tmp_path)
    monkeypatch.setenv('APP_ENV','test')
    assert main(['--image','sample.png','--provider','mock'])==0
    output=json.loads(capsys.readouterr().out)
    assert output['analysis']['provider']=='mock' and output['analysis']['actual_api_calls']==0
    assert str(tmp_path) not in json.dumps(output)


def test_eval_rejects_path_escape(tmp_path):
    from agent.recognition.cli import sample_path
    outside=tmp_path.parent/'outside.jpg'
    with pytest.raises(RecognitionPermanentError):sample_path(outside,tmp_path)


def test_branch_from_observation_partial_and_retake():
    # Some ingredients clear despite blur: partial success, the rest stays for the user to confirm.
    partial=finalize_observation(observation(ingredients=[{'name':'달걀'},{'name':'우유'}],quality_issues=['BLUR'],
        uncertain_ingredients=[{'name':'소스류','reason':'흐림'},{'name':'채소','reason':'흐림'}]))
    assert partial.status=='SUCCESS' and [x.name for x in partial.ingredients]==['달걀','우유']
    # Categories are never confirmed; with blur most of the scene is unreadable -> retake with guidance.
    blurred=finalize_observation(observation(ingredients=[{'name':'달걀'},{'name':'유제품'},{'name':'채소'}],quality_issues=['BLUR'],
        uncertain_ingredients=[{'name':'고기','reason':'흐림'}]))
    assert blurred.status=='RETAKE_REQUIRED' and blurred.retake.reason_code=='BLUR' and blurred.retake.guidance
    # A clear photo is never sent to retake because of uncertain extras.
    clear=finalize_observation(observation(ingredients=[{'name':'감자'}],uncertain_ingredients=[{'name':'고구마','reason':'비슷함'},{'name':'채소','reason':'?'}]))
    assert clear.status=='SUCCESS'
    only_category=finalize_observation(observation(ingredients=[{'name':'채소'}]))
    assert only_category.status=='RETAKE_REQUIRED' and only_category.retake.reason_code=='UNIDENTIFIABLE'
