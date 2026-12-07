import json
import os
from pathlib import Path
from uuid import uuid4
from hashlib import sha256

from agent.entrypoints import run_ingredient_recognition,run_menu_recognition_detailed,run_selected_menu_planning
from agent.recognition.errors import RecognitionPermanentError
from agent.reference_video.search import VideoError
from agent.recognition.images import DevelopmentImageStore
from agent.recognition.vision import MockVisionProvider,GeminiVisionProvider
from agent.planning.appliances import CatalogSelectionProvider
from agent.planning.enrichment import live_runtime
from agent.planning.runtime import RequestRuntime
from agent.planning.schemas import CookingPlan
from playground.planning_result import render_planning_result
from playground.recognition_state import new_input,invalidate,signature,add_usage

BACKEND=Path(__file__).resolve().parents[1]
SAMPLES=BACKEND/'playground/samples/recognition'


def render_recognition(st):
    st.subheader('STEP 1. 최초 입력')
    provider_name=st.selectbox('사진 분석 Provider',['gemini','mock'],key='recognition_provider')
    model=st.text_input('Vision 모델 ID',value=os.getenv('RECOGNITION_VISION_MODEL',''),key='recognition_model')
    if provider_name=='gemini' and not model.strip():
        st.info('사진 분석 전에 Vision 모델 ID를 지정하세요. RECOGNITION_VISION_MODEL 또는 실행기의 --vision-model로 기본 입력값을 설정할 수 있습니다. 모델은 자동 선택하지 않습니다.')
    if provider_name=='mock':st.warning('Mock: 실제 사진 인식 결과가 아닌 계약 시험입니다.')
    kind=st.selectbox('최초 입력 유형',['재료 사진','로컬 샘플','재료 텍스트','메뉴명','메뉴 ID','공유 YouTube URL'],key='recognition_kind')
    raw=None;text='';source=''
    if kind=='재료 사진':
        upload=st.file_uploader('재료 사진 업로드',type=['jpg','jpeg','png','webp','heic'],key='recognition_upload')
        if upload is not None:raw=upload.getvalue()
    elif kind=='로컬 샘플':
        samples=sorted(p.name for p in SAMPLES.glob('*') if p.is_file() and p.suffix.lower() in {'.jpg','.jpeg','.png','.webp'})
        source=st.selectbox('로컬 샘플 이미지',['선택 안 함']+samples,key='recognition_sample')
        if source!='선택 안 함':
            path=(SAMPLES/source).resolve()
            if path.is_relative_to(SAMPLES.resolve()):
                try:
                    with path.open('rb') as f:raw=f.read(10*1024*1024+1)
                except OSError:st.error('샘플을 읽을 수 없습니다.')
        if not samples:st.info('로컬 사진 샘플이 없습니다. 실제 사진/expected.json은 Git에 포함하지 않습니다.')
    else:
        text=st.text_input('재료·메뉴 입력',key='recognition_text')
    token=signature(kind,sha256(raw).hexdigest() if raw else '',text,provider_name,model)
    if new_input(st.session_state,token):
        # Widget keys are distinct from immutable Vision output.
        st.session_state.pop('recognition_edit',None)
        st.session_state.pop('recognition_uncertain_choices',None)
        st.session_state.pop('recognition_selected_ids',None)
    if st.button('입력 분석',type='primary',key='recognition_submit'):
        invalidate(st.session_state,'input')
        try:
            if kind in {'재료 사진','로컬 샘플'}:
                if raw is None:raise RecognitionPermanentError('INVALID_INPUT')
                session=st.session_state.setdefault('recognition_session',uuid4().hex)
                store=DevelopmentImageStore(BACKEND/'.local/recognition-images'/('session_'+session));store.cleanup()
                ref=store.save(raw)
                provider=MockVisionProvider() if provider_name=='mock' else GeminiVisionProvider()
                if provider_name=='gemini':provider.model=model.strip()
                detail=run_ingredient_recognition({'image_ref':ref},resolver=store,provider=provider,detailed=True)
                st.session_state['recognition_vision']=detail
                st.session_state['recognition_edit']=', '.join(x['name'] for x in detail['result']['ingredients'])
                add_usage(st.session_state,detail['analysis']['statistics'])
            elif kind=='공유 YouTube URL':
                from playground.video_panel import submit_shared_video
                submit_shared_video(text,token)
            else:
                request={'kind':'MENU_ID','menu_id':text} if kind=='메뉴 ID' else {'kind':'TEXT','text':text}
                if kind=='재료 텍스트':
                    request={'kind':'INGREDIENTS','ingredients':[{'name':x.strip()} for x in text.split(',') if x.strip()]}
                result=run_menu_recognition_detailed(request)
                st.session_state['recognition_result']=result
                st.session_state['recognition_candidates']=result['candidates']
                add_usage(st.session_state,result['statistics'])
        except RecognitionPermanentError as e:st.error(f'{e.code}: {e.message}')
        except VideoError as e:st.error(e.code)
        except Exception:st.error('실행 설정과 저장소를 확인해 주세요.')
    if 'recognition_vision' in st.session_state:
        detail=st.session_state['recognition_vision'];result=detail['result']
        st.subheader('STEP 2. 사진 분석 결과')
        st.write(result['status']);st.json(result)
        with st.expander('사진 관찰·호출·시간'):st.json(detail['analysis'])
        if result['retake']:st.info(result['retake']['guidance'])
        st.subheader('STEP 3. 재료 확인 및 메뉴 추천')
        edited=st.text_input('확정 재료 수정 (추가·제거, 쉼표 구분)',key='recognition_edit')
        uncertain=[x['name'] for x in result['uncertain_ingredients']]
        accepted=st.multiselect('불확실 재료 중 직접 확인한 항목',uncertain,key='recognition_uncertain_choices')
        confirmed=list(dict.fromkeys([x.strip() for x in edited.split(',') if x.strip()]+accepted))
        ingredient_token=signature(confirmed)
        if st.session_state.get('recognition_ingredient_token')!=ingredient_token:
            invalidate(st.session_state,'ingredients');st.session_state['recognition_ingredient_token']=ingredient_token
        if st.button('확정 재료로 메뉴 추천',key='recognition_recommend',disabled=not confirmed):
            try:
                result=run_menu_recognition_detailed({'kind':'INGREDIENTS','ingredients':[{'name':x} for x in confirmed]})
                st.session_state['recognition_confirmed']=confirmed
                st.session_state['recognition_result']=result
                st.session_state['recognition_candidates']=result['candidates']
                add_usage(st.session_state,result['statistics'])
            except RecognitionPermanentError as e:st.error(f'{e.code}: {e.message}')
            except Exception:st.error('추천 저장소 연결 설정을 확인해 주세요.')
    if 'recognition_result' in st.session_state:
        result=st.session_state['recognition_result']
        st.write('메뉴 검색 상태: '+result['status'])
        if result['issues']:st.warning(', '.join(result['issues']))
        with st.expander('Recognition 노드·구조화·호출 결과'):st.json(result)
    from playground.video_panel import render_shared_video,render_selected_videos
    if kind=='공유 YouTube URL':render_shared_video()
    selected=[];by_id={};condition_token=token
    candidates=st.session_state.get('recognition_candidates',[])
    if candidates:
        st.subheader('STEP 4. 메뉴 및 조리 조건')
        st.json(candidates)
        details=st.session_state.get('recognition_result',{}).get('statistics',{}).get('recommendation_details',{})
        for candidate in candidates:
            detail=details.get(candidate['recipe_id'])
            if detail:
                st.caption(candidate['menu_name']+' · '+detail['reason'])
                if detail['missing_basic_seasonings']:
                    st.caption('보유 미확인 기본 조미료: '+', '.join(detail['missing_basic_seasonings']))
                st.caption('추가 재료와 조리 조건을 확인하세요. 바로 조리 가능하다는 판정은 아닙니다.')
        by_id={x['recipe_id']:x for x in candidates}
        selected=st.multiselect('선택할 메뉴 (최대 2개)',list(by_id),max_selections=2,key='recognition_selected_ids',
            format_func=lambda x:by_id[x]['menu_name']+' · '+by_id[x]['review_status'])
        servings=st.number_input('선택 메뉴 목표 인분',min_value=1,max_value=4,value=2,key='recognition_servings')
        spicy=st.selectbox('매운맛',['normal','low','high'],key='recognition_spicy')
        salt=st.selectbox('짠맛',['normal','low','high'],key='recognition_salt')
        appliance_ids=st.text_input('개발용 catalog:모델 또는 등록 가전 ID (쉼표)',key='recognition_appliances')
        capacities=st.text_area('선택 메뉴 도구 수량 JSON','{}',key='recognition_capacities')
        external=st.checkbox('선택 메뉴 Planning 외부 분석 사용',value=False,key='recognition_planning_external')
        condition_token=signature(selected,servings,spicy,salt,appliance_ids,capacities,external)
        if st.session_state.get('recognition_conditions')!=condition_token:
            invalidate(st.session_state,'selection');st.session_state['recognition_conditions']=condition_token
        if st.button('선택 메뉴 Planning 실행',disabled=not selected,key='recognition_plan_submit'):
            st.session_state.pop('recognition_plan',None)
            try:
                payload={'recipe_ids':selected,'selected_recipes':[{'recipe_id':rid,'recipe_version':by_id[rid]['recipe_version']} for rid in selected],
                    'servings':int(servings),'preferences':{rid:{'spicy':spicy,'salt':salt} for rid in selected},
                    'appliance_ids':[x.strip() for x in appliance_ids.split(',') if x.strip()]}
                # This developer UI has no authenticated owner context. Catalog
                # provider cannot resolve arbitrary registered device IDs.
                output=run_selected_menu_planning(payload,capacities=json.loads(capacities),
                    appliance_provider=CatalogSelectionProvider(),runtime=live_runtime() if external else RequestRuntime())
                st.session_state['recognition_plan']=output
                add_usage(st.session_state,output['plan']['api_usage'])
            except RecognitionPermanentError as e:st.error(f'{e.code}: {e.message}')
            except (ValueError,TypeError):st.error('인분·취향·도구 수량과 선택 메뉴를 확인해 주세요.')
            except Exception:st.error('Planning 실행 설정과 저장소를 확인해 주세요.')
    if 'recognition_plan' in st.session_state:
        output=st.session_state['recognition_plan'];plan=CookingPlan.model_validate(output['plan'])
        st.subheader('STEP 5. Planning 결과')
        render_planning_result(st,plan,output['execution_trace'],key='recognition_plan')
        st.info('Cooking 탭에서 계획을 이어받습니다. LIMITED/BLOCKED 계획은 조리를 시작할 수 없습니다.')
    render_selected_videos(st,[{'recipe_id':rid,'recipe_version':by_id[rid]['recipe_version']} for rid in selected],scope='recognition',selection_token=condition_token)
    if st.session_state.get('recognition_totals'):
        st.caption('이 Streamlit 세션의 Recognition·Planning 누적 호출량 (별도 요청 예산)')
        st.json(st.session_state['recognition_totals'])
