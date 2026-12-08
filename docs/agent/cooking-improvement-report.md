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

## 3. 음성 상호작용 (TASK 3, Fixture)

실행: FakeProvider·NoProvider만 사용, 실제 Gemini 호출 0회. 모두 **Fixture 결과**이며 **실제 Gemini 자유 질문 답변은 미검증**이다(실호출 승인 전).

### 설계

- 진입: `agent/cooking/dialogue.py` `answer_question(data, *, clock=None, allow_test_fixture=False, provider=None)`. **읽기 전용 함수**로, 받은 상태·계획을 바꾸지 않고 응답의 `state_changed`는 스키마상 `False`로 고정된다.
- 상태 변경은 하지 않고 `suggested_event`로 **제안만** 한다(`task_completed`는 `requires_user_confirmation: true`, `check_requested`는 `requires_image: true`). 실제 변경은 Backend가 사용자 확인 후 `handle_cooking_event`로 보낸다.
- 처리 순서: 세션 종료 여부 → **안전 단어**(화재·연기·가스·화상·상처, LLM 없이 고정 안내) → **고정 의도**(현재 단계, 다음 단계, 다시 설명, 경과, 남은 시간, 사진 요청, 완료; 현재 스냅샷으로 규칙 답변) → **자유 질문**(현재 단계 정보를 근거로 Gemini 1회, 공용 `agent.recognition.vision.generate_structured` 사용, `external_api_calls=1`).
- 검증 재사용: 답하기 전에 `validate_plan`·`validate_state`를 그대로 통과해야 하며, 변조된 상태는 `REJECTED`. 경과·남은 시간은 **서버 시각**(`server_now`)으로 계산해 TASK 2의 "이벤트가 올 때만 갱신" 한계를 조회 쪽에서 보완한다.
- LLM 실패 대비: 일시 오류 → `DIALOGUE_TEMPORARY_ERROR`, `retryable=true`; 설정·응답 오류 → `DIALOGUE_UNAVAILABLE`. 둘 다 `ACCEPTED`로 안전한 안내 문장을 돌려준다.
- 병행 작업: 진행 중 작업이 2개면 `task_id`(화면 선택)로 대상을 고르고, 선택이 없으면 완료·사진 요청은 제안 없이 "화면에서 골라 주세요"로 답한다.
- Playground: `backend/playground/cooking_panel.py` `render_question`으로 텍스트 질문 입력(STT 대체). `test_cooking_playground.py::test_question_box_answers_without_changing_state`로 상태 불변 확인.

### 결과

| 검증 항목 | 입력 | 기대 결과 | 실제 결과 | 판정 |
|---|---|---|---|---|
| 지침 질문 분류 | 지침 표 질문 11개 + 화력 자유 질문 변형 1개(총 12개, `GUIDE_QUESTIONS`) | 각 의도로 분류 | 기대와 같음(테스트 통과) | PASS |
| 표현 변형·함정 | "지금 뭘 해야 돼?", "몇 분 됐어?", "언제까지 끓여?", "한 번 더 말해 줘", "끝났어", "사진 찍어 줘", "불이 났어", "손가락을 베였어", "가스 냄새가 나", "불이 너무 센 것 같아", "불 꺼도 돼?", "양파 더 넣어도 돼?" | 각 의도(함정 3개는 `FREE_QUESTION`) | 기대와 같음(테스트 통과) | PASS |
| 규칙 답변 | F3 첫 단계 65초 진행 | 현재 단계 문장 포함, "1분 5초", LLM 0회 | 기대와 같음(테스트 통과) | PASS |
| 안전 우선 | "연기가 너무 많이 나는데 다 했어", "가스 냄새가 나" | `SAFETY`, 119 안내, 제안 없음, LLM 0회 | 기대와 같음(테스트 통과) | PASS |
| 완료 제안 | "다 했어" | 현재 revision의 `task_completed` 제안, 상태는 `active` 유지 | 기대와 같음(테스트 통과) | PASS |
| 안전 최소 시간 | F5 대기 단계 "다 했어" | 30초 경과 후에도 필수 확인 전에는 제안 없음, 확인 후 제안 | 기대와 같음(테스트 통과) | PASS |
| 자유 질문 | "채 써는 게 뭐야?"(FakeProvider) | 현재 단계 근거 전달, 호출 1회 | 기대와 같음(테스트 통과) | PASS |
| LLM 실패 | 일시·영구 오류 | 안전한 대체 답변, 재시도 여부 구분 | 기대와 같음(테스트 통과) | PASS |
| 병행 작업 | F3 진행 중 2개 | 선택 없으면 제안 없음, 선택 시 해당 작업 제안 | 기대와 같음(테스트 통과) | PASS |
| 변조·종료·빈 질문 | 변조 `plan_hash`, 종료 세션, 빈 문자열 | `REJECTED`, `SESSION_ENDED`, `CookingContractError` | 기대와 같음(테스트 통과) | PASS |

회귀: `test_cooking_dialogue.py` 58 passed·3 xfailed(키워드 한계, strict), Playground 질문 테스트 통과, 백엔드 전체 726 passed·1 skipped·3 xfailed(2026-12-08, 실제 Gemini 호출 0회).

### 개선 사항 (리뷰 반영)

- 불길·가스 냄새·연기·부상에 각각 고정 안내를 제공하고, 기름 튐도 구분한다. 안전 문구의 공식 지침 대조는 미검증(unverified)이다.
- 선택한 단계가 진행 중인 목록에서 사라지면 화면에서 다시 선택하도록 안내한다.
- 완료 제안은 실제 시작, 최소 시간, 필수 확인, 필요한 가전 종료 보고를 충족한 뒤 표시한다.
- 가전 설정 실패·승인 거절 시 해당 정책의 수동 대안을 표시한다. 대안이 없으면 재계획이나 중단을 안내한다.
- 자유 질문의 외부 호출 횟수는 요청 전 설정 오류에서 0회, HTTP 요청 후 오류에서 1회로 기록한다.
- Playground는 답변과 제안을 같은 세션·계획 버전·선택 단계에서만 표시한다.

### 남은 한계

- **키워드 분류 한계**(코드 미수정, 테스트에 `xfail(strict=True)`로 고정):
  - "다음부터 덜 짜게 하려면?" → 기대 `FREE_QUESTION` → 실제 `NEXT_STEP`('다음' 키워드) → 한계.
  - "연기 나기 전까지 볶으면 돼?" → 기대 `FREE_QUESTION` → 실제 `SAFETY`('연기' 키워드, 안전 쪽 과잉 반응) → 한계(허용 가능).
  - "타이머 남은 시간 알려 줘" → 기대 `REMAINING` → 실제 `FREE_QUESTION`('남은'은 키워드 아님, '남았'만 있음) → 한계(LLM 호출 1회 낭비).
  - 이 밖에도 공백 제거 후 부분 문자열 매칭이라 부정문·다른 맥락의 같은 단어를 구분하지 못한다.
- **실제 Gemini 자유 질문 답변 미검증**(실호출 승인 전). 답변 품질·지연·비용은 미확인.
- **Backend/Flutter 연결 미완료**: `agent/entrypoints.py`는 LangGraph 담당자 소유라 수정하지 않았다. 요청 초안: `answer_cooking_question(data, *, clock=None, allow_test_fixture=False)` 함수를 추가해 `agent.cooking.dialogue.answer_question`에 그대로 위임.

## 4. 사용자 요청 사진 분석 (TASK 4, Fixture·Mock)

### 설계

- **기본값은 꺼짐.** 공개 계약 `docs/contracts/cooking-session-contract.md` §7.2(체크 지점 없는 단계 = `CHECK_NOT_AVAILABLE`, 호출 0)와 Backend CAS 재적용 규칙이 일반 사진을 다루기 전까지, 일반 경로는 `COOKING_GENERIC_PHOTO=1`이고 `APP_ENV`가 local·test일 때만 동작한다(dev 서버는 `APP_ENV=dev`라 제외)(`check_flow.generic_photo_enabled`). 꺼져 있으면 공개 경로는 기존과 같다(`photo_check_available`도 기존 식, 테스트 `test_generic_photo_stays_off_without_local_flag`).
- 실제 시작 시각이 있는 진행 중 작업에서 `optional_vision=true`이고 `vision_checkpoint`가 없으면 일반 사진 분석을 사용한다. 병행 중에는 이벤트의 작업 ID로 대상을 고른다.
- 작업 이름·설명·유형과 확인 문구를 관찰 자료로 넘긴다. 사진 품질과 대상 일치 여부를 먼저 확인하고, 단계의 시각적 기준을 확인할 수 있을 때만 보이는 진행 상태를 안내한다. 내부 익힘·온도·식품 안전은 사용자가 직접 확인한다.
- 일반 결과는 기존 응답의 `notices`와 결과 메시지로 전달한다. `check_result`는 `null`이며 작업 확인 기록이나 연장 기록은 생성하지 않는다. 작업 revision은 응답의 적용 전제에 포함되며 일반 결과를 `check_confirmed`로 적용할 수 없다.
- 기존 이벤트·응답 스키마, Gemini 관찰 JSON 형태, 검수된 체크 지점의 구조화된 결과와 안내 문구를 유지한다. 완료에는 기존의 사용자 완료 확인과 해당 작업의 필수 확인·안전 최소 시간·가전 종료 조건을 적용한다.

### 결과

| 입력 | 기대 결과 | 실제 결과 | 판정 |
|---|---|---|---|
| 시작한 F1 준비 단계의 사진(Mock, Graph·Mock 엔진) | 일반 안내, 작업 상태 및 revision 보존 | 기대와 같음(테스트 통과) | PASS |
| 기대 상태·미달·과조리 신호, 흐림·다른 음식·불확실(Mock) | 외관 안내, 필요 시 재촬영 또는 직접 확인. 시간 연장·완료 제안 없음 | 기대와 같음(테스트 통과) | PASS |
| F5의 안전 최소 시간 전 또는 필수 안전 확인 대기 중인 사진 | 안전 안내, 일반 사진으로 기존 안전 조건을 충족할 수 없음 | 기대와 같음(테스트 통과) | PASS |
| 시작 전·완료 후·가전 실제 시작 확인 전, 이미지 누락, 오래된 revision, 중복 이벤트 | 분석 전 처리, Provider 호출 0회 | 기대와 같음(테스트 통과) | PASS |
| 병행 중인 F3 작업을 고른 사진 요청 | 이벤트로 지정한 작업의 설명으로 분석 | 기대와 같음(테스트 통과) | PASS |
| F6 준비 단계의 불확실 결과 및 필수 확인 | 사진으로 완료 처리 불가, 필수 확인을 직접 마친 후 일반 완료 가능 | 기대와 같음(테스트 통과) | PASS |
| Fake Gemini 응답과 Playground 샘플 업로드 | 관찰 지침·응답 스키마 확인, 화면에 일반 안내 표시, 사진 완료·연장 버튼 없음 | 기대와 같음(테스트 통과) | PASS |

회귀: `test_cooking_vision.py` 54 passed(플래그 켬, 꺼짐 확인 1건 포함), `test_cooking_gemini_vision.py` 20 passed(가짜 클라이언트), `test_cooking_contract.py` 25 passed, `test_cooking_playground.py` 13 passed, 백엔드 전체 726 passed·1 skipped·3 xfailed(2026-12-08). 실제 조리 사진의 실 Gemini 분석은 미검증이다.

### 공통 영역 요구사항

- **공개 계약 반영 후 플래그 제거**. 계약 §7.2·§7.3 갱신, Backend가 저장 충돌 시 Gemini를 다시 부르지 않도록 일반 결과를 재적용하는 방법(CAS 재호출 방지), Flutter의 `check_result=null` 일반 안내 표시가 합의되면 플래그를 지운다.
- **구조화 결과의 출처**. 일반 결과를 구조화하여 저장하거나 재적용하려면 공통 계약·Backend 담당자가 일반 작업을 뜻하는 새 `checkpoint_source` 값을 추가할지 결정해야 한다. 승인 후 이벤트·응답 스키마와 소비처를 함께 검토한다. 현재 일반 안내는 작업별 사진 이력이나 연속 재촬영 횟수로 저장되지 않는다.
- **`optional_vision` 의미**. 정책·계약 담당자가 검수된 지점과 일반 분석에 적용되는 사진 분석 비활성화 의미를 확인해야 한다. 현재 `false`이면 `CHECK_NOT_AVAILABLE`이다.
- **가전 수동 시작 대기**. 가전을 실제로 시작하기 전에도 사진이 필요하다면 계약 담당자가 `started_at` 전제와 경과 시간 규칙을 정의해야 한다. 현재는 실제 시작 확인 후 분석할 수 있다.
