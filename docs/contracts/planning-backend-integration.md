# Planning → Backend 최종 연동 명세

기준: main `6ad8321`, 2026-12-05. Agent 담당 안지성 / Backend 연동 협의 김민. **Agent 상세 계약은 구현됨, Backend 연결·아래 변경 요청은 미구현/미합의다.** 원본은 `git show 6ad8321:docs/planning-backend-integration.md`로 확인한다.

## Backend 수정 작업 요약

1. C0와 planning-3.0을 버전으로 구분하고 전체 상세 모델·Job result Union/OpenAPI를 확장한다.
2. 인증된 소유 환경·등록 가전·남은 Job 예산을 Worker에서 상세 진입점에 전달한다.
3. 상세 계획/출처/상태/ID 매핑을 같은 세대로 저장·조회하고 비READY 실행을 모든 경계에서 막는다.
4. 실제 레시피 허용 정책, task ID/DAG·자원·안전 참조 보존, DAG 기반 실행을 연결한다.
5. Agent/규칙/SDK를 API·Worker 이미지에 포함해 계약/소유권/실행 차단 통합 검증 후 모듈을 전환한다. 현재 AGENT_MODULE을 즉시 변경하지 않는다.

## 1. 현재 계약과 실제 진입점

현재 [Worker](../../backend/app/workers/jobs.py)는 AgentPlanInput을 검증한 dict를 설정 모듈의 run_plan에 전달하고 [C0 PlanOutput](../../backend/app/schemas/contracts.py)으로 검증한다. C0는 recipe_id/label(1~200자) 초안 1~64개만 허용하고 추가 필드를 금지한다. [apply](../../backend/app/services/jobs.py)는 초안으로 Session ready를 만들며 [sessions](../../backend/app/services/sessions.py)는 다음 pending 작업을 직렬 활성화한다. 상태/DAG/자원/출처를 보존하지 못한다.

[실제 Agent](../../backend/agent/entrypoints.py)는 `backend/agent/`, import 경로는 `agent.entrypoints`다.

```python
run_plan(data: dict) -> dict
# C0 입력 검증 → 내부 계획 → 항상 PlanningContractNotSupported
run_plan_detailed(data: dict, *, data_mode="live", runtime=None,
                  repository=None, appliance_provider=None, capacities=None) -> dict
```

run_plan은 READY도 C0로 평탄화하지 않는다. Worker에서 이 모듈을 고르면 AGENT_CONTRACT_ERROR가 되므로 운영은 기존 app.services.fixture_agent를 유지한다. 상세 함수는 DetailedPlanningOutput 검증 후 JSON-safe dict를 반환한다. live에서 runtime 생략 시 OpenAI/Tavily runtime을 만들고 fixture에서는 만들지 않는다. 내부 run_planning(request, *, data_mode='live', repository=None, capacities=None, appliance_provider=None, runtime=None)은 (CookingPlan, trace)를 반환하며 runtime=None이면 외부 호출이 없다.

연결 후 서버 사용 예(현재 Worker에 적용한 코드 아님):

```python
from agent.entrypoints import run_plan_detailed
from agent.planning.enrichment import live_runtime
from agent.planning.runtime import BudgetLimits
from agent.planning.appliances import RegisteredApplianceProvider
result = run_plan_detailed(payload, data_mode="live",
    runtime=live_runtime(BudgetLimits()),
    appliance_provider=RegisteredApplianceProvider(authenticated_owner_id),
    capacities=trusted_resource_counts)
```

## 2. 입력 / 서버 설정

[PlanningRequest 스키마](planning-input.schema.json), 추가 body 필드 금지.

| JSON 필드 | 실제 자료형·기본값 / 제약 |
| --- | --- |
| recipe_ids | 필수 string[] 1~2개, 중복 금지 |
| servings | 필수 integer 1~4 |
| preferences | object[recipe_id, Preference], 기본 {}; 요청 recipe ID만 허용 |
| preferences[id].spicy / salt | low/normal/high, 각각 기본 normal |
| appliance_ids | 필수 string[], 빈 배열 허용, 최대 8개/중복 금지 |
| job_id / session_id | string/null 기본 null(내부); C0는 필수 string |
| task_id | string/null 기본 null(내부); C0는 키 필수/null 허용 |

다음은 body 필드가 아닌 서버 keyword 인자다.

| 인자 | 자료형 / 정책 |
| --- | --- |
| data_mode | live/fixture, 기본 live; repository 모드 불일치 거부, 실패 시 Fixture 대체 금지 |
| runtime | RequestRuntime/null, Provider·예산·캐시·통계 |
| repository | RecipeRepository/null, 기본 live DB 또는 명시적 Fixture; InlineRecipeRepository는 개발 원문용 |
| appliance_provider | ApplianceProvider/null; 운영은 authenticated owner의 RegisteredApplianceProvider |
| capacities | dict[str,int]/null→{}, 0 이상 정수; 미확인 기본 1, 확인된 미보유 0. 인간 자원 1 및 기기 검수 상한 유지 |

C0에는 owner/환경/전체 Job 예산이 없다. 클라이언트 임의 owner_id·자원·catalog:MODEL을 소유 환경으로 신뢰하지 않는다. 등록 조회는 owner_id+appliance_id+removed_at 조건을 검사한다. 현 Session은 시연용 rcp_curry_v1/rcp_karaage_v1만 허용하며 두 ID는 당시 실제 DB에 없었다. 실제 DB ID·독립 검수 레시피 허용/적재/버전·hash 정책을 별도 합의하고 ID 존재만으로 검수를 승인하지 않는다. Repository.get_original(recipe_id)의 read-only 조회 경계도 Backend 이전 협의 대상이다.

환경: OPENAI_API_KEY/TAVILY_API_KEY(서버만), PLANNING_LLM_MODEL(**기본값 없음**, 계정 모델 확인 후 설정), DATABASE_URL 또는 DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD. 개발 .env는 override=False이며 응답에 노출하지 않는다. 모델 미설정 시 LLM 호출0으로 제한한다. 공식/제조사 도메인은 [domains.json](../../backend/agent/planning/evidence/domains.json) 설정이다. Gemini는 Protocol 교체 지점만 있다.

## 3. 출력 계약과 타입

[출력 전체 JSON Schema](planning-contract.schema.json)가 정확한 중첩 타입의 기준이다. Decimal은 JSON 문자열, 모르는 수량·시간·설정은 null. 내부 plan_schema_version은 1.0, 상세 wire 버전은 planning-3.0이다.

| 최상위 필드 | 자료형 / 의미 |
| --- | --- |
| contract_version | literal planning-3.0 |
| task_drafts | array, 현재 항상 []; C0 실행 초안으로 변환하지 않음 |
| plan | CookingPlan object |
| plan_status | READY/LIMITED/BLOCKED, plan.plan_status와 동일 |
| execution_trace | object[]; 실제 노드/시간/변경 필드·건수/분기/API 호출 수 |

| plan 필드 | 자료형 / 전달 의미 |
| --- | --- |
| plan_schema_version | string literal 1.0 |
| plan_status / execution_ready / data_mode | enum / boolean / live·fixture; Fixture READY 불가 |
| recipes / target_servings | 원본 dict[] / integer·null; 원본 수정·자동 검수 승격 없음 |
| ingredients | dict[]; 원문·원본/변경 수량·단위·scale·calculable/reference_only. 참고는 adjusted_quantity=null |
| required_tools | Tool[]; tool/resource ID·수량·사용/세척·용기 |
| appliance_specs | dict[]; raw/정규화 사양 분리 |
| appliance_settings | ApplianceSetting[]; source/calculated/candidate/final, 규칙 ID·버전/출처/검증/선택 출처/승인/물리 자원 |
| cooking_tasks | CookingTask[]; ID/recipe/seq/label/instruction/depends_on/type/duration/required_resources/tool·setting 참조/병행 검수 |
| dependencies / stages | [string,string][] 선행→후행 / Stage[] stage_id·task_ids; Stage 전체 완료 장벽 아님 |
| calculation_trace / sources | dict[] Python 계산 근거 / Source[] 검수·DB·Fixture·추출 출처 |
| validation_issues | Issue[] code/location/reason/severity(limitation/error/system) |
| recipe_analysis | dict[]; 미검증 구조화/source_refs/missing/검증 코드/실행 불가 미리보기 |
| evidence / evidence_events | dict[]; URL·인용·모델·단위·범위·SOURCE_MATCHED_UNVERIFIED/REJECTED/CONFLICT / 수집·실패·예산 이벤트 |
| spec_supplements | dict[]; DB/제안 값 분리 CANDIDATE_ONLY/CONFLICT |
| web_calculation_previews | dict[]; retrieved_unverified 후보, final_setting=null |
| missing_fields / api_usage | dict[] code/location/required_from / dict 호출·시간·토큰 통계 |

resource_assignments는 최상위가 아닌 **plan.cooking_tasks[i].resource_assignments: dict[str,list[int]]**다. 시간 미확인은 null, 인분 두 배로 가열 시간을 두 배로 만들지 않는다. task_drafts=[]여도 참고 cooking_tasks는 있을 수 있으므로 자동 실행 변환 금지다.

db_original은 recipes 원본, curated는 Source.kind(team_curated/manufacturer)+별도 verification, llm_extracted/llm_inferred는 source_refs.origin, user_input은 직접 원본 source.kind, calculated는 Python trace다. 공식 문서는 evidence URL/도메인/적용 범위로 표현한다. 도메인·검색 점수·인용 일치·confidence·사용자 승인은 운영 검수가 아니다. 후보는 요청 내부 복사본만 사용하고 DB/검수 저장소를 덮어쓰지 않는다.

## 4. 호출·재시도와 Job 예산

단일 invocation 상한: LLM 3(레시피 batch 1/문서 batch 1/일시 복구 최대 1 포함), Search 2×결과≤3, Extract 2, 제출 URL 총3(재시도 포함), 60초. BudgetLimits 필드 llm_calls/recipe_calls/evidence_calls/retries/search_calls/extract_calls/documents/seconds는 서버에서 낮출 수만 있다. SDK OpenAI/Tavily HTTP 재시도0; 인증/할당량/스키마는 재시도하지 않고 timeout/연결·서버 일시 오류만 잔여 예산 안에서 복구한다.

api_usage는 llm_calls/recipe_calls/evidence_calls/search_calls/extract_calls/documents/retries/input_tokens/output_tokens/model/elapsed_sec/remaining_sec/scope/events와 token_usage_complete/usage_unknown_calls를 보존한다. timeout 후 토큰 불명과 이미 전송된 요청의 청구 가능성을 숨기지 않는다. deadline 이후 결과는 적용하지 않는다.

**scope=single_agent_invocation이며 Job 전체 예산은 없다.** Worker 최대 두 번 재시도 때 비용이 초기화되지 않도록 Job 생성 시 총 예산 저장→delivery/execution_id별 원자 예약→실패/중단된 in-flight 시도도 누적→잔여 예산을 BudgetLimits에 전달해야 한다. 기존 lease/세대 fencing을 유지하고 사용자 body의 예산 증액을 금지한다. 잔여0이면 호출 없이 제한 저장/시스템 정책으로 종료한다. 요청 캐시 키는 recipe/version/content/model/prompt/schema/query/URL이며 Job 캐시에도 버전·해시가 필요하다. 캐시 적중은 검수가 아니다.

## 5. 상태·저장·실행 정책(Backend 제안)

| 결과 | Job / Session·실행 |
| --- | --- |
| READY | completed; live/execution_ready/출처·버전/소유 환경/전체 검증·DAG 재검사 후 작업 저장·준비 |
| LIMITED / BLOCKED | 업무 결과 completed로 상세·사유 저장, 작업 생성·실행·가전 전송 금지 |
| 실제 system 오류 | failed 및 기존 오류·재시도·세대 정책 |

키/모델 미설정·API 일부 실패·자료 부족은 원본이 있으면 LIMITED일 수 있다. validation_issues의 system은 시스템 오류 정책과 구분 적용한다. 현 Session에는 plan_limited/plan_blocked가 없어 최소안은 비READY에 plan_failed를 사용하고 completed Job의 상세 plan_status로 화면을 구분한다. 기존 replan은 plan_failed에서 가능하다. 새 Session enum은 Frontend와 별도 합의한다.

계획 schema/원본·후보·출처/API 통계/ID 매핑을 동일 plan 세대로 원자 저장·조회한다. 타 사용자 상세·근거 조회/다운로드도 owner 검증한다. Fixture/카탈로그/미검증 후보 실행 차단은 apply뿐 아니라 start/task 이벤트/설정 승인·전송에서 재검사한다. 사용자 승인이 verification을 바꾸면 안 된다.

## 6. ID·DAG·자원 보존

task_id를 보존하거나 트랜잭션 내 단일 agent_task_id→backend_task_id 매핑으로 다음을 함께 변환한다: cooking_tasks.task_id/depends_on, dependencies 양 끝, stages.task_ids, required_tools.used_by/cleaning_tasks, appliance_settings.task_ids. setting ID 변경 시 appliance_setting_ref, evidence ID 변경 시 supplements.evidence_id도 변환한다. recipe/tool/appliance ID와 원본 recipes/JSON pointer는 task ID처럼 치환하지 않는다.

physical required_resources/resource_assignments와 검수된 final duration_sec를 유지한다. 고아/순환·공유 슬롯 충돌/세척·안전 선행을 저장 후에도 검사한다. 활성화는 모든 depends_on 완료와 실제 점유 자원 기준이며 “다음 pending”이나 Stage 전체 장벽으로 대신할 수 없다.

## 7. 수정 파일과 완료 조건(미구현)

| Backend 파일/영역 | 요청 / 완료 조건 |
| --- | --- |
| app/schemas/contracts.py | 상세 모델·result Union·빈 초안·OpenAPI; 예시 round-trip/잘못된 버전·추가 필드 거부 |
| app/workers/jobs.py | 상세 진입점·인증 환경·잔여 예산; 세 상태/시스템 오류 구분 |
| app/services/jobs.py | 상세 저장·ID 일괄 매핑·비READY 차단; start/설정/이벤트 거부 |
| app/services/sessions.py | 실제/독립 검수 ID 허용·DAG 활성화; 고아·미완료 선행·자원·타 사용자 거부 |
| app/repositories/catalog.py | ID/version read-only 상세·소유/미삭제 등록 가전 조회 |
| 저장·접근·Job 예산 | 같은 세대 schema/DAG 보존, 타 사용자403/404, 중복 delivery/timeout 비용 상한 |
| Docker/의존성/설정 | Agent 소스·recipes/규칙·SDK 포함, 동일 API/Worker 이미지; 계약·통합 smoke 후 모듈 전환 |

기존 인증/체험자 토큰/사진·동의/소유권/Celery 정책을 보존한다. 현재 Docker는 app/tests만 COPY하고 Agent/SDK를 포함하지 않는다.

## 8. Frontend와 후속 Cooking 전달

원문/원본/조정 후보·reference_only/calculable, 도구 사용·세척, source_refs/evidence 인용·제한·API 상태를 구분 표시한다. 후보/보완 사양을 채택된 최종값처럼 표시하지 않는다. 실행 버튼은 Job.completed뿐 아니라 plan_status/execution_ready/data_mode/소유 환경을 검사한다. final_setting도 ThinQ 제어 검증은 아니며 manual/requires_user_approval=true와 전송 결과는 별개다.

Cooking에는 검증된 전체 plan/version·매핑된 ID/선행·도구/안전/설정/자원·출처/제한을 전달해야 한다. 실제 Cooking·장치 전송·조리 중 재계산은 없다. [예시 폴더](../evidence/planning/examples/)의 01/04/06은 합성, 02/05는 실제 DB·LLM, 03은 단독 공식 근거 파이프라인으로 상세 envelope와 다르다. 모든 예시에서 운영 READY를 검증한 것은 아니다.
