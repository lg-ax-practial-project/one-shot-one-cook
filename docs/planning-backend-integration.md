# Planning 3차 Backend 연동 명세

기준: 2026-12-05, `feat/agent-planning-3`, 기준 main `dccb8781ac076f66bf9c016728111a14c1469653`. **아래 상세 Agent 계약은 구현되었지만 기존 Backend C0 계약에는 연결하지 않았다. Backend 파일·운영 모듈·Docker/CI는 변경하지 않았다.**

## 1. 현재 호출 경계

현재 Worker는 `app.workers.jobs.process()`에서 설정된 Agent 모듈을 import하고 `AgentPlanInput.model_validate(data).model_dump()`를 `agent.run_plan()`에 전달한다. 반환값은 기존 `PlanOutput`으로 검증한 뒤 `app.services.jobs.apply()`가 저장한다.

현재 `PlanOutput`은 `task_drafts` 1~64개만 허용한다. `Draft`에는 recipe_id와 label(1~200자)만 있다. 추가 필드를 금지하며 상태·DAG·출처를 보존하지 못한다. `apply()`는 초안만으로 Session을 ready로 바꾸고, 현재 세션 실행은 첫 작업 활성화/다음 pending 작업 활성화 방식이다. 상세 DAG를 그대로 실행할 수 없다.

기존 `agent.entrypoints.run_plan()`과 `PlanningContractNotSupported`는 유지했다. 상세 결과를 C0 초안으로 평탄화하지 않는다. 운영 Agent 모듈은 여전히 기존 Fixture다. Menu Recognition/Photo/Cooking도 기존 Fixture 진입점이며 이번 작업에서 신규 구현하지 않았다.

### 새로 구현한 내부 진입점

```python
from agent.entrypoints import run_plan_detailed
from agent.planning.enrichment import live_runtime
from agent.planning.runtime import BudgetLimits
from agent.planning.appliances import RegisteredApplianceProvider

# owner_id와 아래 환경/예산은 Backend가 인증·권한 검사한 값이어야 한다.
runtime = live_runtime(BudgetLimits())
result = run_plan_detailed(
    payload,  # 현재 AgentPlanInput 형태를 허용하는 PlanningRequest
    data_mode="live",
    runtime=runtime,
    appliance_provider=RegisteredApplianceProvider(owner_id),
    capacities=trusted_resource_counts,
)
```

이 예시는 **Backend 담당자가 변경 후 연결할 경계**다. 현재 Worker에서 함수를 바꿔 호출하거나 운영 설정을 변경한 것은 아니다. 내부 `run_planning()`은 기존 테스트와 비용 통제를 위해 runtime=None이면 외부 호출을 하지 않는다. `run_plan_detailed()`는 live에서 runtime을 생략하면 OpenAI/Tavily runtime을 생성한다. Fixture에서는 외부 runtime을 자동 생성하지 않는다.

## 2. 실제 입력 계약

[PlanningRequest JSON Schema](planning-input.schema.json)는 현재 구현으로 생성했다. JSON body는 추가 필드를 허용하지 않는다.

| 필드 | 자료형 | 필수/기본값 | 검증 |
| --- | --- | --- | --- |
| recipe_ids | string[] | 필수 | 1~2개, 중복 금지 |
| servings | integer | 필수 | 1~4 |
| preferences | object: recipe_id → Preference | 기본 `{}` | 요청 레시피 ID만 허용 |
| preferences[id].spicy | low/normal/high | 기본 normal | 기존 Backend Preference 그대로 |
| preferences[id].salt | low/normal/high | 기본 normal | 기존 Backend Preference 그대로 |
| appliance_ids | string[] | 필수, 빈 배열 허용 | 최대 8개, 중복 금지 |
| job_id | string/null | 내부 기본 null | 현재 C0 AgentPlanInput에서는 필수 string |
| session_id | string/null | 내부 기본 null | 현재 C0에서는 필수 string |
| task_id | string/null | 내부 기본 null | 현재 C0에서는 키가 필수이며 null 허용 |

다음은 JSON body에 추가한 필드가 아니라 **구현된 서버 측 keyword 인자**다.

| 인자 | 실제 자료형/기본값 | 처리 |
| --- | --- | --- |
| data_mode | live/fixture, 기본 live | 저장소 모드 불일치 거부. Fixture를 live로 대체하지 않음 |
| capacities | dict[str,int], 기본 `{}` | 자원별 0 이상 정수. 미확인 자원은 1개로 보수적 순차 계획. 인간 자원 1개 및 기기 검수 상한 유지 |
| appliance_provider | ApplianceProvider/null | 운영은 인증된 owner_id를 받는 RegisteredApplianceProvider를 전달해야 함 |
| runtime | RequestRuntime/null | LLM/Web Provider, 요청 단위 예산·캐시·통계 |
| repository | RecipeRepository/null | 기본 live DB/명시적 Fixture. InlineRecipeRepository는 개발 원문용 |

C0에는 owner_id/등록 환경/요청 전체 예산이 없다. 이를 사용자 body의 임의 값으로 신뢰하지 말고 Backend의 인증 결과로 전달해야 한다. 공개 카탈로그를 고른 `catalog:MODEL`은 개발용 선택이며 사용자 소유 기기로 승인하면 안 된다. 등록 조회는 owner_id와 appliance_id 및 removed_at 조건을 모두 검사한다.

### 실제 환경변수

- `OPENAI_API_KEY`, `TAVILY_API_KEY`: 서버 환경에서만 읽는다. `.env`는 개발 UI/검증 스크립트에서 override=False로 읽으며 API 입력·응답에 넣지 않는다.
- `PLANNING_LLM_MODEL`: 기본값 없음. 계정의 모델 목록을 확인한 뒤 서버/실행 프로세스에 설정해야 한다. 미설정 시 실제 LLM 호출 0회로 제한 결과를 반환한다.
- PostgreSQL: 기존 DATABASE_URL 또는 DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD 읽기 전용 연결을 재사용한다.
- 공식 도메인: `agent/planning/evidence/domains.json`의 official_domains와 manufacturer_domains. 식품 제조사 도메인은 검수 후 설정에 추가한다.

실연동에서 확인한 모델은 `gpt-4.1-mini-2025-04-14`다. 이것은 코드의 기본 모델이 아니며 API 검증 프로세스의 환경변수로 지정했다. Gemini는 StructuredProvider Protocol의 교체 지점으로만 남겨 두었으며 구현/실연동 검증하지 않았다.

## 3. 실제 출력 계약

`run_plan_detailed()`는 `DetailedPlanningOutput`을 Pydantic 검증하고 JSON-safe dict로 반환한다. [전체 JSON Schema](planning-contract.schema.json)가 기준이다. Decimal은 JSON 문자열, 모르는 수량·시간·설정은 null이다.

| 최상위 필드 | 내용 |
| --- | --- |
| contract_version | `planning-3.0` |
| task_drafts | 현재 항상 `[]`. 기존 C0 실행 초안 생성 경로를 열지 않는 호환 자리 |
| plan | CookingPlan 상세 객체 |
| plan_status | READY/LIMITED/BLOCKED. plan.plan_status와 일치해야 함 |
| execution_trace | 실제 실행 노드 순서, 소요 시간, 변경 필드/건수, 분기 및 API 누적 호출 수 |

**task_drafts가 비어 있어도 plan.cooking_tasks에 참고용 작업이 있을 수 있다. Backend는 이를 자동으로 실행 작업으로 바꾸면 안 된다.** 상세 계약 합의 후 READY인 plan.cooking_tasks를 검증·ID 매핑해서 저장해야 한다.

### plan 필드

| 필드 | 실제 자료형/의미 |
| --- | --- |
| plan_schema_version | 현재 `1.0`. 1·2차 모델의 추가 선택 필드 확장, 상세 wire 계약은 planning-3.0 |
| plan_status, execution_ready, data_mode | 상태, 실행 조건 충족 여부, live/fixture. Fixture는 READY 불가 |
| recipes | 원본 레시피 dict 배열. 원본 수정·자동 검수 승격 없음 |
| target_servings | integer/null |
| ingredients | 재료 키·원문·원본/변경 수량·단위·scale·계산 가능성. 참고 경로는 reference_only=true, adjusted_quantity=null |
| required_tools | 도구 ID, 공통 자원 ID, 수량, 사용/세척 단계, 용기 조건 |
| appliance_specs | 원본 raw와 정규화 결과를 분리한 가전 사양 |
| appliance_settings | source/calculated/candidate/final 설정, 규칙 ID·버전, 출처, 검증·선택 출처, 승인 요구 및 자원 |
| cooking_tasks | task_id/recipe_id/seq/label/instruction/depends_on/type/duration/resources/tool/setting 참조와 병행 검수 플래그 |
| dependencies | `[선행 task_id, 후행 task_id]` 쌍 배열 |
| stages | stage_id와 task_ids 배열. 실행 장벽을 추가하는 의미가 아님 |
| calculation_trace | 인분·계량·취향의 Python 계산/안내 근거 |
| sources | 검수/DB/Fixture/LLM 추출 출처 모델 |
| validation_issues | code/location/reason/severity(limitation/error/system) 배열 |
| recipe_analysis | 미검증 LLM 추출 원문 구조, source_refs, missing_fields, 검증 코드, 실행 불가 계산 미리보기 |
| evidence | 문서 URL·인용·단위·모델·적용 범위·검증 코드, SOURCE_MATCHED_UNVERIFIED/REJECTED/CONFLICT |
| evidence_events | 저장 URL 우선, Search 질의/URL, Extract 본문 건수, 실패/예산/검증 결과 |
| spec_supplements | DB 값과 제안 값을 분리한 CANDIDATE_ONLY/CONFLICT 사양 보완 후보 |
| web_calculation_previews | 기존 계산 엔진으로 생성한 웹 규칙 계산 후보. 검증 상태 retrieved_unverified, final_setting=null |
| missing_fields | code/location/required_from 배열. 사용자만 알 수 있는 정보는 user_input으로 구분 |
| api_usage | 다음 표의 실제 호출 시도·예산·토큰·실행 통계 |

`resource_assignments`는 최상위 중복 필드가 아니라 **plan.cooking_tasks[i].resource_assignments**의 `{resource_id:[slot_index,...]}`다. 시간 미확인은 null이며 인분이 두 배라는 이유로 가열 시간을 두 배로 바꾸지 않는다.

### 출처와 검증의 독립성

db_original은 recipes의 원본, curated는 Source.kind/team_curated·manufacturer와 별도 verification, llm_extracted/llm_inferred는 recipe_analysis.source_refs.origin, user_input은 직접 입력 원본의 source.kind, calculated는 Python calculation_trace, official_appliance/manufacturer 문서는 evidence의 URL/공식 도메인/적용 범위로 표현한다. 모든 개념을 하나의 source enum으로 혼용하지 않는다.

웹 사양/규칙은 검수 저장소에 자동 등록하지 않는다. 검색 점수·공식 도메인·인용 일치·LLM confidence·사용자 승인은 각각 운영 검수를 대신하지 않는다. 사양 보완은 요청 내부 후보 복사본에서만 계산하며 원본 DB/검수 사양을 덮어쓰지 않는다.

## 4. 호출 예산과 Worker 재시도

| BudgetLimits 필드 | 기본/상한 |
| --- | ---: |
| llm_calls | 3 |
| recipe_calls | 1 (복수 레시피는 한 batch) |
| evidence_calls | 1 (문서 batch) |
| retries | 일시 오류 복구 최대 1 |
| search_calls | 2, 회당 결과 최대 3개 |
| extract_calls | 2 |
| documents | 총 URL 제출 3개. 재시도 제출도 포함 |
| seconds | 60초 |

서버는 상한 이하로 낮출 수 있다. OpenAI max_retries=0, Tavily HTTPAdapter max_retries=0이다. 인증/할당량/스키마 실패는 무조건 재시도하지 않는다. 타임아웃·연결/서버 일시 오류만 남은 예산 안에서 최대 한 번 복구한다. 복구 시도도 전체 호출 상한에 포함된다.

api_usage에는 llm_calls/recipe_calls/evidence_calls/search_calls/extract_calls/documents/retries/input_tokens/output_tokens/model/elapsed_sec/remaining_sec/scope/events가 있다. token_usage_complete=false 및 usage_unknown_calls는 타임아웃 등으로 실제 토큰 사용량을 모두 확인하지 못했음을 뜻한다. 외부 호출은 남은 timeout과 요청 deadline으로 제한하고 늦게 도착한 결과는 사용하지 않는다. 이미 제출한 원격 호출의 서버 측 처리/청구까지 취소할 수 있다는 의미는 아니다.

**현재 scope는 single_agent_invocation이다. Celery Job 전체 예산은 구현하지 않았다.** 현재 Worker는 일부 오류에 최대 두 번 재시도할 수 있어 invocation별 상한만으로는 Job 합계 비용을 제한할 수 없다.

Backend 구현 요청:

1. Job 생성 시 원자적으로 총 호출/문서/시간 예산을 저장한다. 사용자 body가 이 예산을 높일 수 없어야 한다.
2. 각 delivery/execution_id에서 남은 예산을 예약하고 BudgetLimits로 전달한다. 중복 delivery·기존 lease fencing과 함께 처리한다.
3. 응답 또는 실패의 호출 시도와 확인 가능한 토큰을 Job에 누적한다. 중단된 in-flight 호출도 재시도 전 사용 가능 예산을 차감해야 한다.
4. 잔여 예산이 없으면 새 Provider 호출을 하지 않고 기존 결과를 제한 저장하거나 시스템 정책에 따라 중단한다. 모델·프롬프트·스키마 버전과 원본 해시를 캐시 키에 포함한다.

Agent 캐시는 요청 내부만 존재하며 recipe/version/content/model/prompt/schema 및 질의/URL로 중복 요청을 제거한다. 캐시 결과는 검수 데이터가 아니다.

## 5. 상태별 적용 정책

| Agent 결과 | Job 권고 | Session·실행 권고 |
| --- | --- | --- |
| READY | completed | live·출처·소유 환경·전체 검증 및 DAG 재검사 후 작업 저장/준비 |
| LIMITED | completed | 상세 결과 저장, 작업/가전 실행 금지 |
| BLOCKED | completed | 차단 사유 저장, 실행 금지 |
| 실제 시스템 오류 | failed | 기존 오류·재시도·세대 정책 유지 |

API 일부 실패/키·모델 미설정/자료 부족은 원본이 있으면 LIMITED가 될 수 있다. 원본 DB 접근 등 system 이슈와 구분한다. 내부 검증 이슈가 system이면 Backend는 시스템 오류 정책을 적용해야 한다.

현재 Session enum에는 plan_limited/plan_blocked가 없다. 최소 변경안은 비READY에 기존 plan_failed를 재사용해 시작을 막고, **completed Job의 상세 plan_status로 참고/차단 화면을 구분**하는 것이다. 기존 replan은 plan_failed에서 허용한다. Session 상태를 새로 나누려면 Frontend enum/재계획 흐름도 함께 합의해야 한다. 이번에 이 변경을 적용하지 않았다.

사용자 승인으로 verification을 true로 바꾸면 안 된다. Fixture, 개발용 카탈로그, 검색 후보의 실행 금지는 저장·조회·start·task 이벤트·설정 승인/전송 경계 모두에서 재검사해야 한다.

## 6. 작업 ID·DAG 보존

추천 방식은 Agent task_id를 보존하거나, 저장 트랜잭션 안에서 `agent_task_id → backend_task_id`를 한 번 생성해 다음 참조를 함께 변환하는 것이다.

- cooking_tasks.task_id와 depends_on, dependencies 양 끝, stages.task_ids
- required_tools.used_by/cleaning_tasks와 appliance_settings.task_ids
- setting ID도 바꾸면 appliance_setting_ref 전부, evidence ID도 바꾸면 spec_supplements.evidence_id 전부

tool_id, recipe_id, appliance_id는 task_id가 아니므로 무차별 치환하면 안 된다. 원본 recipes와 원문 JSON pointer도 보존한다. physical required_resources와 resource_assignments는 소유 환경에 맞춘 물리 자원 매핑을 유지해야 한다.

완료/활성화는 DAG의 모든 depends_on 완료와 실제 점유 자원을 검사한다. 현재처럼 단순히 다음 pending 작업을 활성화하면 안 된다. Stage 전체가 끝날 때까지 대기하는 새 의존성을 추가하지 않는다. 순환/고아 참조/같은 슬롯의 독립 동시 점유/필수 세척·안전 선행 조건을 저장 후에도 검증해야 한다.

## 7. Backend 변경 요청표

| 파일/영역 | 현재 | 요청 변경 | 이유 | 완료 조건 |
| --- | --- | --- | --- | --- |
| app/schemas/contracts.py | C0 PlanOutput/Draft, Job result union | planning-3.0 상세 모델·원본/후보/실행 상태 구분, 빈 호환 task_drafts 수용, OpenAPI 갱신 | 상세 상태·DAG 손실 방지 | JSON 예시 round-trip, 추가/잘못된 버전 거부 |
| app/workers/jobs.py | run_plan→C0 검증 | 버전 협의 후 run_plan_detailed 호출, 신뢰한 Provider/환경/남은 예산 전달 | C0 차단을 우회한 평탄화 방지 | READY/LIMITED/BLOCKED/시스템 오류 구별 테스트 |
| app/services/jobs.py | 초안이면 항상 ready | 상세 결과 저장, 비READY 작업 생성 금지, ID 일괄 매핑 | 미검증 작업 실행 차단 | 비READY start/설정/이벤트 거부 |
| app/services/sessions.py | 시연용 두 ID, 직렬 pending 실행 | 실제 레시피 ID/독립 검수 허용 정책, 상세계획 소유 검증, DAG 기반 작업 활성화 | 실제 DB ID 및 병행 계획 지원 | 고아/미완료 선행/자원 충돌/타 사용자 실행 거부 |
| app/repositories/catalog.py | 검색/모델 조회 | recipe ID 상세 및 사용자 소유 기기 조회 소유권 통합 | 현재 Agent 읽기 전용 인터페이스의 Backend 이전 | ID/version·소유자 필터·읽기 전용 테스트 |
| 상세 계획 저장/조회 | 기존 Job/Session JSON | plan/schema/원본·후보·출처·API 통계·ID 매핑을 같은 세대로 보관 | 부분 저장/참조 손실 방지 | 저장 전후 schema/DAG 동일성 |
| 접근 제어 | 기존 owner 기반 | 상세 결과·근거 조회/다운로드와 appliance 선택에도 owner 적용 | 상세 데이터의 사용자 간 노출 방지 | 다른 사용자 403/404 테스트 |
| Job 비용 제한 | invocation별 예산 없음 | Job 단위 예약/누적/잔여 예산 및 세대 fencing | 재시도마다 예산 초기화 방지 | 중복 delivery·타임아웃 비용 상한 테스트 |
| Agent 배포 | Docker가 app/tests만 COPY | 별도 협의 후 Agent 소스/규칙/SDK 의존성 포함과 모듈 전환 | 현재 이미지에는 Agent가 없음 | 동일 API/Worker 이미지·계약·통합 smoke |

위 수정은 요청 사항이며 이번 PR에서 수행하지 않았다. 인증·체험자 토큰·사진·개인별 권한·Celery 재시도 정책도 보존했다.

## 8. 실제 생성한 JSON 예시

| 사례 | 파일 | 검증 범위 |
| --- | --- | --- |
| 합성 정상 계산 | [01-synthetic-normal.json](planning-phase3-examples/01-synthetic-normal.json) | 실제 공통 Graph, Fixture이므로 LIMITED |
| DB 원본 LLM 분석 | [02-real-db-llm.json](planning-phase3-examples/02-real-db-llm.json) | 실제 OpenAI/DB, 미검증 참고 작업 |
| 공식 URL·검색·추출 | [03-real-official-retrieval.json](planning-phase3-examples/03-real-official-retrieval.json) | 실제 단독 근거 파이프라인 결과, 상세 Plan envelope와 구분 |
| 가전 계산 후보 | [04-synthetic-setting-candidate.json](planning-phase3-examples/04-synthetic-setting-candidate.json) | 합성 검수 규칙의 126초→130초 후보, final=null |
| LIMITED | [05-real-limited.json](planning-phase3-examples/05-real-limited.json) | 실제 LLM 결과의 근거 부족 차단 |
| BLOCKED | [06-synthetic-blocked.json](planning-phase3-examples/06-synthetic-blocked.json) | 잘못된 입력, 실제 API 미호출 |

각 파일의 case_kind가 실제/Fixture를 명시한다. 운영 READY를 생성한 사례는 없다. 예시는 개발 중 실제 응답과 공통 함수 실행에서 생성했으며 민감한 환경·인증·사용자 컨텍스트는 포함하지 않았다.

## 9. Frontend·후속 Cooking 전달사항

재료표는 원문/원본 수량/조정 후보를 구분하고 calculable=false 또는 reference_only=true이면 정확한 맞춤 수량처럼 표시하지 않는다. 준비 도구와 사용/세척 참조, source_refs·evidence의 실제 인용과 제한 코드, API 호출 상태를 보여준다. candidate_setting과 spec_supplements는 운영 설정 화면에서 채택된 값처럼 표현하지 않는다.

실행 버튼은 Job.completed만으로 활성화하지 말고 plan_status/ execution_ready/ data_mode/ 소유 환경을 함께 검사한다. final_setting이 있어도 실제 ThinQ 제어 가능성을 뜻하지 않으며 승인 상태와 전송 결과는 별도다. 작업 UI는 Stage와 DAG를 구분한다.

후속 Cooking에 전달할 핵심은 검증된 전체 plan 버전, 매핑된 task ID·선행 관계·도구/안전 참조·가전 설정 참조·자원 슬롯·출처와 실제 실행 제한이다. 이번에는 Cooking, 이미지/공유 링크/영상 인식, 실제 또는 Mock 장치 전송, 조리 중 일정 재계산을 구현하지 않았다.
