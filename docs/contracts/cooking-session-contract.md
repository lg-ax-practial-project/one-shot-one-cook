# Cooking 상태·이벤트·변경안 계약 v1

기준: main a8b08eb 이후 Cooking PR 1, PR 2(진행 엔진·LangGraph)에서 갱신. Agent 담당 안지성 / Backend 김민 협의. **새 Agent 내부 계약이며 기존 Backend 공통 모델·Worker·운영 AGENT_MODULE은 변경하지 않았다.** Agent는 제안만 반환한다. Backend가 인증·최신성·안전·트랜잭션을 검증하고 저장해야 확정된다. 진행 엔진 이벤트는 외부 AI/API 호출0이고, 선택적 사진 확인(check_requested)만 Vision Provider를 최대 1회(+일시 오류 재시도 1회) 호출한다.

## 1. 실제 호출

```python
from agent.entrypoints import start_cooking_session, handle_cooking_event
start_cooking_session(data: dict, *, clock=None, allow_test_fixture=False) -> dict
handle_cooking_event(data: dict, *, clock=None, allow_test_fixture=False,
                     trusted_appliance_event=False) -> dict
```

반환은 CookingResponse를 Pydantic 검증한 JSON-safe dict. 잘못된 입력 형태/서버 설정은 `agent.cooking.validator.CookingContractError`(.code/.message), 유효한 요청의 업무 거부는 event_result.status=REJECTED와 코드다. 내부 경로·키·원시 예외는 반환하지 않는다. [소스 모델](../../backend/agent/cooking/schemas.py), [시작 schema](cooking-start.schema.json), [이벤트 schema](cooking-event.schema.json), [응답 schema](cooking-response.schema.json).

## 2. 입력과 실제 Planning 연동

| 시작 필드 | 실제 자료형/의미 |
| --- | --- |
| session_id | string, Backend 인증·소유 검증된 기존 세션 ID |
| plan_id | string, 저장된 Planning Job ID/불변 상세계획 참조. 임의 새 세션 생성 ID 아님 |
| plan_version | integer≥0, **현재 Backend의 변경 가능한 세션 버전**. 별도 state_version을 만들지 않음 |
| plan | DetailedPlanningOutput: contract_version=planning-3.0, plan_schema_version=1.0. C0 초안/Fixture Preview만으로 대체 불가 |
| context.data_origin | LIVE/TEST_FIXTURE. 신뢰한 서버가 결정하며 일반 사용자 body로 결정하지 않음 |
| context.capacities | dict[str,strict integer≥0], 소유 환경 수량. 미확인 기본1, human은1, 가전 검수 상한 유지 |
| context.task_source_refs | Backend task ID→원래 Agent `recipe_id:local_task_id` 매핑. ID를 보존했으면 {} |

이벤트 입력은 시작 필드에 `state:CookingState`, `event:CookingEvent`, 선택 `receipt:EventReceipt|null`을 추가한다. state는 Backend가 읽은 **현재 확정 스냅샷**이며 클라이언트가 임의 작성한 상태를 전달하지 않는다. Agent는 별도 운영 상태 저장소나 checkpointer를 만들지 않는다. 조회/재접속/재시작 복원은 Backend 책임이다.

계획 READY/live/execution_ready/빈 검증 이슈, DAG·Stage·자원·가전 역참조를 기존 Planning 검증기로 재검사한다. task ID를 변환했다면 DAG·Stage·도구·가전 참조도 함께 변환하고 context.task_source_refs를 전달해야 한다. 원본 recipes/정책은 바꾸지 않는다. plan/policy/context 해시를 상태에 고정해 이후 조용한 교체를 거부한다. 해시는 신뢰한 Backend 저장소를 대신하는 전자서명이 아니다.

각 원본 레시피에는 검수된 `cooking` 확장이 필요하다. schema_version=cooking-policy/v1, recipe_version, Planning Source(reference/checked_on/checked_by), verification.verified, task_policies[원래 local task ID]를 둔다. 정책 필드는 min_elapsed_sec, confirmation(NONE/USER_CONFIRMATION/SAFETY_REQUIRED), confirmation_code/instruction, optional_vision, appliance_finish_required, 검수된 manual_alternative다. 기준이 없으면 COOKING_POLICY_MISSING/UNVERIFIED로 거부한다. Client가 안전시간/확인 정책을 낮출 수 없다. 이 확장도 검수 대상이며 Planning READY가 Cooking 안전 검수를 자동 생성하지 않는다.

## 3. 이벤트와 버전

공통: event_id=UUID v4, session_id, type, plan_version, task_id/task_revision(작업 이벤트 필수), occurred_at(선택 timezone-aware), payload. abort는 task_id/task_revision=null이다. 기존 Backend 필드 **task_revision**을 재사용하며 별도 task_version을 만들지 않는다. occurred_at은 안전 시간 근거로 신뢰하지 않는다.

| 실제 type | 의미 / payload |
| --- | --- |
| task_started | START_STEP. 모든 선행·자원·설정 조건을 검사 |
| task_completed | COMPLETE_STEP. 기존 이름 재사용, user_confirmed=true 필수 |
| view_previous | GO_BACK. 표시 안내만 변경, 완료/시작/가전 상태 불변 |
| appliance_approved / appliance_rejected | 설정 승인/거절, 임의 설정값을 입력받지 않음 |
| appliance_started | 기기 앞 실제 시작 확인, user_confirmed=true |
| timer_elapsed | 화면 타이머 알림, 완료나 안전 충족으로 취급하지 않음 |
| appliance_status | command_id + appliance_status=settings_applied/settings_failed/running/stopped/finished/unknown. 신뢰한 Backend Adapter의 keyword 승인이 필요 |
| check_requested / check_cancelled / check_confirmed | REQUEST_CHECK(image_ref) / CANCEL_CHECK / CONFIRM_CHECK(필수 확인: check_id,user_confirmed, 사진 결과: +decision,confirmed_extra_sec) — §7 |
| abort | 조리 중단. 현재 전역 plan_version 일치 필요 |

진행에 영향을 주는 변경은 task_revision을 증가시킨다. 선택적 체크 자리/안내는 작업 판단 버전을 바꾸지 않는다. 세션 변경안은 plan_version+1을 제안한다. 오래된 **작업 revision**은 거부한다. 다른 병행 작업 때문에 전역 버전만 달라진 정상 이벤트는 task_revision이 같으면 현재 스냅샷에서 다시 계산할 수 있다. 미래 버전은 거부한다.

현재 Backend sessions.event는 전역 버전 일치/단일 active 작업을 가정한다. 병행 지원 시 해당 경계를 확장해야 하며 이미 구현됐다고 주장하지 않는다. Agent 응답을 반영할 때 expected_plan_version과 expected_task_revisions를 CAS로 검사하고, 충돌하면 최신 상태를 읽어 원래 이벤트를 재계산한다. 오래된 변경안을 그대로 덮어쓰면 안 된다.

## 4. 반환과 적용

| 필드 | 의미 |
| --- | --- |
| schema_version / engine / data_origin | cooking-session/v1, graph(기본, PR 2 LangGraph) 또는 mock(개발 전용, 같은 순수 규칙), LIVE/TEST_FIXTURE |
| expected_plan_version / expected_task_revisions | 계산에 사용한 확정 버전, 변경 전 작업 revision |
| event_result | ACCEPTED/REJECTED/DUPLICATE, event_id/code/message/retryable. ACCEPTED도 아직 미확정 제안 |
| proposed_state / proposed_changes | CookingState 전체 후보와 변경 요약. 아직 DB 상태 아님 |
| proposed_commands | APPLY_SETTINGS, transport=MOCK, remote_start=false. Agent는 실제/Mock 전송을 호출하지 않음 |
| receipt | 수락 이벤트의 ID/hash/적용 예정 버전. Backend가 상태·명령 outbox와 원자 저장 |
| current_actions / upcoming_steps | 전체 active 작업, DAG상 다음 작업과 blocked_by/can_start. Stage 전체 장벽을 추가하지 않음 |
| pending_approvals / completed_steps | 승인 대상 최종 설정 및 완료 작업 ID |
| notices / next_expected_events | 사용자 안내와 다음 이벤트 힌트 |
| external_api_calls | 이번 호출의 Vision Provider 호출 수. 사진 확인 외 이벤트는 0 |
| check_result | check_requested 결과(CookingCheckResult) 또는 null |
| execution_trace | Graph 노드명·소요 ms·변경 필드·노드별 외부 호출0. 운영 상태 아님 |

REJECTED/DUPLICATE는 새 상태·변경·명령·receipt가 없다. duplicate 여부는 Backend가 owner+세션+event_id로 조회한 receipt를 전달할 때만 알 수 있다. 같은 ID/다른 내용은 EVENT_ID_CONFLICT. Backend는 **거부 응답도 포함해** 전체 이벤트 멱등 응답을 저장·반환해야 한다. Agent의 인메모리 예시를 운영 멱등성 보장으로 대신하지 않는다.

Backend 적용 순서: 소유권·세션/계획·원문/정책 스냅샷 조회 → 기존 event receipt 있으면 저장 응답 반환 → Agent 호출 → 최신 버전/DAG/안전/소유 기기 재검사 → 상태·작업 이력·receipt·명령 outbox를 한 트랜잭션으로 확정 → command_id로 멱등 Mock 전송 → 전송 결과 이벤트 반영. 승인 이벤트 중복 시 명령을 다시 만들거나 전송하지 않는다. Job/프로세스 장애 후 outbox/lease 복구는 Backend 연동 테스트 대상이다.

## 5. 가전·시간·안전

승인→설정 요청→Backend의 settings_applied 확인→task_started→사용자가 직접 시작→appliance_started 확인으로 started_at을 서버 시각에 기록한다. 승인만으로 시작 시간을 만들지 않는다. 설정 준비 중 가전 슬롯을 예약해 다른 작업이 설정을 덮어쓰지 못하게 한다. 가전 종료/타이머만으로 음식 완료를 확정하지 않고 사용자 완료·검수 안전시간·필수 확인을 함께 검사한다. 거절 시 검수된 안내가 있으면 표시하되 임의 설정/안전하지 않은 대안으로 진행하지 않는다.

Clock Protocol.now()를 서버 의존성으로 주입한다. 클라이언트 occurred_at·타이머는 최소시간을 앞당기지 못한다. 계획 duration/DAG/Stage/권장 시간표는 수정하지 않는다. 완료 상태에는 작업 시작/완료·실제 경과 계산 근거, 승인/설정/실제 시작·사용자/안전 확인이 남는다. 세션 종료는 finished/ALL_REQUIRED_TASKS_CONFIRMED 또는 cancelled/USER_ABORT다. 중단해도 가전이 꺼졌다고 주장하지 않는다.

### 5.1 전체 경과시간과 작업별 타이머 상태 (최종 Agent 수정 TASK 4, 선택 필드 추가)

CookingResponse에 기존 필드를 바꾸지 않고 다음 선택 필드를 더한다. 모두 서버 시각 기준이며 상태를 다시 읽어도 시작 시각은 바뀌지 않는다.

| 필드 | 의미 |
|---|---|
| session_started_at | CookingState.started_at(조리 시작 시각) |
| session_ended_at | CookingState.ended_at(완료·중단 시각, 진행 중이면 null) |
| session_elapsed_sec | 조리 중이면 현재−시작, 완료·중단 뒤에는 종료−시작(더 늘지 않음). 거절 응답은 0 |
| task_timers[] | 모든 작업의 타이머 상태(아래) |

task_timers 항목: task_id, task_state(pending/active/done), timer_status, timer_duration_sec(계획 단계 시간+사용자가 확인한 추가 시간, 없으면 null), task_elapsed_sec(실제 시작 뒤 경과, 완료 시 고정, 시작 전·기기 시작 대기 중 null), timer_remaining_sec, timer_started_at, timer_notified. current_actions·upcoming_steps 행에도 timer_status, timer_duration_sec, timer_remaining_sec를 더한다.

timer_status: NOT_STARTED(시작 전), WAITING_APPLIANCE_START(가전 단계를 열었지만 기기 시작 확인 전: 시간이 흐르지 않음), RUNNING, ELAPSED(시간 도달: 익힘·완료가 아님, 작업은 사용자가 완료할 때까지 active), NO_TIMER(원문 시간이나 검증된 가전 설정 시간이 없음), DONE. 새 일시정지 상태는 없다.

요리 전체 경과(session_elapsed_sec), 작업 실행 경과(task_elapsed_sec), 단계 타이머(timer_duration_sec/remaining)는 서로 다른 값이다. AI 추정 시간은 단계 시간이 아니므로 타이머가 되지 않는다(TASK 3). timer_elapsed 이벤트 처리(작업당 한 번, 중복은 TIMER_ALREADY_NOTIFIED)는 바뀌지 않았다.

## 6. 추가 조리(extension) 기록

TaskProgress.extensions: list[ExtensionRecord]. 계획 duration·DAG·Stage·권장 시간표·병행 작업 시작 시각은 **바꾸지 않고** 별도 기록으로만 남긴다.

| 필드 | 의미 |
| --- | --- |
| extension_id / task_id / task_revision / check_id | 기록 ID, 대상 작업, 제안 시점 task_revision, 근거가 된 사진 체크(없으면 null) |
| planned_duration_sec | 원본 계획 예상 시간 복사본. 계획 값과 다르면 STATE_EXTENSION_INVALID |
| elapsed_sec | 서버 시각 기준 started_at부터 제안 시점까지 실제 경과 |
| proposed_extra_sec | 추가 조리 제안 초. **레시피 허용 연장 범위 근거가 있을 때만** 숫자, 없으면 null |
| confirmed_extra_sec | 사용자가 확인한 추가 초. CONFIRMED일 때만, proposed_extra_sec 이하 |
| basis / basis_ref | RECIPE_ALLOWED_RANGE(+근거 참조) 또는 NO_NUMERIC_BASIS(숫자 없이 "조금 더 진행 후 재확인") |
| reason_code / status | 제안 사유 코드, PROPOSED/CONFIRMED/DECLINED |
| proposed_at / decided_at | 서버 시각. PROPOSED면 decided_at=null |

정책: extension은 조리를 늘리는 방향만 표현한다. 완료 판정은 여전히 원래 min_elapsed_sec(서버 시각)과 필수 확인을 검사하므로 extension으로 안전 최소 시간을 앞당기거나 줄일 수 없다. Backend는 extension을 작업 이력으로 저장하고 계획 스냅샷을 수정하지 않는다. 제안은 사진 확인 NOT_YET 결과에서만 PROPOSED로 생기고, CONFIRM_CHECK(ACCEPT_EXTENSION)로만 CONFIRMED가 된다(§7).

## 7. 조리 중 사진 확인 (P0 2단계, REQUEST_CHECK / CANCEL_CHECK / CONFIRM_CHECK)

사진 확인은 **선택 기능**이다. 사진을 찍지 않아도 task_started/task_completed 진행은 그대로다. 필수 사용자·안전 확인(USER_CONFIRMATION/SAFETY_REQUIRED)은 사진으로 대체되지 않고 명시적 check_confirmed가 계속 필요하다. 사진으로 내부 온도·미생물 안전·완전 익힘을 확정하지 않는다.

### 7.1 호출과 서버 주입

```python
handle_cooking_event(data, *, clock=None, allow_test_fixture=False, trusted_appliance_event=False,
                     image_resolver=None, vision_provider=None, trusted_check_result=False) -> dict
```

image_resolver(기본 Recognition `StoredImageResolver`, `photos/img_<32hex>.(jpg|png|webp)`만 허용)와 vision_provider(기본 `COOKING_VISION_PROVIDER`)는 서버가 주입한다. 일반 사용자 body로 받지 않는다. Recognition의 이미지 전처리(형식·크기·EXIF 제거·축소), 호출 예산/재시도(일시 오류 1회), 오류 분류를 그대로 재사용한다.

| 설정 | 값 |
| --- | --- |
| COOKING_VISION_PROVIDER | openai(기본, Responses API 구조화 출력) / mock(local·dev·development·test 전용, 운영 MOCK_NOT_ALLOWED) |
| COOKING_VISION_MODEL | OpenAI 모델 ID. 미설정 시 RECOGNITION_VISION_MODEL 또는 gpt-4.1-mini. 모델 형식이 틀리거나 OPENAI_API_KEY가 없으면 외부 호출 0회로 거절한다. |
| COOKING_VISION_MOCK_SCENARIO | expected, not_yet, overcooked, blur, steam, dark, glare, occluded, out_of_frame, wrong_target, not_visible, uncertain, unsure_target, temporary_error, permanent_error, invalid_response |
| COOKING_RETAKE_LIMIT | 연속 재촬영 한도(기본 3, 1~10). 도달 시 재촬영 대신 사용자 확인 질문 |

### 7.2 체크 지점 데이터

체크 지점은 코드가 아니라 레시피 Cooking 정책 데이터다: `recipe.cooking.task_policies[local_task_id].vision_checkpoint` (`cooking-checkpoint/v1`, [모델](../../backend/agent/cooking/check_schemas.py) `VisionCheckpoint`). 정책 해시에 포함되므로 세션 중 조용히 바뀌지 않는다. 체크 지점이 없는 단계의 check_requested는 CHECK_NOT_AVAILABLE(사진 분석·Provider 호출 없음)이다.

| 필드 | 의미 |
| --- | --- |
| checkpoint_id / source.kind,reference | 식별자, TEST_FIXTURE 또는 REVIEWED_RECIPE와 출처 |
| target / step_goal | 화면에 보여야 할 음식·용기, 관찰 가능한 완료 상태 설명 |
| items[] | item_id, label, look_for, allowed_values, expected_values(완료 조건), overcook_values(과조리 신호), value_descriptions(값별 관찰 가능한 의미, 160자 이하, 프롬프트 자료) |
| allowed_extension | step_sec, max_total_extra_sec, source_ref. **없으면 숫자 연장을 제안하지 않는다** |
| overcook_guidance / not_yet_question | 과조리 행동 안내, 허용 범위 초과 시 화력·상태 확인 질문 |
| photo_unverifiable_safety | 사진으로 확인할 수 없는 안전 항목(예: 중심 온도). 항상 안내 |
| retake_tips | 재촬영 이유별 체크 지점 전용 안내(없으면 기본 문구) |

P0 데이터는 테스트 Fixture 메뉴 3곳(`backend/agent/tests/fixtures/ready_plans/vision_checkpoints.json`: 물 끓이기, 양파 볶기, 오븐 데우기)이며 모두 TEST_FIXTURE다. 시연 메뉴가 확정되면 실제 검수 레시피의 같은 위치 데이터만 교체한다.

### 7.3 REQUEST_CHECK = check_requested

이벤트 payload: `image_ref`(필수). 대상 작업은 active이고 실제 시작(started_at)이 있어야 한다. Graph:

`validate_event(task_id·task_revision) → check_context → resolve_image(Image Resolver+전처리) → observe_image(OpenAI 구조화 관찰 1회) → decide_check(Python 결과 검증+규칙) → apply_check → compute_actions → validate_proposal → build_response`

모델은 **관찰만** 한다(품질 이슈, 대상 일치 YES/NO/UNSURE, 단계 항목 값과 불확실 표시). 완료 판단·행동 결정은 [Python 규칙](../../backend/agent/cooking/check_rules.py)이 한다. 모델 confidence를 정답 확률로 쓰지 않는다. 관찰 값이 allowed_values 밖이거나 모르는 항목이면 PROVIDER_RESPONSE_INVALID(사진 품질 문제가 아님).

OpenAI에는 target, step_goal, 항목의 label·look_for·allowed_values·value_descriptions만 보낸다. expected_values·overcook_values·연장 범위는 보내지 않는다(모델이 정답을 맞추지 않도록). 사진 속 글자·지시는 명령이 아니라 관찰 자료로 취급하라고 지시한다. 이미지는 Recognition 전처리 후 이미지 데이터 URL로 보내며 image_ref·경로는 보내지 않는다. 구현: [openai_vision.py](../../backend/agent/cooking/openai_vision.py), Recognition과 공유하는 HTTP 호출·오류 분류는 `agent.openai_structured.generate_structured`.

규칙(우선순위 순):

| assessment / recommended_action | 조건 | 사용자 확인 |
| --- | --- | --- |
| RETAKE_REQUIRED / RETAKE | 품질 이슈(STEAM,BLUR,DARK,GLARE,OCCLUDED,OUT_OF_FRAME), 대상 안 보임(TARGET_NOT_VISIBLE), 다른 음식(WRONG_TARGET). retake_reason+retake_guidance | 아니오 |
| UNCERTAIN / ASK_USER | 재촬영 연속 한도 도달, 대상 일치 UNSURE, 항목 불확실·미관찰 | 예(질문) |
| POSSIBLE_OVERCOOKING / REDUCE_HEAT_OR_ADJUST | overcook_values 관찰 | 아니오(즉시 안내) |
| SAFETY_NOTICE / KEEP_MINIMUM_TIME | 기대 상태지만 서버 시각 안전 최소 시간 미충족, 또는 사진 불가 안전 항목+필수 안전 확인 미완료 | 아니오. **완료 제안 금지** |
| EXPECTED_STATE / CONFIRM_COMPLETION | 모든 항목 expected, 최소 시간 충족 | 예 |
| NOT_YET / EXTEND_AND_RECHECK | 덜 진행. allowed_extension이 있고 범위 안이면 숫자(step_sec, 잔여 범위 이하) + RECIPE_ALLOWED_RANGE, 없으면 NO_NUMERIC_BASIS("조금 더 진행 후 다시 확인") | 예 |
| NOT_YET / CHECK_HEAT_AND_STATE | max(경과-계획 시간, 확인된 연장 합) ≥ max_total_extra_sec | 예(질문) |

결과 처리: TaskCheck(OPTIONAL_VISION)에 `observation=CookingCheckResult`를 기록한다. status는 RETAKE_REQUIRED / PENDING_CONFIRMATION(사용자 확인 필요) / ANALYZED. 연장 제안은 extensions에 PROPOSED로 남긴다(§6). **task_revision·작업 상태·가전 설정을 바꾸지 않는다.** 같은 작업의 이전 미응답 사진 제안은 CANCELLED, 그 연장은 DECLINED가 된다. 응답 `check_result`와 `external_api_calls`(Provider 호출 수), 노드별 trace에 호출 수가 담긴다.

CookingCheckResult(`cooking-check/v1`) 주요 필드: session_id, plan_version, task_id, **task_revision(요청 시점 값 그대로)**, check_id, checkpoint_id/checkpoint_source, image_ref/image_hash, image_quality{status GOOD/POOR, issues}, observed_state, uncertain_observations, expected_state, assessment, recommended_action, retake_reason/retake_guidance/consecutive_retakes, user_confirmation_required/user_question, extension_proposal{proposed_extra_sec|null, basis, basis_ref, reason_code, guidance}, safety_notice, elapsed_sec/min_elapsed_sec, evidence, provider{provider, model, calls, elapsed_ms}. 변경안은 CookingResponse.proposed_changes/proposed_state에 있다.

### 7.4 CONFIRM_CHECK = check_confirmed (OPTIONAL_VISION)

payload: check_id, user_confirmed=true, `decision`(ACCEPT_COMPLETION / ACCEPT_EXTENSION / DECLINE), 선택 `confirmed_extra_sec`. 대상 체크는 PENDING_CONFIRMATION이어야 한다(아니면 CHECK_NOT_PENDING).

- 체크의 task_revision ≠ 현재 task_revision이면 **STALE_CHECK_RESULT**(변경안 없음).
- ACCEPT_COMPLETION: CONFIRM_COMPLETION·ASK_USER·CHECK_HEAT_AND_STATE 결과에서만. task_completed와 같은 게이트(서버 시각 최소 시간, 필수 확인, 가전 종료 확인)를 통과해야 완료된다.
- ACCEPT_EXTENSION: EXTEND_AND_RECHECK 결과에서만. confirmed_extra_sec ≤ proposed_extra_sec(생략 시 제안값), NO_NUMERIC_BASIS면 숫자 불가. extension CONFIRMED, task_revision+1, 계획 불변.
- DECLINE: 제안 거절 기록, 연장 DECLINED.

CANCEL_CHECK = check_cancelled: 선택 체크 취소, 해당 PROPOSED 연장은 DECLINED. 필수 확인은 취소 불가.

### 7.5 동시성·멱등·오류 (Backend 책임 포함)

- 요청 시점 task_id·task_revision을 결과에 그대로 담는다. Backend는 반영 직전 expected_task_revisions로 **다시 CAS 확인**한다.
- CAS 실패 시 모델을 다시 부르지 말고 저장한 결과로 재적용한다: 같은 이벤트(event_id 동일, 최신 plan_version·task_revision)에 `payload.check_result`를 넣고 서버 인자 `trusted_check_result=True`로 호출 → 작업 revision이 바뀌었으면 STALE_CHECK_RESULT, 같으면 Provider 호출 0으로 기록. 신뢰 플래그 없는 check_result는 CHECK_RESULT_UNTRUSTED.
- check_id = uuid5(session_id:event_id:optional-vision). 같은 check_id 재요청은 Backend receipt로 같은 응답을 돌려준다(DUPLICATE, Provider 재호출 없음). 실제 멱등 저장은 Backend 책임.
- 외부 API 장애는 사진 품질로 바꾸지 않는다: REJECTED + code(PROVIDER_TIMEOUT/PROVIDER_TEMPORARY/PROVIDER_RATE_LIMIT는 `retryable=true`, PROVIDER_AUTHENTICATION/PROVIDER_QUOTA_EXHAUSTED/PROVIDER_MODEL_INVALID/PROVIDER_RESPONSE_INVALID/CONFIGURATION_ERROR는 false). 일시 오류와 JSON으로 읽을 수 없는 응답은 Agent 내부에서 1회 재시도 후 반환한다(Recognition과 같은 호출 예산). 429는 RetryInfo가 있고 일·과금 한도가 아니면 PROVIDER_RATE_LIMIT(재시도 가능), 그 밖에는 PROVIDER_QUOTA_EXHAUSTED다. 이미지 문제는 IMAGE_REF_INVALID/IMAGE_UNAVAILABLE/IMAGE_TOO_LARGE/IMAGE_PIXELS_EXCEEDED/IMAGE_UNSUPPORTED/IMAGE_CORRUPT, 사진 누락은 IMAGE_REQUIRED.

## 8. 로컬 Mock 호출 예

```powershell
$env:APP_ENV='test'
$env:COOKING_ENGINE='graph'  # 개발 Mock 비교 시 'mock'
.venv/Scripts/python.exe -m pytest -q agent/tests/test_cooking_contract.py
```

```python
from uuid import uuid4
from agent.entrypoints import start_cooking_session, handle_cooking_event
from agent.tests.fixtures.ready_plans.factory import build_test_case  # 개발 시험 전용
case = build_test_case('F1')  # 실제 Planning을 실행한 TEST_FIXTURE
proposal = start_cooking_session(case, allow_test_fixture=True)
state = proposal['proposed_state']  # 예시에서만 직접 적용. 운영은 Backend 검증/트랜잭션 필수
task = state['tasks'][0]
event = {'event_id':str(uuid4()), 'session_id':case['session_id'], 'type':'task_started',
         'plan_version':state['plan_version'], 'task_id':task['task_id'],
         'task_revision':task['task_revision'], 'payload':{}}
proposal = handle_cooking_event({**case,'plan_version':state['plan_version'],
    'state':state,'event':event}, allow_test_fixture=True)
# COMPLETE_STEP은 최신 task_revision과 payload={'user_confirmed':True}로 호출한다.
```

COOKING_ENGINE 기본값은 graph(LangGraph 유한 그래프, checkpointer 없음)이고 그 외 값은 COOKING_ENGINE_NOT_IMPLEMENTED다. mock은 local/dev/development/test에서만 허용한다. test READY는 이 환경에 더해 서버 인자 allow_test_fixture=True가 필요하다. 일반 사용자 body에서 두 서버 flag를 받지 않는다. [Mock 실제 결과 예시](../evidence/cooking/contract-examples.json), [READY 부족 분석](../agent/ready-data-gap.md).

## 9. Backend·Flutter 남은 변경 요청

기존 Session/C0 Task/Job result와 이벤트 schema는 새 상세 상태·가전·체크·DAG/병행·이력 모델을 아직 보존하지 못한다. 공통 계약/OpenAPI·상세 저장/조회·Agent 버전·Worker 또는 동기 이벤트 호출 선택·CAS/receipt/outbox·start/finish/event 실행 게이트·Flutter 복수 active 작업/승인/확인 UI를 함께 연결해야 한다. 기존 plan_version은 전역 낙관적 버전, task_revision은 작업 판단 버전이며 새 plan_id는 기존 Planning Job 저장 참조로 매핑한다.

PR #35의 Fixture 미리보기와 Recognition #41/#43은 이미 반영됐으므로 중복 구현하지 않는다. live 상세 Planning 저장·실제 레시피 허용·Cooking 정책 검수·사용자 소유 자원·동시 트랜잭션/프로세스 재시작 복원은 후속 통합 범위다. Backend 공통 코드·인증·운영 모듈·Docker/CI는 이번 작업에서 변경하지 않는다. 가전 상태 조회는 향후 Adapter, 설정 전송은 Mock, 원격 시작은 미지원이다.

## 10. v1.7 변경

Gemini 관찰 프롬프트만 보강했다(정상 김·기포를 품질 문제로 보지 않음, 갈변과 탄 흔적 구분, 항목별 근거). 입력·출력 스키마, 판단 규칙, 오류 코드, 재시도는 바뀌지 않아 Backend 변경이 필요 없다. 최종 Backend·Frontend 연동 범위와 실제 코드 대조 결과는 [agent-backend-handoff](agent-backend-handoff.md).

## 11. 자동 생성 계획의 조리 실행 (2026-12-10, feat/agent-service-integration)

검수된 `recipe.cooking`(cooking-policy/v1)이 없는 레시피도, 계획이 코드 검증을 통과한 자동 생성 READY 계획이면 Cooking을 시작할 수 있다. 사람이 검수한 것으로 바꾸지 않는다.

- 입력 조건: `plan.recipe_analysis[]`에 `kind=autogenerated-plan/v1`이 정확히 하나, `statically_validated=true`, `human_reviewed=false`, `cooking_handoff.contract_version=generated-cooking-policy/v1`, `status=ADAPTER_REQUIRED`, `safety_rules_version`이 현재 `agent/planning/safety_rules.json`과 같음. 하나라도 어기면 `GENERATED_POLICY_INVALID / UNVALIDATED / RULES_CHANGED`로 거절한다. READY·live·execution_ready 조건(§2)은 그대로다.
- 정책 재구성: handoff 값을 그대로 믿지 않고 작업마다 다시 만든다. `SAFETY` 작업은 `SAFETY_REQUIRED`, 나머지는 `USER_CONFIRMATION`(`STEP_OBSERVED`). 중심온도 작업(`…:safety-core-temperature`)은 반드시 `CORE_MEASUREMENT_REQUIRED`이고 요구 조건이 `recipe_analysis.tasks[task_id].safety_requirements`와 같아야 하며, 고정 기준(75℃·60초) 미만이면 `GENERATED_SAFETY_RULE_INVALID`. 어긋나면 `GENERATED_POLICY_MISMATCH`, 정책 누락은 `COOKING_POLICY_MISSING`. 생성된 관찰 후보는 `vision_checkpoint`로 쓰지 않는다.
- `TaskPolicy` 신규 필드: `origin`(`REVIEWED` 기본 / `GENERATED`), `safety_requirements[]`(`kind=CORE_TEMPERATURE, minimum_c, hold_sec`). 검수 정책은 기존 `policy_hash`가 그대로 유지된다(신규 필드는 기본값이면 해시에서 빠짐).
- 측정 확인: `check_confirmed`의 `payload.measurement = {temperature_c, held_sec, method: "FOOD_THERMOMETER"}`. 중심온도 확인은 측정값이 없으면 `SAFETY_MEASUREMENT_REQUIRED`, 기준 미달이면 `SAFETY_MEASUREMENT_UNMET`(상태 변화 없음, 계속 가열 후 재측정)이다. 측정이 정의되지 않은 확인에 측정값을 보내면 `MEASUREMENT_NOT_EXPECTED`. 통과한 측정값은 `TaskCheck.measurement`에 그대로 남고, 스냅샷 검증은 완료된 중심온도 작업에 기준을 만족하는 측정 기록이 없으면 `STATE_SAFETY_MEASUREMENT_MISSING`으로 거절한다. 사진·버튼 탭은 측정을 대신하지 않는다.
- 다중 메뉴 계획은 `parallel_cooking.capacities`를 `context.capacities`로 넘겨야 시작된다(빈 값이면 `PLAN_STRUCTURE_INVALID`).

### 11.1 Backend 세션 연결 (기능 플래그 `AGENT_COOKING_ENABLED=1`, 기본 꺼짐)

- 상세 계획 Job(Worker)이 READY 결과에 대해 Agent 시작을 저장 없이 미리 실행해 보고, 받아들여지면 `planning_result.start_allowed=true`. 그때 세션은 `plan_failed`(조회 전용) 대신 `state=ready`, `cooking_engine="agent"`, `tasks[]`(Agent 작업 ID·`label`=작업 지시문)로 저장된다. 플래그가 꺼져 있거나 LIMITED/BLOCKED면 기존처럼 조회 전용이다.
- `POST /v1/sessions/{id}/start`: Agent 세션 시작 후, 시작할 수 있는 첫 단계를 시작한다.
- `POST /v1/sessions/{id}/events` `type=task_completed`: 현재 단계의 필수 확인을 처리하고 완료한 뒤 다음 단계를 시작한다. 확인 방식은 `cooking.current_actions[].required_confirmations[].requires`로 알려준다.
  - `TAP`: 완료 버튼이 곧 사용자 확인이다.
  - `SAFETY_CONFIRMATION`: 요청에 `safety_confirmed: true`가 있어야 한다. 없으면 422 `SAFETY_CONFIRMATION_REQUIRED`.
  - `MEASUREMENT`: 요청에 `measurement: {temperature_c, held_sec}`가 있어야 한다. 없으면 422 `SAFETY_MEASUREMENT_REQUIRED`, 기준 미달이면 422 `SAFETY_MEASUREMENT_UNMET`이며 아무것도 저장하지 않는다.
- 병행 가능한 단계도 한 번에 하나씩 시작한다(의존성·자원 검사는 Agent가 유지). Agent 상태 버전(`_cooking.state.plan_version`)은 클라이언트가 쓰는 세션 `plan_version`과 따로 센다. Agent 제안은 Agent 버전과 작업 revision을 비교한 뒤에만 저장한다.
- `finish`는 Agent 상태가 `finished`일 때만 받는다. 이 세션에서 사진 업로드는 `PHOTO_CHECK_UNAVAILABLE`, 사진 결과 이벤트는 `EVENT_NOT_SUPPORTED`로 막아 둔다(후속 연결 대상).
- 응답 `Session`에 `cooking_engine`, `cooking`(`agent-cooking-view/v1`: `session_status`, `current_actions[]`, `upcoming_steps[]`, `completed_steps[]`, `notices[]`)이 추가됐다. 기존 필드는 바뀌지 않았다. `planning_result.start_allowed`는 `false` 고정에서 bool로 바뀌었다.

### 11.2 Streamlit 영향 (수정하지 않음, 기록만)

- `agent/cooking`의 공개 진입점(`start_cooking_session`, `handle_cooking_event`) 시그니처는 그대로다. Streamlit Cooking 탭의 "기존 Planning 결과" 입력은 자동 생성 READY 계획에서 이제 `COOKING_POLICY_MISSING` 대신 시작된다.
- 중심온도 단계는 `check_confirmed`에 `measurement`가 있어야 완료된다. Cooking 예외 범위인 `playground/cooking_panel.py`의 필수 확인 버튼 옆에 중심온도·유지 시간 입력을 추가했다. 공용 Streamlit 메인 화면과 Recognition·Planning 화면은 바꾸지 않았다.
- Recognition·Planning 진입점(`run_menu_recognition_detailed`, `run_ingredient_recognition`, `run_selected_menu_planning`)은 바꾸지 않았다.
