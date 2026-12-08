# Cooking 개선 결과 보고

기준: `main` `4aa63f8` 위의 `feat/agent-cooking-improvement`. 이전 기록은 [Cooking P0 개발 기록](cooking-report.md)이다. 이 문서는 이번 작업에서 **직접 실행한 결과만** 적는다. 이전 보고서에만 있는 결과는 "기존 기록"으로 따로 표시한다.

## 1. 기존 구현 상태 (TASK 1)

- 진입점: `agent/entrypoints.py`의 `start_cooking_session`·`handle_cooking_event` → `agent/cooking/service.py` `invoke` → `agent/cooking/graph.py` LangGraph(`load_context → validate_plan → validate_event → 이벤트별 분기 → compute_actions → validate_proposal → build_response`). `COOKING_ENGINE` 기본값은 `graph`, `mock`은 테스트 환경만 허용.
- 이벤트(`schemas.py` `EventType`): `task_started`, `task_completed`, `view_previous`, `appliance_approved`, `appliance_rejected`, `appliance_started`, `appliance_status`, `timer_elapsed`, `check_requested`, `check_cancelled`, `check_confirmed`, `abort`.
- READY fixture: `agent/tests/fixtures/ready_plans/factory.py` F1~F8(실제 `run_plan_detailed` 실행, `TEST_FIXTURE` 출처).

| 기능 | 상태 |
|---|---|
| READY 계획 시작·LIMITED/BLOCKED 차단·단계 진행·병행·가전 승인(Mock)·안전 최소 시간·중복 이벤트·완료 | 구현됨, fixture로 재검증(아래 2절) |
| 음성 자유 질문(텍스트) | **미구현**: 자유 질문 이벤트 없음 |
| 사용자가 원하는 시점의 사진 분석 | **제한**: 계획 정책에 `vision_checkpoint`가 있는 단계만 분석, 없으면 `CHECK_NOT_AVAILABLE` |

### 담당 파일

수정 가능: `backend/agent/cooking/**`, `backend/agent/tests/test_cooking_*.py`, Cooking 전용 fixture, `backend/playground/cooking_*.py`, `docs/agent/cooking-*.md`, `docs/evidence/cooking_checks/`.
읽기·호출만: `backend/agent/entrypoints.py`, `backend/agent/planning/**`(Cooking 엔진이 `agent.planning.scheduler.compatible`을 가져다 씀), `backend/agent/recognition/**`, `docs/contracts/**`, `backend/playground/main.py`.

## 2. READY 계획과 조리 진행 (TASK 2, Fixture)

실행: 로컬 `.venv`(Python 3.12), 외부 API 호출 0회. 모두 **Fixture 결과**이며 실제 Planning 결과는 아직 미검증이다.

| 검증 항목 | 입력 | 기대 결과 | 실제 결과 | 판정 |
|---|---|---|---|---|
| READY 수신·시작 | F1~F6 | 세션 시작, 원본 계획 변경 없음 | 6개 모두 시작, 계획 불변 | PASS |
| LIMITED·BLOCKED 차단 | F7(LIMITED)·F8(BLOCKED) | `PLAN_NOT_READY`, 그래프가 `reject_request`로 끝남 | 기대와 같음 | PASS |
| 계획 ID·버전 | 변조된 DAG·정책 버전, 오래된 revision | 거부 | `test_forged_dag_and_policy_version_are_rejected`, `test_stale_revision_and_changed_duplicate_are_rejected` 통과 | PASS |
| 선행 작업 | F3 시작 직후 | 선행이 남은 단계는 `can_start=false`, `DEPENDENCY_UNMET` | 기대와 같음 | PASS |
| 현재·다음 작업 안내 | F3 첫 단계 시작 | `current_actions` 1개, `upcoming_steps`에 남은 3개와 차단 사유 | 기대와 같음 | PASS |
| 복수 요리 병행 | F3(두 레시피)·F4(오븐+전자레인지) | 동시에 진행 중인 작업 최대 2개 | 2개 | PASS |
| 가전·도구 충돌 | 같은 자원을 쓰는 두 작업 | 다른 작업이 진행되지 않음 | `test_active_resource_collision_does_not_advance_other_task` 통과 | PASS |
| 경과 시간 | 시작 후 시계 이동 | 서버 시각 기준 경과 | `elapsed_sec`가 서버 시각으로 계산됨. 단 **이벤트가 올 때만 갱신**(아래 한계) | PASS(한계 있음) |
| 조리 종료 | F1~F6 끝까지 진행 | `finished`, `ALL_REQUIRED_TASKS_CONFIRMED`, Mock 명령 각 1회 전달 | 기대와 같음 | PASS |

회귀: 백엔드 전체 `627 passed, 1 skipped`(개발 토큰 두 개를 임시 환경 변수로 넣고 실행, `.env` 미변경).

### 개선 사항

| 입력 | 기대 결과 | 실제 결과(개선 전) | 조치 |
|---|---|---|---|
| 조리 시작, 일반 이벤트 처리 | 사용자에게 보여줄 안내 문장 | `처리 결과 코드: SESSION_STARTED`, `처리 결과 코드: EVENT_ACCEPTED`처럼 코드가 그대로 노출 | `engine.py` `code_message`에 두 문장 추가. F1~F6 시작·종료 응답에 코드 그대로인 문장이 없는지 확인하는 단언을 테스트에 추가(수정 전 6개 실패 → 수정 후 통과) |

`docs/evidence/cooking/contract-examples.json`은 과거 실행 기록이라 그대로 두었다(위 두 메시지는 예전 문장으로 남아 있다).

### 남은 한계 (다음 TASK로 넘김)

- `elapsed_sec`는 이벤트 처리 시점에만 계산된다. "얼마나 지났어?"처럼 상태를 바꾸지 않는 조회가 지금은 없어서 TASK 3에서 다룬다.
- `next_expected_events`는 가전이 없는 단계에서도 가전 이벤트를 나열한다(동작 영향 없음, 화면 표시 시 주의).
