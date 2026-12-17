"""Backend adapters and storage only. All recommendation execution enters Recognition."""
import hashlib
import json
import time

from app.repositories.db import Failure, demand, find, put, read, transaction, uid

TTL_SECONDS=900


def _page(snapshot,offset=0,*,cache_hit=False):
    from app.schemas.recommendations import RecommendationPage
    result=snapshot['result']
    items=[]
    for row in result['ranked_candidates'][offset:offset+5]:
        source=result.get('recipe_snapshots',{}).get(row['recipe_id'],{})
        items.append({**source,**row,'title':row['menu_name'],'used':row['matched_ingredients'],
                      'missing':row['missing_ingredients'],'missing_seasonings':row.get('missing_seasonings',[]),
                      'match_reason':row.get('explanation') or ' · '.join(row['reasons'])})
    cursor=next((key for key,value in snapshot['cursors'].items() if value==offset+5),None)
    return RecommendationPage(
        recommendation_set_id=snapshot['id'],status=result['status'],next_cursor=cursor,has_more=cursor is not None,
        items=items,candidates=[r for r in items if r['recommendation_status']=='NORMAL'],
        estimated_candidates=[r for r in items if r['recommendation_status']=='ESTIMATED'],
        review_candidates=result.get('review_candidates',[])[:10],selection=result.get('selection',{}),
        allergy_check_candidates=[{'recipe_id':r['recipe_id'],'menu_name':r['menu_name'],'constraint_check':r.get('constraint_check')}
                                  for r in result.get('allergy_check_candidates',[])[:10]],
        safety_notice=result.get('safety_notice'),
        issues=result.get('issues',[]),policy_version=result.get('policy_version'),
        statistics=result.get('statistics',{}),cache_hit=cache_hit).model_dump(mode='json')


def _active(db,owner,snapshot):
    demand(snapshot['expires_at']>time.time(),'RECOMMENDATION_EXPIRED','추천이 만료됐어요. 다시 요청해 주세요.',410)
    current=read(db,'recommendation_context',owner,snapshot['context'])
    demand(current.get('set_id')==snapshot['id'] and current['revision']==snapshot['revision'],
           'STALE_RECOMMENDATION','입력이 변경됐어요. 현재 추천을 확인해 주세요.')


def submit(owner,key,body,*,runner=None):
    """Admit, execute outside the storage lock, then commit only the current generation."""
    key=str(key)
    payload=body.model_dump(mode='json')
    digest=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    context_id=body.request_context_id;revision=body.request_revision;now=time.time()
    with transaction(owner=owner) as db:
        current=find(db,'recommendation_context',owner,context_id)
        if current:
            demand(revision>=current['revision'],'STALE_RECOMMENDATION','이전 입력의 요청이에요.')
            demand(not (revision==current['revision'] and current.get('pending') and current.get('pending_expires_at',0)<=now),
                   'RECOMMENDATION_UNCERTAIN','이전 요청의 완료 여부를 확인할 수 없어요. 새 요청 버전으로 다시 시도해 주세요.')
        receipt=find(db,'recommendation_request',owner,key)
        if receipt and receipt['expires_at']>now:
            demand(receipt['digest']==digest,'IDEMPOTENCY_CONFLICT','같은 요청 키의 내용이 달라요.')
            if receipt['state']=='complete':
                snapshot=read(db,'recommendation_set',owner,receipt['set_id']);_active(db,owner,snapshot)
                return _page(snapshot,cache_hit=True)
            demand(receipt['state']!='pending','RECOMMENDATION_IN_PROGRESS','같은 추천 요청을 처리하고 있어요.')
        if current:
            demand(revision>=current['revision'],'STALE_RECOMMENDATION','이전 입력의 요청이에요.')
            if revision==current['revision']:
                demand(current['digest']==digest,'CONDITION_REVISION_CONFLICT','조건을 바꾸면 요청 버전도 변경해 주세요.')
                demand(not current.get('pending'),'RECOMMENDATION_IN_PROGRESS','같은 추천 요청을 처리하고 있어요.')
                if current.get('set_id'):
                    snapshot=read(db,'recommendation_set',owner,current['set_id'])
                    if snapshot['expires_at']>now:
                        put(db,'recommendation_request',owner,key,{'digest':digest,'state':'complete',
                            'set_id':snapshot['id'],'expires_at':snapshot['expires_at']})
                        return _page(snapshot,cache_hit=True)
        nonce=uid('generation')
        put(db,'recommendation_context',owner,context_id,{'revision':revision,'digest':digest,'pending':nonce,
                                                        'pending_expires_at':now+90,'set_id':None})
        put(db,'recommendation_request',owner,key,{'digest':digest,'state':'pending','expires_at':now+TTL_SECONDS,'nonce':nonce})
    try:
        result=(runner or execute)({k:v for k,v in payload.items() if k not in {'request_context_id','request_revision'}})
        snapshot={'id':uid('recommendation'),'context':context_id,'revision':revision,
                  'expires_at':time.time()+TTL_SECONDS,'result':result,
                  'cursors':{uid('cursor'):offset for offset in range(5,len(result['ranked_candidates']),5)}}
        response=_page(snapshot)
    except Exception as exc:
        with transaction(owner=owner) as db:
            current=read(db,'recommendation_context',owner,context_id)
            if current.get('pending')==nonce:
                current['pending']=None;put(db,'recommendation_context',owner,context_id,current)
            put(db,'recommendation_request',owner,key,{'digest':digest,'state':'failed','expires_at':now+TTL_SECONDS})
        if isinstance(exc,Failure):raise
        raise Failure(503,'RECOMMENDATION_UNAVAILABLE','추천 결과를 확인할 수 없어요. 다시 요청해 주세요.') from None
    with transaction(owner=owner) as db:
        current=read(db,'recommendation_context',owner,context_id)
        stale=current.get('pending')!=nonce or current['revision']!=revision
        if stale:
            put(db,'recommendation_request',owner,key,{'digest':digest,'state':'failed','expires_at':now+TTL_SECONDS})
        else:
            put(db,'recommendation_set',owner,snapshot['id'],snapshot)
            current.update(pending=None,set_id=snapshot['id']);put(db,'recommendation_context',owner,context_id,current)
            put(db,'recommendation_request',owner,key,{'digest':digest,'state':'complete',
                'set_id':snapshot['id'],'expires_at':snapshot['expires_at']})
    demand(not stale,'STALE_RECOMMENDATION','이전 입력의 늦은 결과를 폐기했어요.')
    return response


def page(owner,set_id,cursor):
    with transaction(False) as db:
        snapshot=read(db,'recommendation_set',owner,set_id);_active(db,owner,snapshot)
        demand(cursor in snapshot['cursors'],'INVALID_CURSOR','더 보기 요청을 확인해 주세요.',422)
        return _page(snapshot,snapshot['cursors'][cursor],cache_hit=True)


def execute(body, *, repository=None, compatibility=False):
    from agent.entrypoints import run_menu_recognition_detailed
    from agent.recognition.errors import RecognitionPermanentError
    from agent.recognition.retrieval import CatalogRepository
    from app.repositories import catalog
    repository=repository or CatalogRepository(connection_factory=catalog.read_catalog)
    try:
        return run_menu_recognition_detailed({'kind':'RECOMMEND','recommendation':body},
                                            repository=repository,compatibility=compatibility)
    except RecognitionPermanentError as exc:
        raise Failure(503,exc.code,exc.message) from None


def legacy_catalog(ingredients):
    from app.repositories import catalog
    result=execute({'confirmed_ingredients':ingredients,'selection_mode':'ALL_AVAILABLE'},compatibility=True)
    ranked=result['ranked_candidates'][:20]
    if not ranked:
        return []
    with catalog.read_catalog() as conn:
        originals=catalog._recipes_by_id(conn,[r['recipe_id'] for r in ranked])
    items=[]
    for row in ranked:
        original=originals.get(row['recipe_id'])
        if not original or original.get('version')!=row['recipe_version']:
            continue
        items.append({**original,**row,'title':row['menu_name'],
                      'used':row['matched_ingredients'],'missing':row['missing_ingredients'],
                      'match_reason':row.get('explanation') or ' · '.join(row['reasons']), 'selection':result['selection']})
    return items


def legacy_matches(ingredients):
    items=legacy_catalog(ingredients)
    return {'items':[{'recipe_id':r['recipe_id'],'label':r['menu_name'],
                      'verified':r.get('verification')=='verified',
                      'match_ratio':(r['fit_score'] or 0)/100,
                      'used':r['matched_ingredients'],'missing':r['missing_ingredients']} for r in items]}
