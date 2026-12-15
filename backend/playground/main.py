"""Run with backend/.venv Python: python playground/launch.py (see playground/README.md)."""
import json
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from playground.bootstrap import prepare_playground
STARTUP = prepare_playground(BACKEND)
import streamlit as st

if STARTUP['restart_required']:
    st.error('이 실행에는 임시 planning-deps DB 드라이버가 이미 로딩되어 있습니다. 서버를 종료한 뒤 .venv Python으로 playground/launch.py를 실행하세요.')
    st.stop()

from agent.planning import run_planning
from agent.planning.repository import FixtureRecipeRepository
from playground.trace import dag_dot, render_trace
from playground.appliance_panel import render_appliance_panel
from agent.planning.appliances import CatalogSelectionProvider, FixtureApplianceProvider
from agent.planning.enrichment import live_runtime
from playground.phase3_panel import render_phase3_panel
from playground.recognition_panel import render_recognition
from playground.planning_result import render_planning_result
from playground.cooking_panel import render_cooking
from playground.user_flow_panel import render_plan_tab, render_sidebar

st.set_page_config(page_title="Agent Playground", layout="wide")
st.title("원샷원쿡 Agent 테스트")
# The sidebar runs first: a user switch must clear user-scoped state before any widget of the tabs is created.
user = render_sidebar(st)
menu, flow_plan, planning, cooking = st.tabs(["메뉴 인식 → 추천 → 계획 (실제 호출)", "조리 계획 (사용자 모드 · 재생)",
                                               "개발자 도구 (Fixture·가전·직접 Planning)", "Cooking"])
with menu:
    render_recognition(st)
with flow_plan:
    render_plan_tab(st, user)
with planning:
    st.caption("개발자용 직접 Planning·가전 계산 도구입니다. 일반 테스트는 첫 번째 탭을 사용하세요. Backend C0 실행 계약과 미연결")
    mode = st.radio("데이터 모드", ["fixture", "live"], horizontal=True)
    if mode == "fixture":
        st.warning("합성 Fixture: 알고리즘 검증용이며 실제 조리법 또는 운영 실행 검증이 아닙니다.")
        ids = st.multiselect("레시피", list(FixtureRecipeRepository().curated), default=["fixture-prep-a", "fixture-prep-b"])
    else:
        ids = [v.strip() for v in st.text_input("실제 레시피 ID (쉼표로 구분)").split(",") if v.strip()]
    servings = st.number_input("목표 인분", min_value=1, max_value=4, value=2)
    automatic = st.checkbox('원본 자동 계획 생성 (신규)', value=False, disabled=mode=='fixture', key='planning_automatic')
    bases = st.text_area('확인한 기준 인분 JSON (recipe_id → 인분, 원문 미기재 시)', '{}', key='planning_base_servings') if automatic else '{}'
    preferences = st.text_area("사용자 취향 JSON (recipe_id → spicy/salt)", "{}")
    appliances = st.text_input("보유 가전 ID (쉼표로 구분)")
    capacities = st.text_area("확인된 자원 수량 JSON (예: tool:board)", "{}")
    operational = st.text_area("운영 AgentPlanInput JSON (비어 있으면 위 입력 사용)", "")
    external = st.checkbox("LLM·공식 근거 수집 사용 (실제 API)", value=False, disabled=mode == "fixture", key="planning_external")
    if st.button("Planning 실행", type="primary"):
        st.session_state.pop("planning_result", None)
        try:
            request = json.loads(operational) if operational.strip() else {
                "recipe_ids": ids, "servings": int(servings), "preferences": json.loads(preferences),
                "appliance_ids": [v.strip() for v in appliances.split(",") if v.strip()]}
            inventory = json.loads(capacities)
            if automatic:
                request['auto_generate']=True
                request['base_servings']=json.loads(bases)
            if not isinstance(request, dict) or not isinstance(inventory, dict):
                raise ValueError("expected object")
            chosen = st.session_state.get("planning_fixture_devices" if mode == "fixture" else "planning_catalog_choices", [])
            if mode == "live" and not operational.strip():
                request["recipe_ids"] = list(dict.fromkeys(request["recipe_ids"] + list(st.session_state.get("planning_recipe_choices", []))))
            request["appliance_ids"] = list(dict.fromkeys(request.get("appliance_ids", []) + list(chosen)))
            provider = FixtureApplianceProvider() if mode == "fixture" else CatalogSelectionProvider()
            if automatic:
                from agent.planning.autogen import automatic_runtime
                runtime=automatic_runtime()
            else:
                runtime=live_runtime() if external and mode=='live' else None
            plan, events = run_planning(request, data_mode=mode, capacities=inventory, appliance_provider=provider,runtime=runtime)
            st.session_state["planning_result"] = (plan, events)
        except (ValueError, TypeError):
            st.error("입력 JSON 형식과 데이터 모드를 확인하세요.")
        except Exception:
            # Raw exceptions may contain a DSN or environment values.
            st.error("시스템 오류로 실행하지 못했습니다. 로컬 설정 및 검수 파일을 확인하세요.")
    if "planning_result" in st.session_state:
        plan, events = st.session_state["planning_result"]
        render_planning_result(st, plan, events)
        from playground.video_panel import render_selected_videos
        from playground.video_adapter import job_key
        selected = [{"recipe_id": r["recipe_id"], "recipe_version": r.get("version", r.get("recipe_version", 1))} for r in plan.recipes] if mode == "live" else []
        render_selected_videos(st, selected, scope="planning", selection_token=job_key(selected, plan.target_servings))
    render_appliance_panel(st, mode)
    render_phase3_panel(st, mode)
with cooking:
    render_cooking(st)
