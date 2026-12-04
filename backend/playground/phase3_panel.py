"""No API call on render. Each button runs the shared Planning graph once."""
import os

from agent.planning import run_planning
from agent.planning.enrichment import live_runtime
from agent.planning.llm.recipe_parser import text_recipe
from agent.planning.repository import InlineRecipeRepository, LiveRecipeRepository, CatalogUnavailable


def render_phase3_panel(st, mode):
    st.divider()
    st.header("LLM 레시피 구조화 및 공식 근거")
    st.caption("OpenAI 모델은 PLANNING_LLM_MODEL 환경변수로 설정합니다. 추출·추론은 자동 검수가 아닙니다.")
    st.write({"provider": "OpenAI", "model": os.getenv("PLANNING_LLM_MODEL") or "미설정"})
    if mode == "live":
        query = st.text_input("공개 DB 레시피 검색", key="phase3_recipe_query")
        if st.button("DB 레시피 목록 조회"):
            try:
                st.session_state["recipe_catalog"] = LiveRecipeRepository().list_recipes(query)
            except CatalogUnavailable:
                st.error("레시피 목록을 조회하지 못했습니다.")
        options = st.session_state.get("recipe_catalog", [])
        st.multiselect("Planning DB 레시피 선택", [row["recipe_id"] for row in options], key="planning_recipe_choices", max_selections=2)
        if options:
            st.dataframe(options, width="stretch")
    st.caption("아래 직접 입력은 개발용 원문 분석입니다. 메뉴 인식·운영 세션 생성과 구분합니다.")
    text = st.text_area("개발용 레시피 원문", "재료: 감자 200g\n조리:\n감자 200g을 준비한다.", key="phase3_recipe_text")
    if st.button("원문 구조화 실행 (OpenAI)", disabled=mode != "live"):
        st.session_state.pop("phase3_text_result", None)
        try:
            original = text_recipe(text)
            plan, trace = run_planning({"recipe_ids": [original["recipe_id"]], "servings": 2, "preferences": {}, "appliance_ids": []},
                                       repository=InlineRecipeRepository(original), runtime=live_runtime())
            st.session_state["phase3_text_result"] = (plan, trace)
        except (ValueError, TypeError):
            st.error("원문 형식 또는 길이를 확인하세요.")
        except Exception:
            st.error("구조화 시스템 오류입니다. 민감정보를 제외한 설정을 확인하세요.")
    if "phase3_text_result" in st.session_state:
        plan, trace = st.session_state["phase3_text_result"]
        st.subheader(f"직접 원문 분석: {plan.plan_status} · {plan.data_mode}")
        st.json({"recipe_analysis": plan.recipe_analysis, "missing_fields": plan.missing_fields,
                 "validation_issues": [issue.model_dump() for issue in plan.validation_issues],
                 "api_usage": plan.api_usage, "trace": trace})
