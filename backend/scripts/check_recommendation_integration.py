"""Real localhost HTTP + read-only catalog integration; never prints bearer credentials."""
import json
from pathlib import Path
import sys
import time
from uuid import uuid4

import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    names=['감자','양파','당근']
    ledger=ROOT/'.local/recommendation-v4-graph-ledger.json'
    def count():return len(json.loads(ledger.read_text(encoding='utf-8'))) if ledger.exists() else 0
    report={'kind':'actual-localhost-api-and-read-only-shared-catalog','public_database_writes':0,
            'local_session_writes':True,'independent_accuracy':'NOT_MEASURED','cases':{}}
    with httpx.Client(base_url='http://127.0.0.1:18660',timeout=45) as client:
        token=client.post('/v1/guest-tokens').json()['access_token']
        headers={'Authorization':'Bearer '+token,'Idempotency-Key':str(uuid4())}
        body={'request_context_id':'smoke-'+uuid4().hex,'request_revision':1,
              'confirmed_ingredients':names,'selection_mode':'ALL_AVAILABLE'}
        before=count();started=time.perf_counter()
        response=client.post('/v1/recommendations',json=body,headers=headers)
        if response.status_code!=200:raise RuntimeError('RECOMMENDATION_HTTP_'+str(response.status_code))
        first=response.json();after_first=count()
        report['first_page_sec']=round(time.perf_counter()-started,4)
        assert len(first['items'])==5 and first['has_more']
        second=client.get('/v1/recommendations/'+first['recommendation_set_id'],
                          params={'cursor':first['next_cursor']},headers=headers)
        assert second.status_code==200 and len(second.json()['items'])==5
        assert not ({r['recipe_id'] for r in first['items']} & {r['recipe_id'] for r in second.json()['items']})
        cached=client.post('/v1/recommendations',json=body,headers=headers)
        assert cached.status_code==200 and cached.json()['cache_hit']
        report['cases']['page_and_idempotency_extra_graph_calls']=count()-after_first
        assert count()==after_first
        catalog=client.get('/v1/catalog/recipes',params=[('ingredient',n) for n in names],headers=headers)
        assert catalog.status_code==200
        legacy=client.post('/v1/recipe-recommendations',json={'ingredients':names},
                           headers={**headers,'Idempotency-Key':str(uuid4())})
        assert legacy.status_code==200
        ids=[r['recipe_id'] for r in first['items']]
        assert ids==[r['recipe_id'] for r in catalog.json()['items'][:5]]==[r['recipe_id'] for r in legacy.json()['items'][:5]]
        token2=client.post('/v1/guest-tokens').json()['access_token']
        isolated=client.get('/v1/recommendations/'+first['recommendation_set_id'],
                            params={'cursor':first['next_cursor']},headers={'Authorization':'Bearer '+token2})
        assert isolated.status_code==404
        changed=client.post('/v1/recommendations',json={**body,'request_revision':2,'confirmed_ingredients':['감자','양파']},
                            headers={**headers,'Idempotency-Key':str(uuid4())})
        assert changed.status_code==200
        stale=client.get('/v1/recommendations/'+first['recommendation_set_id'],params={'cursor':first['next_cursor']},headers=headers)
        assert stale.status_code==409 and stale.json()['error']['code']=='STALE_RECOMMENDATION'
        report['cases'].update(owner_isolation=404,old_set_after_condition_change=409,
                              actual_http_graph_invocations=count()-before,first_recipe_ids=ids,
                              first_page_role_statuses=[r['recommendation_status'] for r in first['items']],
                              catalog_legacy_order_equal=True)
    from playground.bootstrap import prepare_playground
    prepare_playground(ROOT)
    from agent.entrypoints import run_menu_recognition_detailed
    detailed=run_menu_recognition_detailed({'kind':'RECOMMEND','recommendation':{
        'confirmed_ingredients':names,'selection_mode':'ALL_AVAILABLE'}})
    compat=run_menu_recognition_detailed({'kind':'INGREDIENTS','ingredients':[{'name':n} for n in names]})
    assert ids==[r['recipe_id'] for r in detailed['ranked_candidates'][:5]]
    assert ids[:3]==[r['recipe_id'] for r in compat['candidates']]
    report['cases']['direct_graph_and_legacy_graph_equal']=True
    report['data_status']=detailed['data_status']
    report['external_ai_calls']={k:detailed['statistics'][k]+compat['statistics'][k] for k in ['llm_calls','vision_calls','embedding_calls']}
    report['normal_candidates']=len(detailed['candidates'])
    report['estimated_candidates']=len(detailed['estimated_candidates'])
    report['review_candidates']=len(detailed['review_candidates'])
    (ROOT/'.local/recommendation-v4-live-integration.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
