"""Developer panel; all computations delegate to the shared appliance engine."""
import json
from pathlib import Path

from agent.planning.appliances import FixtureApplianceProvider, calculate_appliance
from agent.planning.appliance.normalize import normalize_appliance
from agent.planning.appliance.rules import load_rules
from agent.planning.repository import ApplianceRepository, CatalogUnavailable


def render_appliance_panel(st, mode):
    st.divider()
    st.header("가전 사양 및 독립 계산 테스트")
    if mode == "live":
        st.caption("카탈로그 선택은 개발용입니다. 실제 사용자 등록 가전이나 ThinQ 연결 상태를 의미하지 않습니다.")
        query = st.text_input("가전 모델명 검색", key="appliance_search")
        if st.button("DB 가전 목록 조회"):
            try:
                st.session_state["appliance_catalog"] = ApplianceRepository().list_models(query)
            except CatalogUnavailable:
                st.session_state.pop("appliance_catalog", None)
                st.error("실제 DB 가전 조회 실패. Fixture로 자동 대체하지 않습니다.")
        raw_specs = st.session_state.get("appliance_catalog", [])
        options = {f"catalog:{raw['model_code']}": raw for raw in raw_specs}
        st.multiselect("Planning 개발용 카탈로그 선택", list(options), key="planning_catalog_choices")
        rules = load_rules()
    else:
        st.caption("합성 사양과 규칙입니다. 계산 검증 성공이어도 운영 final_setting은 생성하지 않습니다.")
        provider = FixtureApplianceProvider()
        raw_specs = provider.specs
        options = {raw["_appliance_id"]: raw for raw in raw_specs}
        st.multiselect("Planning 합성 가전 선택", list(options), key="planning_fixture_devices")
        rules = provider.get_rules()
    if not options:
        st.info("가전 목록을 조회하거나 Fixture 모드를 선택하세요.")
        return
    selected = st.selectbox("독립 계산 대상 가전", list(options), key=f"appliance_engine_model_{mode}")
    raw = options[selected]
    spec = normalize_appliance(raw, requested_model=raw["model_code"], data_mode=mode,
                               appliance_id=selected, selection_origin="fixture" if mode == "fixture" else "catalog")
    with st.expander("가전 원본 사양 및 정규화 결과"):
        st.json(raw)
        st.json(spec.model_dump(mode="json"))
    example = st.selectbox("조리 요구 예제", ["oven", "microwave", "induction"], key="appliance_condition_example")
    root = Path(__file__).resolve().parents[1] / "agent" / "tests" / "fixtures" / "appliance_conditions"
    condition = json.loads((root / f"{example}.json").read_text(encoding="utf-8"))
    if mode == "live":
        condition["source"]["kind"] = "retrieved"
        condition["verification"]["verified"] = False
    condition_json = st.text_area("조리 요구 조건 JSON (℃/초/W/g 단위)", json.dumps(condition, ensure_ascii=False, indent=2),
                                  height=300, key=f"engine_condition_{mode}_{example}")
    selected_rule = st.selectbox("적용 규칙 후보", ["자동 선택"] + [r.rule_id for r in rules], key=f"engine_rule_{mode}")
    with st.expander("고정 규칙 및 출처"):
        st.json([rule.model_dump(mode="json") for rule in rules])
    if st.button("가전 계산 실행"):
        st.session_state.pop("appliance_engine_result", None)
        try:
            candidates = rules if selected_rule == "자동 선택" else [r for r in rules if r.rule_id == selected_rule]
            result = calculate_appliance(json.loads(condition_json), spec, candidates, data_mode=mode)
            st.session_state["appliance_engine_result"] = result
        except (ValueError, TypeError):
            st.error("조리 조건의 형식, 단위 및 양수 수치를 확인하세요.")
    if "appliance_engine_result" in st.session_state:
        result = st.session_state["appliance_engine_result"]
        st.subheader(f"가전 계산: {result.validation_status} · {result.data_mode}")
        st.dataframe([{"항목": key, "원본": str(result.source_setting.get(key)),
                       "계산": str((result.calculated_setting or {}).get(key)),
                       "설정 단위 후보": str((result.candidate_setting or {}).get(key)),
                       "운영 최종": str((result.final_setting or {}).get(key))}
                      for key in ["temperature_c", "duration_sec", "power_w", "heat_level"]], width="stretch")
        st.json(result.model_dump(mode="json"))
