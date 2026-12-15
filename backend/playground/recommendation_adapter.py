"""Development session adapter: Recognition execution and Backend page contract."""
import os
import time
from uuid import uuid4

from app.services.recommendations import TTL_SECONDS, _page
from agent.recognition.errors import RecognitionPermanentError
from playground.recognition_state import invalidate, signature, add_usage


def start(state,result,token,*,clock=time.time):
    ranked=result['ranked_candidates']
    snapshot={'id':'dev_'+uuid4().hex,'token':token,'expires_at':clock()+TTL_SECONDS,
              'result':result,'offset':0,'cursors':{uuid4().hex:n for n in range(5,len(ranked),5)}}
    state['recognition_recommendation_set']=snapshot
    return _page(snapshot)


def more(state,token,*,clock=time.time):
    snapshot=state['recognition_recommendation_set']
    if snapshot['token']!=token or snapshot['expires_at']<=clock():
        invalidate(state,'ingredients')
        raise ValueError('RECOMMENDATION_EXPIRED_OR_CHANGED')
    offset=snapshot['offset']+5
    if offset>=len(snapshot['result']['ranked_candidates']):
        raise ValueError('NO_MORE_CANDIDATES')
    snapshot['offset']=offset
    return _page(snapshot,offset,cache_hit=True)


def planning_candidates(items):
    return [{**row,'review_status':row.get('review_status','UNREVIEWED'),
             'additional_ingredients':row['missing_ingredients']} for row in items]


def controls(st,confirmed,*,runner,conditions=None,on_result=None):
    names=list(dict.fromkeys(confirmed))
    ingredient_token=signature(names)
    if st.session_state.get('recognition_ingredient_token')!=ingredient_token:
        invalidate(st.session_state,'ingredients')
        for key in ['recognition_selection_mode','recognition_main_ingredients','recognition_selected_ids']:
            st.session_state.pop(key,None)
        st.session_state['recognition_ingredient_token']=ingredient_token
    mode='MAIN_SELECTED' if len(names)==1 else None
    mains=names[:1] if len(names)==1 else []
    if len(names)>=2:
        mode=st.selectbox('재료 활용 방식',[None,'MAIN_SELECTED','ALL_AVAILABLE'],
            format_func=lambda x:{None:'활용 방식을 선택하세요','MAIN_SELECTED':'꼭 사용하고 싶은 재료 선택','ALL_AVAILABLE':'전체 보유 재료 활용'}[x],
            key='recognition_selection_mode')
        if mode=='MAIN_SELECTED':
            mains=st.multiselect('꼭 사용하고 싶은 재료 (제안은 수정 가능)',names,default=names[:1],key='recognition_main_ingredients')
            st.caption('고른 재료는 모두 레시피에 들어가고, 그중 하나 이상은 요리의 주재료여야 합니다. 제안은 선택 편의용입니다.')
    body={'confirmed_ingredients':names,'selection_mode':mode,'main_ingredients':mains,**(conditions or {})}
    token=signature(body,os.getenv('RECOMMEND_ROLE_MODE','HEURISTIC'),os.getenv('RECOGNITION_LLM_REVIEW_MODE','OFF'))
    rerun=False
    if st.session_state.get('recognition_recommendation_token')!=token:
        # STEP 5-C TASK 3: changing "꼭 사용하고 싶은 재료" or the mode after a recommendation searches again at once,
        # but only when the run makes no model call (LLM review off); otherwise the button stays the only trigger.
        rerun=(st.session_state.get('recognition_recommendation_page') is not None
               and os.getenv('RECOGNITION_LLM_REVIEW_MODE','OFF')=='OFF')
        invalidate(st.session_state,'ingredients')
        st.session_state['recognition_recommendation_token']=token
        st.session_state.pop('recognition_selected_ids',None)
    snapshot=st.session_state.get('recognition_recommendation_set')
    if snapshot and snapshot['expires_at']<=time.time():
        invalidate(st.session_state,'ingredients')
        st.info('추천이 만료됐습니다. 다시 추천해 주세요.')
    ready=bool(names and mode and (mode!='MAIN_SELECTED' or mains))
    if rerun and ready:
        st.caption('재료 조건이 바뀌어 다시 추천했어요.')
    if st.button('확정 재료로 메뉴 추천',key='recognition_recommend',disabled=not ready) or (rerun and ready):
        request={'kind':'RECOMMEND','recommendation':body}
        started=time.perf_counter()
        try:
            result=runner(request)
            if on_result:on_result(request,result,round(time.perf_counter()-started,3),None)
            page=start(st.session_state,result,token)
            st.session_state['recognition_confirmed']=names
            st.session_state['recognition_result']=result
            st.session_state['recognition_recommendation_page']=page
            st.session_state['recognition_candidates']=planning_candidates(page['items'])
            add_usage(st.session_state,result['statistics'])
        except Exception as exc:
            if on_result:on_result(request,None,round(time.perf_counter()-started,3),exc)
            if isinstance(exc,RecognitionPermanentError):st.error(f'{exc.code}: {exc.message}')
            elif isinstance(exc,ValueError):st.error('추천 조건 형식을 확인해 주세요. ('+type(exc).__name__+')')
            else:st.error('추천 실행 실패: '+str(getattr(exc,'code',type(exc).__name__))+' · 저장소 연결과 실행 설정을 확인해 주세요.')
    page=st.session_state.get('recognition_recommendation_page')
    if page and page['has_more'] and st.button('다음 5개 더 보기',key='recognition_more'):
        try:
            page=more(st.session_state,token)
            st.session_state['recognition_recommendation_page']=page
            st.session_state['recognition_candidates']+=planning_candidates(page['items'])
        except ValueError:st.warning('추천 조건이 변경되었거나 만료됐습니다. 다시 추천해 주세요.')
    if page and page['status']=='REVIEW_REQUIRED':
        st.info('선택한 재료·필수 조건을 확인할 수 없어 보류했습니다. 조건을 확인해 주세요.')
    result=st.session_state.get('recognition_result') or {}
    if page and result.get('safety_notice'):
        st.warning(result['safety_notice']+' 확인 필요 메뉴: '+', '.join(r['menu_name'] for r in result.get('allergy_check_candidates',[])))
