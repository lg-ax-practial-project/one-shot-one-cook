# READY 데이터 현황과 Cooking 선행 조건

## 2026-12-07 TASK 2 신규 확보

읽기 전용 재측정: 레시피1,675/기준 인분 존재0/가전76/등록가전0. 기존 정규화기로 76건 모두 PARTIAL, exact_model59/대표모델불일치17, verified0. 운영 검수 레시피·규칙 파일0. 최신 팀 문서에서 최종 시연 메뉴·실물 모델 확정 근거는 찾지 못했다. Backend C0의 카레/가라아게 ID는 실제 DB 검수 완료 메뉴가 아니다.

기존 DB 원문 후보5건을 보존하고, **신규 공식자료 기반 레시피 검수 패키지5개(수동3/가전2)와 참조 가전 패키지2개**를 [review_candidates](../../backend/agent/data/review_candidates/)에 추가했다. 실제 상태·호출은 [candidate-validation.json](../evidence/ready/candidate-validation.json), 실조리 양식은 [체크리스트](ready-cooking-checklist.md)를 따른다. CANDIDATE 폴더는 운영 로더가 읽지 않으며 DB 적재/검수 승격은0이다.

| 실제 DB 레시피 | 이번 확보·검증 | Planning 실측 | 남은 조건 |
| --- | --- | --- | --- |
| MF-8-v1 카레라이스 (수동) | LG 공식 관련 변형 레시피·재료 근거1, 기존 구조화기 스키마 후보, 체크2곳 | LIMITED | 원문 기준 인분/정량·scale/시간/화력/도구·안전/검수자·일시. LG 변형을 DB에 덮어쓰지 않음 |
| MF-320-v1 김치볶음밥 (수동) | 농식품정보누리 관련 변형의 준비재료1인분·30초 구절, 체크2곳 | LIMITED | 해당1인분/30초는 원본 DB 적용 근거 아님. 기존 추출 quote mismatch로 curated 후보 채택 안 함. 원문 대조·재검수 필요 |
| FS-2958-v1 일본식 계란말이 (수동) | 식품안전나라 동일ID 페이지, 기존 DB 단계/재료 구조화 후보, 체크3곳 | LIMITED | 웹 본문은 제목/이미지/빈 재료 섹션 위주. 기준 인분/시간/화력/익힘 안전 근거 미확보 |
| FS-1031-v1 토마토 야채 오븐구이 (가전) | 동일ID 공식 페이지, DB의180℃ 예열 원문 보존, 구조화 후보·체크3곳 | LIMITED | 온도는 기존 DB 레시피 수치. 실제 모델/가열시간/중량/용기/모드 설정 범위/공식 적용표/실조리 필요 |
| FS-1013-v1 미니 그라탕 (가전) | 동일ID 공식 페이지, DB의200℃·약10분 원문 보존, 체크3곳 | LIMITED | 추출 NUMBER_UNGROUNDED/QUOTE_MISMATCH로 curated 후보 채택 안 함. 기준 인분·원문 대조·실제 모델 및 공식 적용 근거 필요 |

새 체크 후보는 총13곳이다. CandidateCheckpoint는 기존 VisionCheckpoint의 항목/상태/불변식을 재사용하되 source.kind=CANDIDATE로 구분한다. 운영의 REVIEWED_RECIPE 게이트를 만족시키지 못하므로 그대로 운영 입력으로 쓸 수 없다. 추가 시간 범위는 모두null이다. 실조리 검수 후 정책 `recipe.cooking.task_policies[local_task_id].vision_checkpoint`에 검수 출처를 붙이는 Backend 적재 PR이 필요하다. 체크 후보가 검수된 조리 완료 기준을 뜻하지 않는다.

ML32WW1/ML39BW는 실제 DB에 존재하는 **참조 모델**이며 시연 선택 모델이 아니다. 저장 공식 매뉴얼 URL을 먼저 Tavily Extract했으나404였고, 이후 Search/제품 페이지로 보완했다. 두 모델의 DB 대표모델은 일치하지만 웹 근거만으로 식품별 적용을 확정하지 않았다. ML39BW 공식 기본사양에서 정격 고주파 출력1,100W를 확보했으며, 조리 출력·조절 범위·변환 규칙으로 사용하지 않는다. 모드별 최소/최대/간격, 예열/용기/분량 적용표는 미확인이다. food_specific_setting/registered_appliance/conversion_rule은 모두null이다.

기존 OpenAI 구조화+Pydantic/원문 검증을 사용했다. 5개 패키지 중3개의 curated_candidate가 스키마/원문 검증을 통과했으나 검수 상태는false이며, 2개는 인용/숫자 근거 검증에서 제외됐다. CandidateRepository에 실제 DB 원본과 허용 후보만 주입해 기존 run_plan_detailed를 실행했으며 5개 모두 LIMITED/execution_ready=false다. READY 조건이나 안전 검증은 변경하지 않았다.

TASK2 호출: Tavily Search 요청14회(6회는 exact_match 질의 형식400, 진단 포함), Extract5회, OpenAI11회(레시피별2회×5+공유 가전 근거1회), 공식 HTML 직접 조회1회, Gemini/Embedding0. 초기 실패 원인은 exact_match=true에 quoted phrase 필요였으며 키를 바꾸지 않았다. recipe source별 짧은 인용과 위치, 본문 hash, 수집 시각, 적용 범위를 남기고 전체 추출 본문은 .local에 보존했다.

Backend 적재 전 원본/관련 변형의 ID·버전과 기준 인분을 대조하고, 검수자·날짜·출처, 수량 scale, 작업 시간/도구/자원/세척/안전 선행, cooking-policy와 관찰 기준을 검수해야 한다. 가전 레시피는 소유 등록된 정확 모델과 공식 모드·출력/온도·시간 범위·간격·예열·용기·분량 및 실조리 검증이 추가로 필요하다. 수동 레시피에는 가전 변환 규칙을 요구하지 않는다.

재현: backend에서 `python -m agent.review.cli --bundle .local/ready-review-bundle.json`. 원본/문서 수집 bundle은 로컬 전용이다. 이미 존재하는 결과는 덮어쓰지 않으며 출력 경로는 review_candidates로 고정된다. 실제 API 호출이 필요하므로 단위 테스트에서는 실행하지 않는다.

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

TASK2 검증: 신규 테스트8개(공식 인용·변형 분리·운영 체크 출처 게이트·후보5개 실제 Planning 재실행), 전체 Agent+Backend 계약 **593 passed, 1 skipped, 32.54초**. 단위/회귀 외부 API0.

## 2026-12-07 v1.7 최종 확인

PR #66 자료(레시피 패키지 5, 참조 가전 2, 체크 후보 13)가 main dc4993e에 있음을 확인했다. 새 수집·DB 쓰기·자동 승격은 없다. 실제 READY 시연 계획은 여전히 0건이며 5개 모두 LIMITED다. Backend 적재에 필요한 스키마·작업은 [agent-backend-handoff](../contracts/agent-backend-handoff.md) §8.
