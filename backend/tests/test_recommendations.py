from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from copy import deepcopy
from threading import Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import main
from app.core import config
from app.repositories.db import Failure, initialize
from app.schemas.recommendations import RecommendationInput
from app.services import recommendations as service
from agent.entrypoints import run_menu_recognition_detailed


class Repository:
    def __init__(self):
        self.calls=0
        self.rows=[{'recipe_id':f'R{i:02}','dish_id':f'D{i:02}','version':1,'title':f'감자요리{i}',
                    'verification':'imported','steps':[{'instruction':'익힌다'}],
                    'ingredients':[{'key':'p','name':'감자','group':'주재료'},
                                   {'key':'o','name':'양파','group':'부재료'}]} for i in range(12)]
    def recommendation_data(self,request,runtime):
        self.calls+=1
        return {'recipes':deepcopy(self.rows),'labels':[],'popularity':[]}


@pytest.fixture
def setup(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'DATA',tmp_path);initialize()
    repo=Repository();execute=service.execute
    monkeypatch.setattr(service,'execute',lambda body,**opts:execute(body,repository=repo,**opts))
    main.app.dependency_overrides[main.owner]=lambda:'user-a'
    with TestClient(main.app) as client:
        yield client,repo
    main.app.dependency_overrides.clear()


def body(**changes):
    return {'request_context_id':'screen-a','request_revision':1,'confirmed_ingredients':['감자','양파'],
            'selection_mode':'ALL_AVAILABLE',**changes}


def post(client,payload,key=None):
    return client.post('/v1/recommendations',json=payload,headers={'Idempotency-Key':key or str(uuid4())})


def test_graph_api_and_pages_have_identical_order_and_no_extra_graph_calls(setup):
    client,repo=setup
    direct=run_menu_recognition_detailed({'kind':'RECOMMEND','recommendation':{'confirmed_ingredients':['감자','양파'],'selection_mode':'ALL_AVAILABLE'}},repository=Repository())
    key=str(uuid4());first=post(client,body(),key)
    assert first.status_code==200,first.text
    result=first.json();seen=list(result['items'])
    assert len(seen)==5 and not result['candidates'] and len(result['estimated_candidates'])==5
    while result['has_more']:
        result=client.get('/v1/recommendations/'+result['recommendation_set_id'],params={'cursor':result['next_cursor']}).json()
        seen+=result['items']
    assert [r['recipe_id'] for r in seen]==[r['recipe_id'] for r in direct['ranked_candidates']]
    assert len({r['recipe_id'] for r in seen})==12 and repo.calls==1
    assert post(client,body(),key).json()['cache_hit']
    assert post(client,body()).json()['cache_hit'] and repo.calls==1


def test_owner_isolation_idempotency_and_changed_input_invalidation(setup):
    client,repo=setup;key=str(uuid4());first=post(client,body(),key).json()
    assert post(client,body(request_revision=2),key).status_code==409
    main.app.dependency_overrides[main.owner]=lambda:'user-b'
    assert client.get('/v1/recommendations/'+first['recommendation_set_id'],params={'cursor':first['next_cursor']}).status_code==404
    main.app.dependency_overrides[main.owner]=lambda:'user-a'
    assert post(client,body(request_revision=2,confirmed_ingredients=['감자'])).status_code==200
    stale=client.get('/v1/recommendations/'+first['recommendation_set_id'],params={'cursor':first['next_cursor']})
    assert stale.status_code==409 and stale.json()['error']['code']=='STALE_RECOMMENDATION'


def test_wait_input_does_not_fetch_source_and_expired_pages_cannot_be_read(setup,monkeypatch):
    client,repo=setup;waiting=post(client,body(selection_mode=None)).json()
    assert waiting['status']=='WAIT_INPUT' and repo.calls==0
    first=post(client,body(request_revision=2)).json();now=service.time.time()
    monkeypatch.setattr(service.time,'time',lambda:now+service.TTL_SECONDS+1)
    assert client.get('/v1/recommendations/'+first['recommendation_set_id'],params={'cursor':first['next_cursor']}).status_code==410


def test_late_old_generation_cannot_overwrite_new_input(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'DATA',tmp_path);initialize()
    started,release=Event(),Event();repo=Repository()
    execute=service.execute
    def slow(payload):
        started.set();assert release.wait(10)
        return execute(payload,repository=repo)
    with ThreadPoolExecutor(max_workers=2) as pool:
        old=pool.submit(service.submit,'user-a',str(uuid4()),RecommendationInput(**body()),runner=slow)
        assert started.wait(5)
        newer=service.submit('user-a',str(uuid4()),RecommendationInput(**body(request_revision=2)),runner=lambda p:execute(p,repository=repo))
        release.set()
        with pytest.raises(Failure,match='늦은 결과'):
            old.result(timeout=10)
    assert service.page('user-a',newer['recommendation_set_id'],newer['next_cursor'])['items']


def test_both_compatibility_adapters_call_graph_and_keep_its_order(setup,monkeypatch):
    client,repo=setup
    monkeypatch.setattr(main.catalog,'read_catalog',lambda:nullcontext(None))
    monkeypatch.setattr(main.catalog,'_recipes_by_id',lambda _,ids:{r['recipe_id']:r for r in repo.rows if r['recipe_id'] in ids})
    catalog=client.get('/v1/catalog/recipes',params=[('ingredient','감자'),('ingredient','양파')]).json()['items']
    legacy=client.post('/v1/recipe-recommendations',json={'ingredients':['감자','양파']},headers={'Idempotency-Key':str(uuid4())}).json()['items']
    assert [r['recipe_id'] for r in catalog]==[r['recipe_id'] for r in legacy]==[f'R{i:02}' for i in range(12)]
    assert catalog[0]['selection']=={'origin':'COMPATIBILITY','user_confirmed':False}
    assert repo.calls==2


def test_invalid_agent_output_releases_pending_state_for_explicit_retry(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'DATA',tmp_path);initialize()
    data=RecommendationInput(**body())
    with pytest.raises(Failure) as error:
        service.submit('user-a',str(uuid4()),data,runner=lambda _: {'invalid':True})
    assert error.value.status==503
    response=service.submit('user-a',str(uuid4()),data,runner=lambda b:service.execute(b,repository=Repository()))
    assert response['items']


def test_duplicate_inflight_request_never_calls_graph_twice(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'DATA',tmp_path);initialize()
    started,release=Event(),Event();key=str(uuid4());data=RecommendationInput(**body())
    def slow(payload):
        started.set();assert release.wait(10)
        return service.execute(payload,repository=Repository())
    with ThreadPoolExecutor(max_workers=1) as pool:
        first=pool.submit(service.submit,'user-a',key,data,runner=slow)
        assert started.wait(5)
        try:
            with pytest.raises(Failure) as error:
                service.submit('user-a',key,data,runner=lambda _: pytest.fail('duplicate Graph call'))
            assert error.value.code=='RECOMMENDATION_IN_PROGRESS'
        finally:release.set()
        assert first.result(timeout=10)['items']
