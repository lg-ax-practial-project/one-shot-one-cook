import json,os
from copy import deepcopy

from agent.cooking.schemas import StartInput
from agent.cooking.validator import fingerprint,CookingContractError,TEST_ENVS
from playground.cooking_adapter import CookingTestAdapter,TestClock
from playground.cooking_feedback import explain,feedback
from playground.cooking_photo import render_photo_check,render_provider_settings
from playground.step_image_view import render_step_image
from playground.prep_help_view import SOURCE_LABELS, fetch_help, render_help_item, render_task_help
from playground.video_panel import render_task_video
from playground.plan_view import task_appliance_line


def appliance_state(plan,task_id,progress):
    """G03: decided / sent (Mock) / start-needed state of the task's setting, from the Agent's own wording."""
    from agent.cooking.engine import appliance_status_text
    setting=next((s for s in plan.get('appliance_settings') or [] if task_id in (s.get('task_ids') or [])),None)
    return appliance_status_text(setting,(progress or {}).get('appliance')) if setting else None


FLOW_SOURCE='선택 사용자 조리 계획 (조리 계획 탭)'
RECOGNITION_SOURCE='메뉴 인식 탭 계획'
DEVELOPER_SOURCE='개발자 도구 계획 (개발용 · 사용자 경로 아님)'


def live_context(plan):
    """Same Cooking context the Backend builds for an Agent session (app.services.agent_cooking.context_for)."""
    from app.services.agent_cooking import context_for
    context=context_for(plan)
    # Hotfix v4 (Backend change is STEP 6): the container counts the user confirmed for in-recipe parallel steps.
    for analysis in plan['plan'].get('recipe_analysis') or []:
        confirmed=((analysis or {}).get('in_recipe_parallel') or {}).get('confirmed_capacities') or {}
        context['capacities']={**context['capacities'],**{k:v for k,v in confirmed.items() if type(v) is int and v>=0}}
    return context


def existing_plan(st):
    """REVIEW-R13 (U-01): only the plan the menu tab made for the menu selected there now. The menu tab drops it
    when the input, the selection or the conditions change, so an older or developer plan never stands in for it."""
    return st.session_state.get('recognition_plan')


def developer_plan(st):
    """Developer tools' last plan: a separate, labelled developer source, never the user path's fallback."""
    for key in ['planning_result','phase3_text_result']:
        if key in st.session_state:
            plan,trace=st.session_state[key]
            return {'contract_version':'planning-3.0','task_drafts':[],'plan':plan.model_dump(mode='json'),
                    'plan_status':plan.plan_status,'execution_trace':trace}
    return None


def render_question(st,adapter,view):
    """STT 텍스트 대신 직접 입력하는 질문. 답변은 상태를 바꾸지 않고 제안 이벤트만 보여 준다.

    손질 용어가 있는 질문만 게시된 도움말을 한 번 조회해 Agent에 넘긴다(안전·진행 명령·일반 질문은 조회 0회)."""
    from agent.cooking.dialogue import answer_question, help_lookup
    with st.container(border=True):
        st.write('음성 질문 (텍스트 입력 시험)')
        active=[r['task_id'] for r in view['current_actions']]
        target=st.selectbox('질문 대상 단계',active,key='cooking_question_task') if len(active)>1 else None
        selected_task = target if target is not None else next(iter(active), None)
        context = (adapter.state['session_id'], adapter.state['plan_version'], selected_task)
        question=st.text_input('질문',key='cooking_question_text',placeholder='예: 지금 뭐 해야 해? / 깍둑썰기가 뭐야? / 감자를 너무 크게 썰었는데 어떻게 해?')
        if st.button('질문하기',key='cooking_question_ask',disabled=not question.strip()):
            ids=help_lookup(question.strip())
            items,problem=fetch_help(ids)
            data={**adapter.case,'plan_version':adapter.state['plan_version'],'state':deepcopy(adapter.state),
                  'question':question.strip(),'task_id':target,'preparation_help':items}
            try:
                result = answer_question(data, clock=adapter.clock, allow_test_fixture=adapter.test_fixture)
            except CookingContractError as e:
                result = {'answer': e.code + ': 질문 입력을 확인해 주세요.'}
            st.session_state['cooking_question_result'] = {'context': context, 'response': result,
                'help_reads': int(bool(ids)), 'help_problem': problem}
        saved = st.session_state.get('cooking_question_result')
        if saved and saved.get('context') == context:
            result = saved['response']
            (st.error if result.get('safety') else st.info)(result['answer'])
            if result.get('help'):render_help_item(st,{**result['help'],'tips':[{'text':t} for t in result['help'].get('tips',[])]})
            if saved.get('help_problem'):st.caption(saved['help_problem'])
            if result.get('source'):st.caption('답변 출처: '+SOURCE_LABELS.get(result['source'],result['source']))
            if result.get('suggested_event'):st.caption('제안만 했습니다. 실제 반영은 아래 단계 버튼으로 직접 진행합니다: '+json.dumps(result['suggested_event'],ensure_ascii=False))
            st.caption(f"의도 {result.get('intent')} · 코드 {result.get('code')} · 외부 API {result.get('external_api_calls',0)}회 · "
                       f"도움말 DB 조회 {saved.get('help_reads',0)}회 · 상태 변경 없음")


def task_titles(case):
    from agent.planning.cards import sentence_title
    return {t['task_id']:(t.get('title') or sentence_title(t['instruction'])) for t in case['plan']['plan']['cooking_tasks']}


def unfinished_before(case,adapter,key):
    """Titles of the steps this one still waits for (its own plan dependencies that are not done)."""
    titles=task_titles(case)
    task=next((t for t in case['plan']['plan']['cooking_tasks'] if t['task_id']==key),{})
    return [titles.get(d,d) for d in task.get('depends_on') or [] if (adapter.progress(d) or {}).get('state')!='done']


def show_device_end(progress):
    """The Mock device end button: after the settings applied and until the device reports an end."""
    device=progress.get('appliance')
    return bool(device and device['approval']=='approved' and device.get('settings_status')=='applied'
                and device.get('device_status') not in {'finished','stopped'})


def summary(adapter,case):
    """User view data from the Agent state only (no time or step is computed here)."""
    view=adapter.view();state=adapter.state;titles=task_titles(case)
    return {
        'current':[{'단계':titles.get(r['task_id'],r['task_id']),'경과(초, Agent)':r['elapsed_sec'],
                    '필요한 확인':', '.join(c['check_type'] for c in r['pending_checks']) or '-'} for r in view['current_actions']],
        'next':[titles.get(r['task_id'],r['task_id']) for r in view['upcoming_steps'] if r['can_start']],
        'waiting':[{'단계':titles.get(r['task_id'],r['task_id']),'사유':explain(r.get('wait_reason') or r['blocked_by'] or 'WAITING')[0]} for r in view['upcoming_steps'] if not r['can_start']],
        'done':[titles.get(k,k) for k in view['completed_steps']],
        'approvals':len(view['pending_approvals']),'status':state['session_status'],
        'started_at':state['started_at'],'ended_at':state.get('ended_at'),'total':len(state['tasks']),
    }


def render_user_summary(st,adapter,case,origin):
    data=summary(adapter,case)
    with st.container(border=True):
        st.markdown('**지금 할 일**')
        if data['current']:
            if len(data['current'])>1:st.info(f"{len(data['current'])}개 단계를 함께 진행 중입니다.")
            st.dataframe(data['current'],hide_index=True)
        else:st.caption('진행 중인 단계 없음')
        if data['next']:st.caption('지금 시작할 수 있는 단계: '+', '.join(data['next']))
        if data['waiting']:
            reasons=sorted({str(w['사유'] or '승인·확인 대기') for w in data['waiting']})
            st.caption(f"대기 중 {len(data['waiting'])}개 단계 · 사유 {', '.join(reasons)} (단계별 내용은 아래 목록)")
        st.caption(f"완료 {len(data['done'])}/{data['total']} · 가전 승인 대기 {data['approvals']}건 · 가전 설정 전송은 Mock(실제 기기 제어 없음)")
        if data['status']=='finished':
            user=st.session_state.get('playground_user') or {}
            plan=case['plan']['plan']
            st.success('조리 완료 (테스트 결과 · 조리 이력은 DB에 저장하지 않았습니다)')
            st.write({'메뉴':[r.get('title',r.get('recipe_id')) for r in plan['recipes']],'인분':plan.get('target_servings'),
                      '완료 작업':data['done'],'사용자 가전':[a['display_name'] for a in user.get('appliances',[])] or ['없음'],
                      '시작(Agent 상태)':data['started_at'],'종료(Agent 상태)':data['ended_at']})


def render_cooking(st):
    st.subheader('Cooking P0 · 버튼 이벤트 진행')
    st.caption('개발용 상태 Adapter입니다. Agent 변경안을 로컬 시험 상태에만 반영하며 Backend 운영 세션과 연결하지 않습니다.')
    if st.session_state.get('cooking_error'):st.error(st.session_state['cooking_error'])
    source=st.selectbox('Cooking 입력',[FLOW_SOURCE,RECOGNITION_SOURCE,DEVELOPER_SOURCE,'TEST_FIXTURE 계획'],key='cooking_source')
    allowed=os.getenv('APP_ENV','local') in TEST_ENVS
    scenario=st.selectbox('테스트 시나리오',[f'F{i}' for i in range(1,9)],key='cooking_scenario') if source=='TEST_FIXTURE 계획' else None
    if source==FLOW_SOURCE:plan=(st.session_state.get('flow_plan') or {}).get('output')
    elif source==RECOGNITION_SOURCE:plan=existing_plan(st)
    elif source==DEVELOPER_SOURCE:
        st.warning('개발자 도구에서 마지막으로 만든 계획입니다. 메뉴 인식 탭의 현재 선택과 관계없는 개발용 입력입니다.')
        plan=developer_plan(st)
    else:plan=None
    token=fingerprint([source,scenario,plan['plan'] if plan else None])
    if st.session_state.get('cooking_input_token')!=token:
        for key in ['cooking_case','cooking_adapter','cooking_response','cooking_saved_snapshot','cooking_question_result']:
            st.session_state.pop(key,None)
        st.session_state['cooking_input_token']=token
    if source=='TEST_FIXTURE 계획':
        st.warning('TEST_FIXTURE · 합성 소프트웨어 시험 계획이며 실제 조리법·가전 검증 결과가 아닙니다.')
        if st.button('테스트 계획 생성 (실제 Planning)',key='cooking_build_test',disabled=not allowed):
            from agent.tests.fixtures.ready_plans.factory import build_test_case
            st.session_state['cooking_case']=build_test_case(scenario)
            for key in ['cooking_adapter','cooking_response','cooking_saved_snapshot','cooking_question_result']:st.session_state.pop(key,None)
    elif plan:
        # Backend context (capacities from the plan) so the engine sees what an app session would see.
        st.session_state['cooking_case']={'session_id':'playground-local-session','plan_id':'playground-local-planning',
            'plan_version':0,'plan':plan,'context':live_context(plan)}
    elif source==RECOGNITION_SOURCE:
        st.info('메뉴 인식 탭에서 지금 선택한 메뉴의 조리 계획을 먼저 만드세요. 메뉴나 조건을 바꾸면 이전 계획은 쓰지 않습니다.')
    else:
        st.info('조리 계획 탭 또는 메뉴 인식 탭에서 계획을 먼저 만드세요. LIMITED/BLOCKED 계획은 시작할 수 없습니다.')
    case=st.session_state.get('cooking_case')
    if case is None:return
    status=case['plan']['plan_status'];origin=case['context']['data_origin']
    if origin=='TEST_FIXTURE' and allowed:
        st.checkbox('Mock 영상 매핑 UI 시험 (실제 분석 아님)',key='cooking_mock_video')
    st.write({'계획 상태':status,'data_origin':origin,'메뉴':[r.get('title',r.get('recipe_id')) for r in case['plan']['plan']['recipes']]})
    with st.expander('이어받은 실제 Planning 계획'):st.json(case['plan'])
    if status!='READY':
        # Existing Planning results are only displayed here; an explicit fixture choice is an error.
        (st.error if source=='TEST_FIXTURE 계획' else st.warning)('PLAN_NOT_READY: '+status+' 계획은 조리를 시작할 수 없습니다.')
    adapter=st.session_state.get('cooking_adapter')
    if st.button('조리 시작',key='cooking_session_start',disabled=status!='READY' or not allowed or bool(adapter and adapter.state)):
        try:
            adapter=CookingTestAdapter(case,clock=TestClock() if origin=='TEST_FIXTURE' else None)
            response=adapter.start();st.session_state['cooking_adapter']=adapter;st.session_state['cooking_response']=response
        except Exception as e:
            st.error(getattr(e,'code','COOKING_START_FAILED')+': 서버 계약·계획·검수 정책을 확인해 주세요.')
    adapter=st.session_state.get('cooking_adapter')
    def action(kind,key=None,*,trusted=False,**payload):
        st.session_state.pop('cooking_error',None);st.session_state.pop('cooking_feedback',None)
        try:
            response=adapter.send(kind,key,trusted=trusted,**payload)
            adapter.dispatch_mock_outbox()
            st.session_state['cooking_response']=response
            st.session_state['cooking_feedback']=feedback(response,key)
        except Exception as e:
            code=getattr(e,'code','COOKING_EVENT_FAILED')
            st.session_state['cooking_error']=code+': 이벤트 입력과 최신 상태를 확인해 주세요.'
            st.session_state['cooking_feedback']=feedback(None,key,error=code)
    def show_feedback(key):
        # Shown next to the step whose button was pressed, so a refused click never looks like no reaction.
        note=st.session_state.get('cooking_feedback')
        if note and note['task_id']==key:(st.error if note['level']=='error' else st.info)(note['text'])
    if adapter and adapter.state:
        state=adapter.state
        render_user_summary(st,adapter,case,origin)
        st.subheader('현재 조리 상태: '+state['session_status'])
        st.write({'plan_version':state['plan_version'],'data_origin':state['data_origin'],'Agent 실행 횟수':adapter.invocations})
        view=adapter.view()
        render_question(st,adapter,view)
        st.subheader('실제 진행 중인 전체 작업')
        if not view['current_actions']:st.info('진행 중인 작업 없음')
        for row in view['current_actions']:
            key=row['task_id'];progress=adapter.progress(key)
            with st.container(border=True):
                st.write(key+' · '+row['instruction'])
                render_step_image(st,case['plan']['plan'],key)
                render_task_help(st,case['plan']['plan'],key,row['instruction'])
                line=task_appliance_line(case['plan']['plan'],key,row['instruction'])
                if line:st.caption('가전 · '+line)
                status=appliance_state(case['plan']['plan'],key,progress)
                if status:st.caption('가전 상태 · '+status)
                st.write({'task_revision':row['task_revision'],'경과 초':row['elapsed_sec'],'유형':row['task_type']})
                show_feedback(key)
                if row.get('manual_guidance'):st.info('수동 조리: '+row['manual_guidance'])
                if row.get('awaiting_manual_start'):
                    st.info('기기를 직접 시작한 뒤 확인하세요. 설정 승인만으로 가열 시간이 시작되지 않습니다.')
                    if st.button('기기 실제 시작 확인',key='cooking_device_start_'+key):action('appliance_started',key,user_confirmed=True);st.rerun()
                for check in row['pending_checks']:
                    if check['check_type']=='OPTIONAL_VISION':continue  # Photo answers are rendered below.
                    st.warning(check['check_type']+': '+check['instruction'])
                    measured={}
                    if check['code']=='CORE_MEASUREMENT_REQUIRED':
                        # A thermometer reading is required; the rule compares it to the fixed minimum.
                        left,right=st.columns(2)
                        measured={'measurement':{'temperature_c':left.number_input('중심온도(℃)',0.0,300.0,0.0,0.5,key='cooking_temp_'+check['check_id']),
                            'held_sec':int(right.number_input('유지 시간(초)',0,7200,0,5,key='cooking_hold_'+check['check_id'])),'method':'FOOD_THERMOMETER'}}
                    if st.button('필수 확인 완료',key='cooking_confirm_'+check['check_id']):action('check_confirmed',key,check_id=check['check_id'],user_confirmed=True,**measured);st.rerun()
                if st.button('단계 완료',key='cooking_complete_'+key):action('task_completed',key,user_confirmed=True);st.rerun()
                if st.button('타이머 종료 시뮬레이션',key='cooking_timer_'+key):action('timer_elapsed',key);st.rerun()
                # Every settings command here goes to the Mock transport (no real device), so the Mock device's status
                # is simulated for LIVE plans too; without it an approved appliance task could never finish (STEP 5-C PC).
                # Hotfix v4: only until the Mock device reports an end; afterwards the button repeated an accepted event.
                if show_device_end(progress):
                    if st.button('Mock 가전 종료 상태 보내기',key='cooking_device_end_'+key):
                        action('appliance_status',key,trusted=True,command_id=progress['appliance']['command_id'],appliance_status='finished');st.rerun()
                render_photo_check(st,adapter,row,action)
                render_task_video(st,adapter,row)
        st.subheader('실행 가능한 다음 작업과 가전 승인')
        for row in view['upcoming_steps']:
            key=row['task_id'];progress=adapter.progress(key)
            with st.container(border=True):
                st.write(key+' · '+row['instruction'])
                show_feedback(key)
                if row.get('wait_reason') or row['blocked_by']:
                    problem,todo=explain(row.get('wait_reason') or row['blocked_by'])
                    unfinished=unfinished_before(case,adapter,key) if (row.get('wait_reason') or row['blocked_by'])=='DEPENDENCY_UNMET' else []
                    if unfinished:todo='먼저 끝낼 단계: '+', '.join(unfinished)+'.'
                    st.caption('지금 시작할 수 없는 이유: '+problem+' '+todo)
                if row.get('manual_guidance'):st.info('수동 조리: '+row['manual_guidance'])
                line=task_appliance_line(case['plan']['plan'],key,row['instruction'])
                if line:st.caption('가전 · '+line)
                status=appliance_state(case['plan']['plan'],key,progress)
                if status:st.caption('가전 상태 · '+status)
                pending=next((p for p in view['pending_approvals'] if p['task_id']==key),None)
                if pending:
                    st.info('승인하면 위 설정값을 Mock으로만 전달합니다. 실제 가전은 작동하지 않으며 가열은 직접 시작합니다. 거절하면 수동 안내로 진행합니다.')
                    with st.expander('승인 요청 원본 (개발자)'):st.json(pending)
                    if st.button('가전 설정 승인 (Mock 요청)',key='cooking_approve_'+key):action('appliance_approved',key);st.rerun()
                    if st.button('가전 설정 거절',key='cooking_reject_'+key):action('appliance_rejected',key);st.rerun()
                if progress['appliance'] and progress['appliance']['settings_status']=='requested':
                    st.caption('Mock 전송만 기록됐습니다. 실제 가전은 작동하지 않습니다.')
                    if st.button('Mock 설정 전송 성공 확인',key='cooking_settings_ack_'+key):
                        action('appliance_status',key,trusted=True,command_id=progress['appliance']['command_id'],appliance_status='settings_applied');st.rerun()
                if st.button('단계 시작',key='cooking_task_start_'+key,disabled=not row['can_start']):action('task_started',key);st.rerun()
        st.subheader('완료 작업')
        for key in view['completed_steps']:
            st.write(key)
            if state['session_status']=='cooking' and st.button('이전 안내 보기',key='cooking_back_'+key):action('view_previous',key);st.rerun()
        if state.get('display_task_id'):
            definition=next(t for t in case['plan']['plan']['cooking_tasks'] if t['task_id']==state['display_task_id'])
            st.info('다시 보는 안내: '+definition['instruction'])
            render_step_image(st,case['plan']['plan'],state['display_task_id'])
        if state['session_status']=='finished':st.success('모든 필수 작업을 완료했습니다. TEST_FIXTURE의 소프트웨어 진행 검증이며 실조리 안전 검증은 아닙니다.' if origin=='TEST_FIXTURE' else '완료 변경안을 개발 상태에 반영했습니다.')
        if state['session_status']=='cancelled':st.warning('중단됨 · 실제 기기는 직접 확인하고 꺼 주세요.')
        if st.button('조리 중단',key='cooking_abort',disabled=state['session_status']!='cooking'):action('abort');st.rerun()
        render_provider_settings(st)
        if origin=='TEST_FIXTURE':
            with st.expander('테스트 전용 시간·멱등성·상태 복원'):
                seconds=st.number_input('가상 서버 시각 진행 초',min_value=0,max_value=3600,value=30,key='cooking_clock_seconds')
                if st.button('테스트 서버 시각 진행',key='cooking_clock_advance'):adapter.clock.advance(int(seconds));st.rerun()
                if st.button('동일 이벤트 재전송',key='cooking_replay',disabled=adapter.last_event is None):
                    st.session_state['cooking_response']=adapter.send_event(deepcopy(adapter.last_event));st.rerun()
                targets=[t['task_id'] for t in state['tasks']]
                target=st.selectbox('오류 시험 대상 작업',targets,key='cooking_error_target')
                if st.button('이전 task_revision 전송',key='cooking_stale',disabled=adapter.progress(target)['task_revision']==0):
                    event=adapter.make_event('task_completed',target,user_confirmed=True);event['task_revision']-=1
                    st.session_state['cooking_response']=adapter.send_event(event);st.rerun()
                if st.button('잘못된 순서 시작 요청',key='cooking_wrong_order'):
                    blocked=next((r for r in view['upcoming_steps'] if r['blocked_by']=='DEPENDENCY_UNMET'),None)
                    if blocked:action('task_started',blocked['task_id']);st.rerun()
                    else:st.info('현재 선행 조건이 막힌 작업이 없습니다.')
                if st.button('상태 직렬화 저장 (로컬 시험)',key='cooking_save_snapshot'):st.session_state['cooking_saved_snapshot']=adapter.serialize()
                if st.button('저장 상태 복원 (로컬 시험)',key='cooking_restore_snapshot',disabled='cooking_saved_snapshot' not in st.session_state):
                    st.session_state['cooking_adapter']=CookingTestAdapter.restore(st.session_state['cooking_saved_snapshot']);st.rerun()
        with st.expander('확정된 로컬 시험 상태·이력 / Mock outbox'):
            st.json({'state':adapter.state,'receipts':adapter.receipts,'outbox':adapter.outbox})
    response=st.session_state.get('cooking_response')
    if response:
        result=response['event_result']
        if result['status']=='REJECTED':st.error(result['code']+': '+result['message']+(' (일시 오류 · 잠시 후 다시 시도)' if result.get('retryable') else ''))
        else:st.info(result['status']+' · '+result['code'])
        for notice in response['notices']:st.warning(notice)
        with st.expander('Cooking 노드·이벤트 변경안 결과',expanded=result['status']=='REJECTED'):st.json(response)
