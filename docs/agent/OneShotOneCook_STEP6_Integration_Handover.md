# One Shot One Cook — STEP 6 통합 인수인계서 (Agent → Backend·Flutter·배포)

- 작성: 2026-12-16 (Agent 인수인계 v2, Agent 담당 Claude)
- 기준 main: `6eb8e59` (최종 갱신 2026-12-16 23시). 근거 줄 번호는 `9795747` 기준이며, 그 뒤 v2 작업은 `backend/app`·`frontend`·compose·CI를 바꾸지 않아 줄 번호가 그대로입니다.
- 이 문서는 Agent 담당이 직접 고치지 않는 영역(`frontend/`, `backend/app/`, compose, CI)의 작업표입니다. Agent·Playground 쪽 변경은 이미 PR로 반영했거나 반영 중입니다.
- ID: REVIEW-Rxx = 독립 코드 리뷰, U-xx = CP-1 통합 목록.

## 요약표

| 순서 | ID | 담당 | 한 줄 요약 | 발표 영향 |
|---|---|---|---|---|
| 1 | REVIEW-R01 | 한부용 | EC2 compose에 링크·문장·메뉴계획 플래그 없음 → 앱 링크가 fixture '카레' | 모바일 시연 시 P0 |
| 2 | REVIEW-R06 | 한부용 | EC2 Vision 모델 `gpt-6.1-terra` (정책 `gpt-4.1-mini`) | 비용·정책 |
| 3 | REVIEW-R02 | 김민 (+김아현) | 가전 설정 제안·Mock 승인/거절 미연결, 등록 가전만 먼저 넘기면 422 | 모바일 시연 시 P0 |
| 4 | REVIEW-R03 | 김민 + 김아현 | DB 미등록(외부 웹) 레시피로 세션 생성 불가 | E04 모바일 불가 |
| 5 | REVIEW-R04 | 김민 | 조리 사진이 Agent Cooking Vision 이벤트를 거치지 않음 | E06 모바일 불가 |
| 6 | REVIEW-R05 | 김아현 + 김민 | 폴링 80초 / 브리지 125초 / Celery 290·300초 불일치 | 긴 계획에서 오류 표시 |
| 7 | REVIEW-R07 (U-02) | 김아현 + 김민 | 메뉴 2개 선택 허용 (Streamlit은 1개로 수정 완료) | 정책 충돌 |
| 8 | REVIEW-R10 (U-04) | 김민 | 확정 보유 재료를 `context.recognized_ingredients`로 전달 (Streamlit 완료) | 재료 부족 안내 |
| 9 | U-06 | 김민 + 김아현 | 메뉴명 오타 확인 질문(`spelling_suggestions`)을 앱에 표시 | 선택 |
| 10 | REVIEW-R08 | 한부용 | Required CI가 Agent 전체 회귀를 실행하지 않음 | 회귀 방지 |
| 11 | RDS | 한부용 | DATABASE_URL·SSL·로컬 터널과 배포 주소 구분 | 배포 |

---

## 1. 배포·CI/CD (한부용)

### 1.1 REVIEW-R01 — 실제 Agent 기능 플래그

- 근거: `backend/compose.ec2.yaml` L42~48에는 `RECOGNITION_VISION_*`, `DETAILED_PLANNING_ENABLED`, `AGENT_COOKING_ENABLED`, `PLANNING_LLM_MODEL`, `GEMINI_API_KEY`, `YOUTUBE_API_KEY`만 있음. `backend/app/core/config.py` L16·L23·L25의 `AGENT_MENU_PLANNING`, `VIDEO_LINK_RECOGNITION_ENABLED`, `TEXT_RECOGNITION_ENABLED`는 `"1"`일 때만 켜짐. `backend/compose.yaml` L10 `AGENT_MODULE` 기본값은 `app.services.fixture_agent`.
- 영향: 앱에서 공유한 YouTube 링크가 실제 Gemini 분석 대신 fixture 경로(항상 카레)로 처리될 위험. 문장 인식·메뉴 계획 미리보기는 비활성.
- 주의: 실제 EC2 서버 값은 확인하지 못했습니다. "운영 전체가 fixture"라고 단정하지 말고 서버에서 확인하세요. `AGENT_MODULE`만 바꿔 해결하지 않습니다(실 Agent는 기능 플래그로 연결, `entrypoints.run_plan`은 fail-closed).
- 필요한 설정: `VIDEO_LINK_RECOGNITION_ENABLED=1`, `TEXT_RECOGNITION_ENABLED=1`, `AGENT_MENU_PLANNING=1`, `REFERENCE_VIDEO_MODEL=gemini-3.5-flash-lite`, `GEMINI_API_KEY`, `YOUTUBE_API_KEY`, (외부 웹 레시피를 쓸 경우) `TAVILY_API_KEY`.
- 테스트 시나리오: 배포 후 `/v1/menu-recognitions` kind=link로 카레가 아닌 영상(예: 가라아게) 1건 → 결과 메뉴가 영상 메뉴와 같고 fixture ID(`rcp_curry_v1`)가 아님. 문장 입력 1건 → 503이 아님.
- 완료 조건: 위 두 요청이 실제 Agent 결과를 반환하고, 컨테이너 env에서 플래그 값이 확인됨.

### 1.2 REVIEW-R06 — Vision 모델 통일

- 근거: `compose.ec2.yaml` L43 `RECOGNITION_VISION_MODEL: gpt-6.1-terra`. Cooking Vision은 `COOKING_VISION_MODEL`이 없으면 이 값을 씀(`agent/cooking/openai_vision.py` L54).
- 결정된 정책: Recognition Vision·Cooking Vision `gpt-4.1-mini`, Planning `gpt-6.1-terra`.
- 할 일: `RECOGNITION_VISION_MODEL: gpt-4.1-mini` (필요하면 `COOKING_VISION_MODEL: gpt-4.1-mini` 명시). `PLANNING_LLM_MODEL`은 유지.
- 완료 조건: 컨테이너 env와 실제 호출 로그의 모델 ID가 정책과 같음.

### 1.3 REVIEW-R08 — CI 회귀 범위

- 현재: `.github/workflows/ci.yml` L97 `pytest tests/test_contract.py`, L113 fixture smoke, L193 ruff(E9,F63,F7,F82), pip-audit. `backend/agent/tests`(약 1,350개)는 실행하지 않음. "CI 통과"는 Agent 회귀를 뜻하지 않습니다.
- Agent 전체 회귀 명령(외부 호출 0회, 네트워크 차단):
  ```
  docker run --rm --network none -v <repo>/backend:/srv -w /srv \
    -e APP_ENV=test -e DEMO_TOKEN_01=ci-a -e DEMO_TOKEN_02=ci-b \
    <requirements 3종을 설치한 python:3.12 이미지> python -m pytest -q -p no:cacheprovider agent/tests tests
  ```
  `DEMO_TOKEN_01/02`(서로 다른 값)가 없으면 수집 단계에서 17개 ERROR가 납니다.
- 기준값(main 6eb8e59, 2026-12-16): 1563 passed, 17 skipped, 3 xfailed (시작 기준 e9a5fb2는 1516). skip 17건은 모두 로컬 PostgreSQL(`RECORDS_TEST_DATABASE_URL` 등) 필요 테스트로 그대로 skip 유지.
- 할 일: 위 명령을 별도 잡으로 추가하고 Required 검사에 포함. 기존 contract·smoke 잡은 유지. 소요 약 2분 40초.

### 1.4 RDS 배포

- 로컬 PC는 SSM 포트 포워딩 `localhost:25432` + `DB_SSLMODE=require`, `DATABASE_URL`이 비면 `DB_*`로 채움(`app/core/db_settings.fill_database_url`). 배포는 RDS 엔드포인트 주소의 `DATABASE_URL`을 주입하고 로컬 터널 주소를 쓰지 않도록 구분.
- 역할 라벨은 발표 전 RDS에 적재하지 않습니다.

## 2. Backend (김민)

### 2.1 REVIEW-R02 — 가전 설정·Mock 승인 (한 변경 단위로)

- 근거: `app/services/detailed_planning.py` L29~37, `app/services/agent_cooking.py` L114~124·L161~170·L182~205, `app/services/sessions.py` L214~218.
- 위험: `registered_appliances`만 먼저 Planning에 넘기면 계획에 가전 작업이 생기는데, 앱에 승인/거절·시작 확인 이벤트가 없어 가전 작업 직전 단계의 완료 저장이 422로 막힙니다.
- 같은 PR로 묶을 것: 등록 가전 전달, 인덕션 단계(`induction_levels`), 가전 설정 제안 표시, 사용자 승인, 거절(수동 대안으로 전환), `appliance_started`, 승인 대기 작업 상태, 이전 작업 완료 저장.
- 계약: Agent Cooking 엔진 이벤트(승인·거절·시작 확인)를 그대로 Backend 이벤트 API로 노출. 승인 전·거절 시 Mock 명령 0회, 실제 ThinQ 제어 금지.
- 테스트: (a) 가전 없는 사용자: 기존 순차 조리 그대로, (b) 인덕션 등록 + 승인: 설정 적용 후 Mock 종료까지, (c) 거절: 수동 안내로 계속, 이전 단계 완료 저장 성공.

### 2.2 REVIEW-R03 — 외부 웹 레시피로 조리

- 근거: `app/services/text_recognition.py` L67~72(`allow_external=False` 고정), `app/core/config.py`, `app/services/sessions.py` L16~66, `MenuPlanPreview`.
- 필요한 계약: `allow_external`(사용자 동의 후에만 True), 외부 레시피 식별자, 검증된 원문 스냅샷(출처 URL·수집 시각·검증 상태), Planning 전달(Playground는 `agent.recognition.menu_flow.planning_repository`로 스냅샷에서 계획), 세션 생성, 조리 시작, 이력 저장.
- 금지: 외부 레시피를 `oneshot.recipes` 카탈로그에 삽입.
- 테스트: DB 미등록 메뉴 → 동의 → 웹 레시피 FOUND → 출처 표시 → 계획 READY/LIMITED → 시작 → 완료 → 이력에 출처 유지. 동의하지 않으면 웹 호출 0회.

### 2.3 REVIEW-R04 — 조리 사진을 Agent Cooking Vision으로

- 근거: `app/workers/jobs.py` L221~234, `app/services/reference_photo.py` L90~183(자체 프롬프트), `app/services/agent_cooking.py` L114~124.
- 계약: 사진 → Agent `check_requested` 이벤트 → Vision 관찰(모델) → 코드 판정(`agent/cooking/check_rules.py`) → 정상/추가 조리 제안/재촬영(최초+2회)/판단 불가 → 사용자 확인 → 영향 작업만 조정(SPEC-004) → 계획·작업 버전 CAS 검증 → 저장.
- 사진만으로 내부 익힘·섭취 안전을 확정하지 않습니다. 필수 안전 확인 유지.

### 2.4 기타 연동 항목

| 항목 | 현재 | 필요한 것 |
|---|---|---|
| `context.recognized_ingredients` (REVIEW-R10, U-04) | Backend 미전달 | 사용자가 확정한 재료만 `{name, origin: recognition/user_input, confirmed_by_user: true}`로 전달. 미확정은 보내지 않음(= UNKNOWN). Playground 구현: `playground/recognition_panel.owned_ingredients` |
| 메뉴 1개 정책 (REVIEW-R07, U-02) | `app/schemas/contracts.py` L37 `recipe_ids max_length=2` | 사용자 경로에서 1개로 제한(API 검증 또는 앱). 내부 복수 레시피 코드는 남겨 둠 |
| 오타 확인 (U-06) | Backend는 `decision`(Literal 4종)만 전달 | Agent는 `decision='NO_FALLBACK'`, `decision_reason='SPELLING_CHECK_REQUIRED'`, `spelling_suggestions=[{title, distance}]`를 반환. 응답에 그대로 실어 주면 앱이 "혹시 ~?"를 표시. 사용자가 고르면 그 이름으로 다시 요청, "그대로"면 `check_spelling=False` |
| context_for, tool_capacities | Playground는 계획의 `confirmed_capacities`를 Cooking context에 합침(`cooking_panel.live_context`) | Backend `context_for`도 같은 값 반영 |
| 복수 활성 작업·작업별 타이머·WAIT_INPUT·완료·이력 | Agent 지원 | API 응답에 그대로 노출 |
| 계획·작업 버전 | — | 이벤트마다 plan_version CAS |

## 3. Flutter (김아현)

| 항목 | 내용 |
|---|---|
| 단일 레시피 | `frontend/lib/prototype/prototype_flow.dart` L1073 부근 다중 선택 → 1개 |
| 보유 그릇 수 확인 | 미확인 시 순차, 부족 시 충돌 없는 작업만 부분 병행, "전체 병행 필요 수"와 "보유 수"를 구분 표시 (Playground `render_tool_capacity` 문구 참고) |
| 복수 활성 작업·작업별 타이머 | 한 레시피 안 병행 작업별 독립 타이머 |
| Mock 가전 승인·거절 | 2.1 계약과 함께 |
| 사진 확인·재촬영 | 최초 + 재촬영 2회, 판단 불가 시 직접 확인 안내 |
| 영상 링크 | 사용자 공유 1~2,400초, 40분 초과는 분석 전 차단 안내 |
| 외부 레시피 출처 | 2.2와 함께 URL·수집 시각 표시 |
| 웹 검색 동의 | 기본 꺼짐. 켠 경우에만 Tavily |
| 오타 확인 질문 | 2.4 `spelling_suggestions` |
| 오류 안내 | 코드 대신 사용자 문구 (Playground `user_messages.py` 참고) |

### 3.1 REVIEW-R05 — Planning 대기

- 실제 값(c6598bd): Flutter `_poll` 80초(`prototype_flow.dart` L1029), JS 브리지 125초(`frontend/assets/prototype_v7/bridge.js` L10~12, 사진 420초), Celery `soft_time_limit=290`/`time_limit=300`(`app/workers/broker.py` L30~31), Agent Planning은 모델 응답까지 대기(`agent/planning/runtime.py`).
- 문제: 80초가 지나면 아직 처리 중인 job을 실패처럼 보여 주고, 다시 누르면 중복 요청이 됩니다.
- 계약: job id 유지 → 80초 후에도 같은 job 상태 조회를 이어감(진행 표시), `queued/processing/retrying`은 실패가 아님, 실제 실패(`failed`)와 중복 요청 구분. 인프라 타임아웃을 없애라는 뜻이 아닙니다(290초 한도는 유지하고 문구만 명확히).

## 4. 동시 변경 순서

1. 한부용 1.1·1.2 (설정만, 다른 작업과 독립)
2. 김민 2.1 + 김아현 가전 UI (같은 릴리스)
3. 김민 2.3 → 김아현 사진 확인 UI
4. 김민 2.2 + 김아현 출처 표시
5. 김아현 3.1 폴링 (독립)
6. 한부용 1.3 CI (독립)

## 5. 실사진·영상 검증 후 추가 사항 (12/16 밤, PR #249–#254)

Agent 쪽 변경은 모두 병합됐고 API 계약·DB는 바꾸지 않았습니다. 연동할 때 알아야 할 점만 적습니다.

| 항목 | 담당 | 내용 |
|---|---|---|
| 영상 메뉴 다른 표기 (#252) | 김민 (2.2와 함께) | `SharedVideoIdentity.other_names`(선택, 한글 최대 3개)가 추가됐습니다. DB에 없고 웹 검색이 NOT_FOUND이면 `other_names`로 다시 검색하세요(Playground `video_panel.menu_names`·`menu_request_found`). 예: 카차푸리 NOT_FOUND → 하차푸리 FOUND |
| 사진 확인 기준 (2.3 관련) | 김민 + 김아현 | LIVE 계획 단계에는 사진 기준(`optional_vision`)이 대부분 없어 "사진 확인 기준이 없습니다"가 정상입니다. 앱에서 사진 버튼은 기준이 있는 단계에서만 보이게 하세요. 일반 사진 확인(`COOKING_GENERIC_PHOTO`)은 local·test 전용이라 운영에서 켜지 않습니다 |
| 1차·2차 튀김 | 김아현 | 1차 튀김 사진은 "중간 상태"로 구분되지 않고 EXPECTED/UNCERTAIN으로 나옵니다. 앱 문구는 "참고, 완료는 직접 확인"을 유지 |
| 메뉴명 부분 일치 | 김아현 | "가라아게"처럼 DB 제목("치킨 가라아게")과 완전히 같지 않으면 NOT_FOUND 안내와 후보가 함께 옵니다. 후보가 있으면 "이 메뉴를 찾으셨나요?"처럼 후보를 먼저 보여 주는 문구 권장 |
| 범위 표기 `~` | 김아현 | "12~15분" 같은 문자열을 마크다운으로 그리면 `~` 두 개가 취소선이 됩니다(Playground에서 #253으로 수정). 앱도 마크다운 렌더링이면 같은 처리 필요 |

## 6. 원카드 단계별 예시 그림 (12/17, claude/step-card-images)

Agent 쪽에 계획을 바꾸지 않는 별도 조회가 생겼습니다. API 계약(planning-3.0)·CookingTask 스키마·DB는 그대로입니다. 자세한 내용은 `OneShotOneCook_Step_Image_Implementation_Report.md`.

| 항목 | 담당 | 내용 |
|---|---|---|
| 조회 함수 | 김민 | `agent.step_images.step_images(plan)` → `{task_id: {image_url, image_source, image_alt, asset_id, action}}`. 그림이 없는 작업은 키가 없습니다. 어떤 오류든 `{}`라 조리 흐름을 막지 않습니다. 응답에 넣으려면 계획 응답과 별도 필드(예: `step_images`)로 붙이고 CookingTask 안에는 넣지 않는 것을 권장(계약·plan_hash 불변) |
| 정적 파일 | 한부용 + 김민 | `image_url`은 `step-images/common/*.jpg`, `step-images/menu/*.jpg` 상대 경로입니다. 실제 파일은 `backend/agent/step_images/assets/`(23장, 1.3MB). Backend에서 `/static/step-images/`로 서빙하거나 앱 번들에 넣어야 합니다. 새 AWS 리소스 없이 기존 Backend 정적 경로로 충분 |
| 표시 규칙 | 김아현 | 진행 중 작업 카드마다 그 작업의 그림(병행이면 카드별로 다름). 재계획·메뉴 변경 뒤에는 새 계획 기준으로 다시 받아 이전 그림을 지움. 캡션에 "참고용 예시 그림, 실제 내 요리 상태나 익은 정도가 아님"을 넣고, 그림이 없거나 로드 실패면 텍스트만 |
| Flutter #237과의 관계 | 김아현 | 지금 앱은 `cuttingArtwork` 정규식으로 d1-dice·julienne·mince만 붙입니다. 같은 3장은 공통 그림 `common-dice/julienne/mince`로 재사용했으므로, `asset_id`/`image_url`을 받으면 정규식 대신 그걸 쓰면 됩니다. `preparation_help.image_refs[].asset_key`와는 별개(겹치면 preparation_help 우선 권장) |
| 모바일 | 김아현 | **아직 구현 안 됨.** Streamlit Playground에서만 표시 |
| 사람 검수 | 팀 | 23장 모두 자동 검토 PASS, 사람 검수는 안 함(`catalog.json` `human_review: NOT_REVIEWED`). 앱 노출 전 확인 필요 |

## 7. 조리 지식 질문 · 손질 도움말 (12/17, PR A `claude/cooking-prep-help-agent` · PR B `claude/cooking-question-api`)

자세한 내용과 요청·응답 예시는 `OneShotOneCook_Cooking_Question_Help_Report.md`.

| 항목 | 담당 | 내용 |
|---|---|---|
| 질문 API | 김민 (리뷰) | `POST /v1/sessions/{id}/questions`가 Agent `answer_question`을 호출(PR B). 응답에 선택 필드 `intent, source, help_id, help, image_url, suggested_event, task_ids, retryable` 추가, 비어 있으면 생략(기존 앱 영향 없음). 선택 `Idempotency-Key`로 같은 탭 재전송은 저장된 답 |
| draft 미리보기 | 김민 + 한부용 | EC2 `APP_ENV=dev`에서 `include_draft=true`가 403으로 바뀜(PR B 두 번째 커밋). 게시 전에는 앱 도움말이 비어 보임 |
| 도움말 게시 | 팀 → 담당자 | RDS 14행 모두 draft. 자체 작성 v2와 승인 후 SQL: `docs/agent/preparation_help_review/`. 1순위 dice·mince·hand_safety |
| Flutter | 김아현 | 출처 문구·도움말 카드·`suggested_event`는 사용자 탭 후 전송·응답 전 버튼 잠금·탭마다 새 `Idempotency-Key`. 정규식 제거는 범위 밖 |
| STEP 6 P0와의 관계 | - | R01~R04 코드와 겹치지 않음. R04(조리 사진)는 질문 API와 별개 |
