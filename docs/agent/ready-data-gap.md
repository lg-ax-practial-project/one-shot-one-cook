# READY 데이터 현황과 Cooking 선행 조건

2026-12-05, 기준 main a8b08eb. Agent 담당 안지성. 실제 구현을 기준으로 정리했다. 테스트 READY와 실제 시연 READY를 구분한다.

## 최신 읽기 전용 실측

PostgreSQL transaction_read_only=on으로 레시피 1,675/가전 76/등록 가전 0건을 확인했다. 레시피는 imported 1,675건, base_servings가 존재하는 레시피 0건. agent/recipes 검수 JSON 0개, agent/appliance_rules 운영 규칙 JSON 0개다. 기존 2·3차의 사양 부분 정규화·대표 모델 차이·매뉴얼 접근 실패는 과거 증거이며 이번에 공식 웹을 다시 열지 않았다. 이번 DB 실측은 [검증 요약](../evidence/cooking/ready-db-check.json)에 있다.

| 판정 조건 | 실제 판정 함수 | 필요 데이터 / 출처 | 충족 여부·부족 원인 | 확보 방법 |
| --- | --- | --- | --- | --- |
| 입력 ID·인분·취향·가전 범위 | planning.schemas.PlanningRequest, nodes.load_context | 실제 recipe ID, 인분1~4/메뉴1~2, 서버 검증 소유 환경 | 입력 검증 구현, 실제 등록 가전0 | TEAM_DECISION |
| 검수 원본·버전·근거 | planning.nodes.resolve_recipes / repository.curated_projection | DB original+agent/recipes, source.reference/checked_on/checked_by, verification.verified | 실제 검수 파일0; imported를 verified로 승격하지 않음 | RECIPE_SOURCE, NEEDS_COOKING_TEST |
| 기준 인분·수량·scale·취향 | nodes.customize_recipes / quantity.scale_ingredient / validator.validate_calculations | base_servings, 수량·단위·명시적scale, 원문 수량 템플릿/검수 안내 | 전 레시피 인분NULL, LLM 후보는 검수 아님 | RECIPE_SOURCE, NEEDS_COOKING_TEST |
| 도구·세척·안전 선행 | planning.utensils / nodes.prepare_tools | tool ID/점유/used_by/cleaning_tasks/required_safety_tasks | 알고리즘 구현, 실메뉴 검수 관계 미확보 | RECIPE_SOURCE, NEEDS_COOKING_TEST |
| 정확 모델·모드·설정·규칙 | appliances.calculate_appliance / appliance.validate / validator.validate_appliance_plan | 검수 사양·식품/상태/분량/예열/용기 범위·규칙·간격, registered 소유 가전 | 사양·규칙·등록 환경 검수 부족; candidate_setting은 final 아님 | OFFICIAL_SOURCE, NEEDS_COOKING_TEST, TEAM_DECISION |
| DAG·Stage·자원 슬롯 | scheduler.schedule / validator.validate_structure | task.depends_on, resource_assignments, capacities, 감독·병행 안전 근거 | 합성 데이터 검증 완료, 실제 작업시간·점유 검수 부족 | RECIPE_SOURCE, NEEDS_COOKING_TEST |
| 최종 READY | validator.classify / CookingPlan.readiness | live, 실행 작업 존재, validation_issues 없음, execution_ready=true | 실제 READY 시연 계획 미확보. Fixture는 원래대로 LIMITED | 위 조건 전체 |
| Cooking 시작 | cooking.validator.validate_plan / policy_bundle | planning-3.0 상세 계획, cooking-policy/v1 검수 정책, 출처·레시피 버전·서버 소유 자원 | 새 계약, 실제 Cooking 정책 미확보. Planning READY만으로 안전 정책이 생기지 않음 | NEEDS_COOKING_TEST, TEAM_DECISION |

함수 위치는 [Planning](../../backend/agent/planning/), [Cooking 검증](../../backend/agent/cooking/validator.py)을 따른다. 운영 시작은 기존 C0의 초안 ready 또는 Fixture 미리보기와 별개다.

## 메뉴·가전 확정 여부와 자동 확보 범위

현재 Backend 시연 ID는 카레/치킨 가라아게이며, 이번 지시서의 김치찌개·즉석밥은 후보일 뿐 최종 확정으로 취급하지 않는다. 로컬 D5 부록은 최신 v2.2 우선 메모가 있지만 확정된 실메뉴·정확한 가전 모델과 실조리 검수 근거를 제공하지 않는다. 시연 메뉴/모델/안전 정책은 TEAM_DECISION으로 남긴다. D5 개인 문서는 보존하고 커밋하지 않는다.

기존 DB의 카레 MF-8-v1 및 김치찌개 관련 FS-270/271/272/274-v1 원문을 [review_candidates](../../backend/agent/data/review_candidates/)에 별도 provenance와 함께 저장했다. 즉석밥 제목 일치는 0건이다. URL이 없는 원문에 URL을 생성하지 않았고 온도·시간·출력·규칙을 추정하지 않았다. review_status=CANDIDATE이며 운영 로더는 이 폴더를 읽지 않는다. LLM·Gemini·Embedding·Tavily 호출은 0회, DB 쓰기도 0회다. 자료 자동 수집을 확대하며 Cooking 개발을 기다리게 하지 않았다.

## 테스트 READY 확보

[테스트 factory](../../backend/agent/tests/fixtures/ready_plans/factory.py)는 기존 합성 준비 레시피·가전 조건/사양·규칙을 메모리에서 복사하고 TestRepository/Provider를 **명시적으로 주입**해 실제 run_plan_detailed를 실행한다. Planning 스키마나 fixture 게이트를 변경하지 않았다.

| 사례 | 실제 Planning 결과 | 목적 |
| --- | --- | --- |
| F1 | READY / TEST_FIXTURE | 단일 준비·수동 화구 |
| F2 | READY / TEST_FIXTURE | 단일 오븐, 승인/설정/실제 시작 분리 |
| F3 | READY / TEST_FIXTURE | 두 레시피·독립 병행 작업 |
| F4 | READY / TEST_FIXTURE | 오븐+전자레인지, 복수 가전·자원 |
| F5 | READY / TEST_FIXTURE | 가상30초 안전 최소시간·필수 확인 |
| F6 | READY / TEST_FIXTURE | 선택적 Vision 자리·별도 사용자 확인 |
| F7 | LIMITED | 기존 Fixture 경로 유지 |
| F8 | BLOCKED | 잘못된 입력을 실제 Planning에서 차단 |

양성 시험은 live 모양의 합성 검수 메타데이터이지만 출처에 TEST_FIXTURE를 남기고 context.data_origin=TEST_FIXTURE로 감싼다. 테스트 환경+allow_test_fixture=True 없이는 Cooking이 거부한다. 운영 Repository와 계산 함수는 테스트 폴더를 읽지 않는다. 이 가상 값은 실제품·실조리 검증 근거가 아니다.

## 실조리 검수 기록 양식

| 메뉴·원본 버전 | 정확 가전 모델/모드 | 단계·원문 근거 | 실제 설정 | 실제 시간 | 관찰 가능한 완료 조건 | 안전 최소조건·측정 | 결과·검수자·일시 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 팀 확정 필요 | 모델 코드/설명서 URL·페이지 | 준비/가열/확인/세척 | 미확인 | 미확인 | 팀·조리 시험으로 정의 | 내부 온도 등 사진으로 확정할 수 없는 조건 분리 | 미실행 |

이 결과를 검수 파일·가전 규칙·cooking-policy/v1에 연결하기 전에는 실제 시연 READY나 안전한 조리 완료를 주장할 수 없다.
