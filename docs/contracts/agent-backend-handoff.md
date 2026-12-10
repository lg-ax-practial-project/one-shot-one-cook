# Agent → Backend·Frontend 최종 통합 계약 (v1.7)

기준: main dc4993e(PR #66) 이후 feat/agent-final-integration, 2026-12-07. Agent 담당 안지성 → Backend 김민, Frontend 담당. 이 문서는 **Agent가 제공하는 실제 함수와 Backend·Frontend가 연결해야 할 범위**를 한 곳에 모은 것이다. 세부 필드는 아래 개별 계약이 기준이며 이 문서와 다르면 소스·JSON Schema를 우선한다. Backend 소유 코드·운영 AGENT_MODULE·Docker·CI는 변경하지 않았다.

- 상세 계약: [Planning](planning-backend-integration.md) · [Recognition](ingredient-recognition-contract.md) · [Cooking·사진 확인](cooking-session-contract.md) · [참고 영상](reference-video-contract.md) · [영상 Backend 요약](../agent/reference-video-backend-handoff.md) · [READY 부족 조건](../agent/ready-data-gap.md)
- 검증 기록: [통합 보고](../agent/agent-integration-report.md)

표기: **[코드 확인]** 은 이번에 실제 파일을 읽어 확인한 사실, **[추정]** 은 코드에서 직접 확인하지 못한 판단이다.

## 1. 현재 Backend 연결 상태 [코드 확인]

| 항목 | 실제 코드 | 현재 동작 |
| --- | --- | --- |
| 모듈 선택 | `backend/app/core/config.py:8` `AGENT = os.getenv("AGENT_MODULE", "app.services.fixture_agent")`, `compose.yaml:8` 기본값 동일, `compose.ec2.yaml`에 AGENT_MODULE 없음 | 운영·개발 모두 Fixture Agent |
| Worker 호출 | `backend/app/workers/jobs.py` `process()` | menu_recognition → `agent.run_menu_recognition` 또는 재료 사진이면 `recognize_ingredients`(Agent R1 실제 연결), plan → `agent.run_plan` → C0 `PlanOutput`, photo → `agent.run_photo_check`/`resume_photo_check` → `PhotoOutput` |
| 재료 사진 인식 | `jobs.recognize_ingredients` → `agent.entrypoints.run_ingredient_recognition` | `RECOGNITION_VISION_PROVIDER` 환경변수가 있으면 실제 Agent 사용. compose.ec2에 openai/gpt-4.1-mini 설정 |
| Planning 미리보기 | `app/services/planning_preview.py` → `run_plan_detailed(data, data_mode="fixture")` | SAMPLE_RECIPE_ID 한 건만 Fixture 상세 미리보기(LIMITED/BLOCKED) |
| Cooking 이벤트 | `app/api/main.py` `/v1/sessions/{id}/events` → `sessions.event` | Backend 자체 상태 기계. Agent `handle_cooking_event`를 호출하지 않음 |
| 조리 중 사진 | `/v1/sessions/{id}/photos` → Celery photo Job → `run_photo_check` | Fixture 응답(scenario는 파일명 접두사). Agent Cooking Vision 미연결 |
| 참고 영상 | 관련 API·Job type 없음 | 미연결 |
| 이미지 | `backend/Dockerfile`이 `agent/`를 COPY, `requirements.txt`만 설치 | `requirements-agent.txt`의 langgraph/openai/tavily-python/python-dotenv 미설치 |

## 2. 확인된 계약 충돌과 권장 수정 [코드 확인]

| # | 위치 | 충돌 | 권장 |
| --- | --- | --- | --- |
| C1 | `agent/entrypoints.py:8`, `app/workers/jobs.py` | `AGENT_MODULE=agent.entrypoints`로 바꾸면 사진·메뉴는 Fixture 함수를 재수출하므로 동작은 같지만, `run_plan`은 `PlanningContractNotSupported`(entrypoints.py:55)로 항상 실패 → plan Job이 `AGENT_CONTRACT_ERROR` | 모듈 전환 금지 유지. Planning은 `run_plan_detailed` + planning-3.0 저장 계약을 먼저 추가 |
| C2 | `app/schemas/contracts.py` `PhotoOutput`(judgement NORMAL/UNKNOWN, next_action 5종) ↔ `agent/cooking/check_schemas.py` `CookingCheckResult`(assessment 6종, recommended_action, extension_proposal, check_id, task_revision) | 필드·값 체계가 다르고 PhotoOutput은 과조리·연장·재촬영 이유·STALE 개념이 없음 | 사진 확인을 `handle_cooking_event(check_requested)`로 연결하고 응답 `check_result`를 저장. PhotoOutput으로 평탄화하지 않음(§4) |
| C3 | `sessions.event`(전역 plan_version 일치·단일 active 작업 가정) ↔ Agent 이벤트(작업별 task_revision CAS, 병행 작업) | 병행 작업·작업 단위 CAS를 표현하지 못함 | Session에 Agent `CookingState` 스냅샷과 `expected_task_revisions` CAS 저장(§3) |
| C4 | Celery `max_retries=2`(TimeoutError/ConnectionError/SoftTimeLimit) ↔ Agent 내부 일시 오류 1회 재시도. `RecognitionTemporaryError`는 `ConnectionError` 하위 | 일시 장애 시 외부 호출이 Job당 최대 (1+1)×3=6회까지 늘 수 있음 | Agent 결과의 `retryable`/`external_calls`를 Job에 기록하고 사용자별·Provider별 상한을 Backend가 적용. Vision 재시도는 Agent 1회로 충분 |
| C5 | Docker 이미지 의존성 | Cooking Graph(`langgraph`), 실제 Planning 근거 수집(`openai`, `tavily-python`) import 실패 | 운영 전환 PR에서 requirements 병합 또는 Agent 전용 extra 설치 |

## 3. Cooking 진행 연동

```python
from agent.entrypoints import start_cooking_session, handle_cooking_event
start_cooking_session(data: dict, *, clock=None, allow_test_fixture=False) -> dict
handle_cooking_event(data: dict, *, clock=None, allow_test_fixture=False, trusted_appliance_event=False,
                     image_resolver=None, vision_provider=None, trusted_check_result=False) -> dict
```

- 입력: `session_id`, `plan_id`(저장된 Planning Job), `plan_version`(Backend 세션 전역 버전), `plan`(planning-3.0 상세, **READY/live/execution_ready=true만** 시작 가능), `context{data_origin, capacities, task_source_refs}`, 이벤트 시 `state`(Backend가 읽은 확정 스냅샷), `event`, 선택 `receipt`.
- 이벤트 `type`: task_started, task_completed(user_confirmed), view_previous, appliance_approved/rejected, appliance_started, timer_elapsed, appliance_status(신뢰 Adapter만), check_requested/cancelled/confirmed, abort. 공통 `event_id`(UUID4), `plan_version`, `task_id`, `task_revision`.
- 응답: `event_result{status ACCEPTED/REJECTED/DUPLICATE, code, retryable}`, `proposed_state`, `proposed_changes`, `proposed_commands`(MOCK, remote_start=false), `receipt`, `current_actions`, `upcoming_steps`, `pending_approvals`, `notices`, `next_expected_events`, `check_result`, `external_api_calls`, `expected_plan_version`, `expected_task_revisions`.
- Backend 적용 순서: 소유권 → 기존 receipt면 저장 응답 반환(멱등, REJECTED 포함) → Agent 호출 → `expected_plan_version`·`expected_task_revisions` CAS → 상태·이력·receipt·명령 outbox 한 트랜잭션 → command_id로 멱등 전송. Agent는 상태 저장소·checkpointer를 두지 않으므로 저장·복원은 Backend 책임.

요청 예(작업 시작):

```json
{"session_id":"ses_1","plan_id":"job_plan_1","plan_version":3,"plan":{"contract_version":"planning-3.0","...":"..."},
 "context":{"data_origin":"LIVE","capacities":{"burner":2},"task_source_refs":{}},
 "state":{"...":"직전 확정 CookingState"},
 "event":{"event_id":"8d3c...","session_id":"ses_1","type":"task_started","plan_version":3,
          "task_id":"FS-2958-v1:step-1","task_revision":1,"payload":{}}}
```

실제 입출력 예시는 [contract-examples.json](../evidence/cooking/contract-examples.json).

## 4. 조리 중 사진 확인 (Cooking Vision)

- 업로드 후 Backend가 `image_ref`(`photos/img_<32hex>.jpg|png|webp`)를 만들고 `check_requested{payload.image_ref}`로 호출한다. `image_resolver`, `vision_provider`, `trusted_check_result`는 **서버만 주입**한다.
- OpenAI는 관찰(quality_issues, target_visible/matches, 항목 값·uncertain·note)만 반환하고 Python 규칙이 판단한다. 결과 `assessment`: EXPECTED_STATE(사용자 완료 확인 필요), NOT_YET(검수된 범위 안에서만 숫자 연장 제안), POSSIBLE_OVERCOOKING, RETAKE_REQUIRED(retake_reason BLUR/DARK/GLARE/STEAM/OCCLUDED/OUT_OF_FRAME/TARGET_NOT_VISIBLE/WRONG_TARGET), UNCERTAIN(사용자 확인 질문), SAFETY_NOTICE.
- 사진 결과는 작업을 자동 완료하지 않는다. 사용자는 `check_confirmed{check_id, user_confirmed, decision, confirmed_extra_sec}`로 확정한다. 필수 안전 확인은 사진으로 대체되지 않는다.
- CAS 실패 시 모델을 다시 부르지 않는다: 저장한 결과를 `payload.check_result` + `trusted_check_result=True`로 재적용하면 revision이 바뀐 경우 `STALE_CHECK_RESULT`, 같으면 Provider 호출 0으로 기록된다.
- 오류: PROVIDER_TIMEOUT/TEMPORARY/RATE_LIMIT는 retryable=true, AUTHENTICATION/QUOTA_EXHAUSTED/MODEL_INVALID/RESPONSE_INVALID/CONFIGURATION_ERROR는 false. 외부 장애는 사진 품질로 바꾸지 않는다.
- 체크 지점 데이터: `recipe.cooking.task_policies[local_task_id].vision_checkpoint`(source.kind=REVIEWED_RECIPE 필요). 현재 운영 검수 체크 지점은 0개이고 PR #66의 13곳은 CANDIDATE라 운영 게이트를 통과하지 않는다.
- v1.7에서 관찰 프롬프트만 개선했다(김·기포와 품질 문제 구분, 갈변과 탄 흔적 구분, 항목별 근거). 입출력 스키마·판단 규칙은 그대로이므로 Backend 변경은 필요 없다.

## 5. 참고 영상

- 개발 진입점: `agent.reference_video`(검색 search1+details1, Gemini `fileData` 실제 미디어 분석 최대 2회, 결과 `reference-video-map/v1.2`). 운영 Job은 없다.
- Backend 필요 작업: 메뉴 확정 후 **Planning과 독립된** 영상 Job(kind=reference_video), 상태 QUEUED/RUNNING(phase)/DONE/FAILED, 키 = recipe_id+recipe_version+recipe_fingerprint+model+prompt_version+schema_version, 같은 키 원자적 중복 방지, 늦은 결과는 현재 recipe/version/선택 토큰과 비교 후 적용, Redis 또는 기존 저장소 캐시. 로컬 `.local/video_cache`는 EC2에 전달되지 않으므로 운영 사전 분석 또는 검증된 import가 필요하다.
- Cooking은 캐시만 읽고 영상 미확보·실패로 조리를 막지 않는다. 조리 중 영상 분석을 다시 호출하지 않는다.
- Frontend 재생 필드(작업별): `url`, `title`, `start_sec`, `end_sec`, `mode`(STEP/WHOLE_VIDEO). 인분·가전·원문 지시가 DB 원본과 다르거나 매핑이 없으면(`video_step_id=null`) WHOLE_VIDEO만 제공한다. 임의 타임스탬프를 만들지 않는다.
- 재생은 YouTube 공식 iframe(`https://www.youtube.com/embed/<id>?start=&end=`)으로 한다. 이번 확인에서 페이지 안 iframe은 재생됐고, Referer 없이 embed URL을 최상위로 열면 오류 153이 났다. Flutter WebView/웹에서는 Referer(origin)를 가진 iframe 또는 공식 플레이어 SDK를 사용해야 한다.

## 6. Frontend 연동 필드 요약

| 화면 | 필드 |
| --- | --- |
| 작업 진행 | `current_actions[]`(task_id, recipe_id, instruction, state, task_revision, task_type, started_at, elapsed_sec, pending_checks, awaiting_manual_start), `upcoming_steps[]`(같은 필드 + blocked_by, can_start), `completed_steps[]`, `notices[]`, `next_expected_events[]` |
| 사진 확인 | `check_result.check_id`, `assessment`, `recommended_action`, `image_quality{status, issues}`, `retake_reason`, `retake_guidance`, `user_question`, `extension_proposal{proposed_extra_sec, basis, guidance}`, `safety_notice`, `user_confirmation_required` → 사용자 버튼은 `check_confirmed` |
| 가전 승인 | `pending_approvals[]`(task_id, setting_id, appliance_id, setting, transport=MOCK, remote_start=false), `proposed_commands[]` → appliance_approved/rejected, appliance_started(user_confirmed) |
| 참고 영상 | 영상 Job `status/phase/error`, 작업별 `url/start_sec/end_sec/mode`, 안내 문구 "조리 시간·가전 설정·안전 판단의 근거가 아님" |
| 계획 상태 | `plan_status` READY/LIMITED/BLOCKED, `validation_issues[]`. LIMITED/BLOCKED는 조리 시작 버튼 비활성 |

## 7. 환경변수

| 변수 | 용도 | 비고 |
| --- | --- | --- |
| GEMINI_API_KEY | Recognition·Cooking Vision·영상 분석 | 공유 키, 무료 등급 호출량 주의 |
| RECOGNITION_VISION_PROVIDER / RECOGNITION_VISION_MODEL | 재료 사진 인식 | EC2 설정은 OpenAI gpt-4.1-mini |
| COOKING_VISION_PROVIDER / COOKING_VISION_MODEL | 조리 사진 확인 | 미설정 시 모델은 RECOGNITION_VISION_MODEL 또는 gpt-4.1-mini 사용, mock은 운영 금지 |
| COOKING_ENGINE | graph(기본) / mock(개발) | |
| COOKING_RETAKE_LIMIT | 연속 재촬영 한도(기본 3) | |
| YOUTUBE_API_KEY / REFERENCE_VIDEO_MODEL | 참고 영상 검색·분석 | 운영 미설정 |
| OPENAI_API_KEY / PLANNING_LLM_MODEL / TAVILY_API_KEY | 실제 Planning 구조화·공식 근거 | 운영 미연결 |
| DATABASE_URL 또는 DB_* | 레시피·가전 읽기 전용 | |

## 8. 남은 연동 작업 (Backend 소유)

2026-12-07 메뉴 저장소 오류 보완: [원인·실측 보고](../agent/catalog-unavailable-fix-report.md). 로컬 임시 `planning-deps`가 `.venv` 드라이버를 가려 연결 제한을 초과한 문제를 개발 launcher에서 격리했다. Backend 인증/Worker/운영 설정·요청/응답 계약 변경은 없고 C1–C5는 그대로다. C5 의존성 준비 시 `.local` overlay 없이 선언된 requirements로 설치하고 실제 psycopg 구현도 확인해야 한다. 이 개발 환경 수정을 운영 연동 완료로 해석하지 않는다.

1. planning-3.0 상세 계획 저장·조회와 READY/LIMITED/BLOCKED 처리, `run_plan_detailed` 호출 경로(C1).
2. Cooking 상태 스냅샷·receipt·outbox·CAS 저장과 `handle_cooking_event` 호출(C3), 사진 확인 결과 저장(C2).
3. 참고 영상 Job·캐시·중복 방지·운영 사전 분석(§5).
4. 외부 호출 상한: 사용자별·Provider별 일일 한도와 Celery 재시도 정책 정리(C4).
5. Docker 의존성(C5)과 통합 테스트 후 AGENT_MODULE 전환 판단.
6. 검수 데이터 적재: 레시피 `cooking-policy/v1`, 기준 인분, 가전 정확 모델·규칙, 체크 지점 REVIEWED_RECIPE. 후보는 `backend/agent/data/review_candidates/`, 필요 조건은 [ready-data-gap](../agent/ready-data-gap.md)·[실조리 체크리스트](../agent/ready-cooking-checklist.md). 자동 승격 금지.

## 9. 공유 영상 링크 인식 (서비스 경로, 2026-12-10 추가)

- Agent 진입점 `run_video_link_recognition({"url"})` 추가(`agent/recognition/video_link.py`, 결과 `video-link-recognition/v1`). 기존 `run_menu_recognition_detailed`·`run_ingredient_recognition`·`run_selected_menu_planning`은 변경 없음.
- 정책은 Streamlit 개발 화면 `playground/video_adapter.py`와 같다: YouTube 공개·임베드 가능 영상만 → Gemini가 화면·음성으로 메뉴 식별(불확실하면 실패) → 정확한 메뉴를 먼저 DB 조회 → 없고 식별이 확실할 때만 구성 요리별 같은 정체성 DB 메뉴 1개씩(최대 2개). 사용자가 메뉴를 고르기 전 확정하지 않으며, 영상과 DB 레시피 차이 안내(`notice`)를 함께 준다. 영상 호출은 자동 재시도하지 않는다.
- Backend Worker: `kind=link`이고 `VIDEO_LINK_RECOGNITION_ENABLED=1`일 때만 사용(기본 꺼짐, 꺼지면 기존 fixture 경로). `MenuResult`에 `candidates[]`(recipe_id·title·menu_name·recipe_version), `lookup_basis`, `notice`를 추가했다(모두 선택 필드, 기존 필드 삭제 없음). 실패는 Job `failed`와 코드(VIDEO_UNSUPPORTED, VIDEO_UNAVAILABLE, VIDEO_IDENTITY_UNCONFIRMED 등).
- Flutter는 `candidates`가 있으면 그 recipe_id만 후보로 보이고 `notice`를 안내로 띄운다.
- Streamlit 영향: Streamlit 파일은 수정하지 않았다. `video_adapter.py`의 `same_menu`·`db_lookup`과 같은 로직이 서비스 모듈에 중복되어 있으므로, Streamlit 작업에서 원하면 `agent.recognition.video_link`의 `db_lookup`·`same_menu`를 import해 중복을 없앨 수 있다(동작 동일, 필수 아님).

## 10. PR #129·#130 통합 (2026-12-10)

- 조리 실행·영상 링크는 #130 경로 하나만 남겼다. #129의 Backend 직선 실행(`generated_cooking.py`)과 `link_recognition.py`는 제거했다. 링크 기능 플래그는 `VIDEO_LINK_RECOGNITION_ENABLED` 하나이며 `LINK_RECOGNITION_ENABLED`는 폐기했다(배포 이력 없음, 별칭 없음).
- #129에서 가져온 것: `POST /v1/recognitions/text`(`TextRecognitionRequest{text 1..200}` → `TextRecognitionResult{status CANDIDATES|LIMITED|NO_MATCH, items≤3, issues, message, safety_notice}`, `TEXT_RECOGNITION_ENABLED`, 꺼지면 503 `FEATURE_DISABLED`)와 세션 생성 `base_servings{recipe_id: 1..20}`(`auto_generate=true`이고 선택한 레시피일 때만).
- `local`·`test` 외 환경에서 `VIDEO_LINK_RECOGNITION_ENABLED`가 꺼져 있으면 링크 제출은 503 `FEATURE_DISABLED`다(Fixture 카레를 성공처럼 돌려주지 않음).
- Agent 진입점 `run_menu_recognition_detailed`·`run_ingredient_recognition`·`run_selected_menu_planning`은 바뀌지 않았다. 자세한 비교는 [pr129-130-integration](../evidence/integration/pr129-130-integration.md).
