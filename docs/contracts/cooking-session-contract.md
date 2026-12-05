# Cooking 상태·이벤트·변경안 계약 v1

기준: main a8b08eb 이후 Cooking PR 1, PR 2(진행 엔진·LangGraph)에서 갱신. Agent 담당 안지성 / Backend 김민 협의. **새 Agent 내부 계약이며 기존 Backend 공통 모델·Worker·운영 AGENT_MODULE은 변경하지 않았다.** Agent는 제안만 반환한다. Backend가 인증·최신성·안전·트랜잭션을 검증하고 저장해야 확정된다. P0 1단계(진행 엔진)는 외부 AI/API 호출0이다.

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
| check_requested / check_cancelled / check_confirmed | 선택적 Vision 자리/선택 취소/필수 사용자·안전 확인(check_id,user_confirmed) |
| abort | 조리 중단. 현재 전역 plan_version 일치 필요 |

진행에 영향을 주는 변경은 task_revision을 증가시킨다. 선택적 체크 자리/안내는 작업 판단 버전을 바꾸지 않는다. 세션 변경안은 plan_version+1을 제안한다. 오래된 **작업 revision**은 거부한다. 다른 병행 작업 때문에 전역 버전만 달라진 정상 이벤트는 task_revision이 같으면 현재 스냅샷에서 다시 계산할 수 있다. 미래 버전은 거부한다.

현재 Backend sessions.event는 전역 버전 일치/단일 active 작업을 가정한다. 병행 지원 시 해당 경계를 확장해야 하며 이미 구현됐다고 주장하지 않는다. Agent 응답을 반영할 때 expected_plan_version과 expected_task_revisions를 CAS로 검사하고, 충돌하면 최신 상태를 읽어 원래 이벤트를 재계산한다. 오래된 변경안을 그대로 덮어쓰면 안 된다.

## 4. 반환과 적용

| 필드 | 의미 |
| --- | --- |
| schema_version / engine / data_origin | cooking-session/v1, graph(기본, PR 2 LangGraph) 또는 mock(개발 전용, 같은 순수 규칙), LIVE/TEST_FIXTURE |
| expected_plan_version / expected_task_revisions | 계산에 사용한 확정 버전, 변경 전 작업 revision |
| event_result | ACCEPTED/REJECTED/DUPLICATE, event_id/code/message. ACCEPTED도 아직 미확정 제안 |
| proposed_state / proposed_changes | CookingState 전체 후보와 변경 요약. 아직 DB 상태 아님 |
| proposed_commands | APPLY_SETTINGS, transport=MOCK, remote_start=false. Agent는 실제/Mock 전송을 호출하지 않음 |
| receipt | 수락 이벤트의 ID/hash/적용 예정 버전. Backend가 상태·명령 outbox와 원자 저장 |
| current_actions / upcoming_steps | 전체 active 작업, DAG상 다음 작업과 blocked_by/can_start. Stage 전체 장벽을 추가하지 않음 |
| pending_approvals / completed_steps | 승인 대상 최종 설정 및 완료 작업 ID |
| notices / next_expected_events | 사용자 안내와 다음 이벤트 힌트 |
| external_api_calls | 진행 엔진은 항상0 |
| execution_trace | Graph 노드명·소요 ms·변경 필드·노드별 외부 호출0. 운영 상태 아님 |

REJECTED/DUPLICATE는 새 상태·변경·명령·receipt가 없다. duplicate 여부는 Backend가 owner+세션+event_id로 조회한 receipt를 전달할 때만 알 수 있다. 같은 ID/다른 내용은 EVENT_ID_CONFLICT. Backend는 **거부 응답도 포함해** 전체 이벤트 멱등 응답을 저장·반환해야 한다. Agent의 인메모리 예시를 운영 멱등성 보장으로 대신하지 않는다.

Backend 적용 순서: 소유권·세션/계획·원문/정책 스냅샷 조회 → 기존 event receipt 있으면 저장 응답 반환 → Agent 호출 → 최신 버전/DAG/안전/소유 기기 재검사 → 상태·작업 이력·receipt·명령 outbox를 한 트랜잭션으로 확정 → command_id로 멱등 Mock 전송 → 전송 결과 이벤트 반영. 승인 이벤트 중복 시 명령을 다시 만들거나 전송하지 않는다. Job/프로세스 장애 후 outbox/lease 복구는 Backend 연동 테스트 대상이다.

## 5. 가전·시간·안전

승인→설정 요청→Backend의 settings_applied 확인→task_started→사용자가 직접 시작→appliance_started 확인으로 started_at을 서버 시각에 기록한다. 승인만으로 시작 시간을 만들지 않는다. 설정 준비 중 가전 슬롯을 예약해 다른 작업이 설정을 덮어쓰지 못하게 한다. 가전 종료/타이머만으로 음식 완료를 확정하지 않고 사용자 완료·검수 안전시간·필수 확인을 함께 검사한다. 거절 시 검수된 안내가 있으면 표시하되 임의 설정/안전하지 않은 대안으로 진행하지 않는다.

Clock Protocol.now()를 서버 의존성으로 주입한다. 클라이언트 occurred_at·타이머는 최소시간을 앞당기지 못한다. 계획 duration/DAG/Stage/권장 시간표는 수정하지 않는다. 완료 상태에는 작업 시작/완료·실제 경과 계산 근거, 승인/설정/실제 시작·사용자/안전 확인이 남는다. 세션 종료는 finished/ALL_REQUIRED_TASKS_CONFIRMED 또는 cancelled/USER_ABORT다. 중단해도 가전이 꺼졌다고 주장하지 않는다.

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

정책: extension은 조리를 늘리는 방향만 표현한다. 완료 판정은 여전히 원래 min_elapsed_sec(서버 시각)과 필수 확인을 검사하므로 extension으로 안전 최소 시간을 앞당기거나 줄일 수 없다. Backend는 extension을 작업 이력으로 저장하고 계획 스냅샷을 수정하지 않는다. 판단 로직(언제 제안하는지)은 P0 2단계 Vision 체크에서 추가한다.

## 7. P0 2단계 연결 자리

TaskCheck: check_id/task_id/task_revision/check_type/check_status/image_ref/observation/confirmed_at/code/instruction. OPTIONAL_VISION, USER_CONFIRMATION, SAFETY_REQUIRED를 구분한다. P0 1단계 observation은 null만 허용한다. check_requested는 CHECK_NOT_AVAILABLE이며 선택적 체크는 취소/미요청이어도 일반 완료를 막지 않는다. 필수 사용자·안전 확인은 명시적 check_confirmed가 필요하고 취소로 우회할 수 없다. 사진으로 내부 온도/미생물 안전/완전 익힘을 확정하지 않는다. 2단계에서 인증된 image_ref 접근·관찰 규칙·재촬영·요청 시점 revision 검증을 추가한다.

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
