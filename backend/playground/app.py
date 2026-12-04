"""Run: python -m streamlit run playground/app.py --server.address 127.0.0.1"""
import json
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv
import streamlit as st

from agent.planning import run_planning
from agent.planning.repository import FixtureRecipeRepository
from playground.trace import dag_dot, render_trace
from playground.appliance_panel import render_appliance_panel
from agent.planning.appliances import CatalogSelectionProvider, FixtureApplianceProvider
from agent.planning.enrichment import live_runtime
from playground.phase3_panel import render_phase3_panel

load_dotenv(BACKEND / ".env", override=False)
st.set_page_config(page_title="Agent Playground", layout="wide")
st.title("원샷원쿡 Agent Playground")
menu, planning, cooking = st.tabs(["Menu Recognition", "Planning", "Cooking"])
with menu:
    st.info("신규 알고리즘 미연결. Backend의 기존 Fixture 진입점을 유지합니다.")
with cooking:
    st.info("Cooking P0 구현 없음. 기존 Fixture 진입점을 유지합니다.")
with planning:
    st.caption("내부 CookingPlan 테스트 · Backend C0 실행 계약과 미연결")
    mode = st.radio("데이터 모드", ["fixture", "live"], horizontal=True)
    if mode == "fixture":
        st.warning("합성 Fixture: 알고리즘 검증용이며 실제 조리법 또는 운영 실행 검증이 아닙니다.")
        ids = st.multiselect("레시피", list(FixtureRecipeRepository().curated), default=["fixture-prep-a", "fixture-prep-b"])
    else:
        ids = [v.strip() for v in st.text_input("실제 레시피 ID (쉼표로 구분)").split(",") if v.strip()]
    servings = st.number_input("목표 인분", min_value=1, max_value=4, value=2)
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
            if not isinstance(request, dict) or not isinstance(inventory, dict):
                raise ValueError("expected object")
            chosen = st.session_state.get("planning_fixture_devices" if mode == "fixture" else "planning_catalog_choices", [])
            if mode == "live" and not operational.strip():
                request["recipe_ids"] = list(dict.fromkeys(request["recipe_ids"] + list(st.session_state.get("planning_recipe_choices", []))))
            request["appliance_ids"] = list(dict.fromkeys(request.get("appliance_ids", []) + list(chosen)))
            provider = FixtureApplianceProvider() if mode == "fixture" else CatalogSelectionProvider()
            plan, events = run_planning(request, data_mode=mode, capacities=inventory, appliance_provider=provider,
                                        runtime=live_runtime() if external and mode == "live" else None)
            st.session_state["planning_result"] = (plan, events)
        except (ValueError, TypeError):
            st.error("입력 JSON 형식과 데이터 모드를 확인하세요.")
        except Exception:
            # Raw exceptions may contain a DSN or environment values.
            st.error("시스템 오류로 실행하지 못했습니다. 로컬 설정 및 검수 파일을 확인하세요.")
    if "planning_result" in st.session_state:
        plan, events = st.session_state["planning_result"]
        payload = plan.model_dump(mode="json")
        st.subheader(f"{plan.plan_status} · {plan.data_mode}")
        st.write({"execution_ready": plan.execution_ready})
        render_trace(st, events)
        for title, key in [("원본 레시피", "recipes"), ("변경 재료 및 계량", "ingredients"),
                           ("인분 계산 및 취향 안내", "calculation_trace"), ("조리 준비물 및 사용 단계", "required_tools"),
                           ("가전 원본·정규화 사양", "appliance_specs"), ("가전 요구 및 설정 결과", "appliance_settings"), ("작업 및 손질 안내", "cooking_tasks"),
                           ("병행 Stage", "stages"), ("검증 오류 및 제한 사유", "validation_issues")]:
            with st.expander(title, expanded=key == "validation_issues"):
                st.json(payload[key])
        for title, key in [("LLM 추출·추론 및 원문 근거", "recipe_analysis"), ("공식 URL·검색·본문 추출", "evidence_events"),
                           ("원문 근거 검증", "evidence"), ("가전 사양 보완 후보", "spec_supplements"),
                           ("웹 규칙 계산 후보", "web_calculation_previews"), ("누락 정보", "missing_fields"), ("API 호출 통계", "api_usage")]:
            with st.expander(title):
                st.json(payload[key])
        if plan.cooking_tasks:
            st.graphviz_chart(dag_dot(plan.cooking_tasks))
        st.subheader("최종 JSON")
        st.json(payload)
        st.download_button("JSON 다운로드", plan.model_dump_json(indent=2), "cooking-plan.json", "application/json")
    render_appliance_panel(st, mode)
    render_phase3_panel(st, mode)
