"""Shared renderer for the original Planning panel and Recognition flow."""
from playground.trace import dag_dot,render_trace


def render_planning_result(st,plan,events,*,key='planning'):
    payload=plan.model_dump(mode='json')
    st.subheader(f'{plan.plan_status} · {plan.data_mode}')
    st.write({'execution_ready':plan.execution_ready})
    render_trace(st,events)
    for title,name in [('원본 레시피','recipes'),('변경 재료 및 계량','ingredients'),('인분 계산 및 취향 안내','calculation_trace'),
        ('조리 준비물 및 사용 단계','required_tools'),('가전 원본·정규화 사양','appliance_specs'),('가전 요구 및 설정 결과','appliance_settings'),
        ('작업 및 손질 안내','cooking_tasks'),('병행 Stage','stages'),('검증 오류 및 제한 사유','validation_issues'),
        ('LLM 추출·추론 및 원문 근거','recipe_analysis'),('공식 URL·검색·본문 추출','evidence_events'),
        ('원문 근거 검증','evidence'),('가전 사양 보완 후보','spec_supplements'),('웹 규칙 계산 후보','web_calculation_previews'),
        ('누락 정보','missing_fields'),('API 호출 통계','api_usage')]:
        with st.expander(title,expanded=name=='validation_issues'):st.json(payload[name])
    if plan.cooking_tasks:st.graphviz_chart(dag_dot(plan.cooking_tasks))
    st.subheader('최종 JSON');st.json(payload)
    st.download_button('JSON 다운로드',plan.model_dump_json(indent=2),'cooking-plan.json','application/json',key=key+'_download')
