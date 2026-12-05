# 검수 가전 규칙 저장소

현재 실제 검증된 조리 변환 규칙은 0건이다. 제조사/팀 검수 근거와 정확한 적용 모델·모드·음식·상태·분량·원본 수치가 확정된 규칙만 JSON으로 추가한다.

내부 스키마는 `agent.planning.appliance.models.ConversionRule`이다. 수치 알고리즘은 Python 코드, 적용 계수와 대응표는 검수 데이터로 분리한다. 규칙 ID/버전, source의 reference/excerpt/checked_on/checked_by와 verification.verified가 모두 필요하다. 수집된 문서(`kind=retrieved`)는 자동 승인하지 않는다.

합성 테스트 규칙은 `agent/tests/fixtures/appliance_rules/`에만 둔다. fixture 모드의 계산 성공은 `FIXTURE_VALIDATED`와 candidate_setting으로 표시하고 final_setting은 null로 유지한다. 운영 저장소에서 fixture 규칙을 로딩하면 오류로 차단한다.

규칙은 DIRECT_MATCH, OFFICIAL_MAPPING, TEMPERATURE_TIME, POWER_TIME, QUANTITY_TABLE, HEAT_MAPPING을 지원한다. 공식 표는 정확한 분량/원본 출력만 선택하며 보간하지 않는다. 설정 단위 반올림에는 필드별 검수 policy/max_deviation이 필요하고 여러 수치를 함께 반올림하면 allowed_final_settings에 조합이 있어야 한다. 검수된 조리 적합성과 실제 ThinQ 제어는 별개다.
