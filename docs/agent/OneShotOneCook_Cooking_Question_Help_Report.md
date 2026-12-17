# Cooking 조리 지식 질문 · 손질 도움말 통합 보고서

- 작성: 2026-12-17 (KST 10시 기준), Agent 담당
- 기준 SHA: 조사 지시 `f6365d3`(#256) = 작업 시작 시 최신 origin/main `f6365d3`
- 브랜치: PR A `claude/cooking-prep-help-agent`, PR B `claude/cooking-question-api`(A 위에 쌓은 의존 PR)
- 기능 동결 2026-12-18 18:00 KST

## 0. 완료 상태 (분리 보고)

| 구분 | 상태 | 근거 |
|---|---|---|
| 코드 구현 | 완료 (PR A·B, 미병합) | 아래 3장 |
| 단위 테스트 | 완료 | 전체 회귀 1665 passed / 18 skipped / 3 xfailed, 신규 실패 0 (기준 1591) |
| Streamlit 검증 | 완료 (카레라이스, 실제 LLM 3회) | 6장 |
| 데이터 검수 | **미완료**: 14종 자체 작성본·검수표 준비, 사람 검수 0건 | 5장 |
| RDS 게시 | **미완료**: 게시 0건(14행 모두 draft). 승인 후 담당자 실행용 SQL만 준비 | 5장 |
| Backend 연동 | 코드·테스트 완료(PR B), **EC2 배포·실서버 확인 전** | 4장 |
| Flutter 연동·실제 앱 검증 | **미착수** (김아현 담당, 계약 7장) | 7장 |

Backend 배포와 Flutter 연동 전이므로 전체 서비스 기능 완료가 아닙니다.

## 1. TASK 0 조사 결과 (최신 코드 대조)

| 항목 | 결과 |
|---|---|
| 최신 origin/main | `f6365d3` (#256). 조사 기준과 같음 |
| 열린 PR | #257(김아현, Flutter `prototype_flow.dart`·prototype_v7만) 1건. `sessions.py`·`dialogue.py`·`cooking_panel.py`와 충돌 없음 |
| STEP 6 P0 R01~R04 | 담당자 PR 없음(미착수). R01 EC2 플래그는 `compose.ec2.yaml`에 `AGENT_COOKING_ENABLED: "1"`이 있으나 링크·문장·메뉴계획 플래그는 없음. 이번 변경은 R01~R04 코드와 겹치지 않음 |
| 질문 분류 | `dialogue.classify`: 안전 → RULES(부분 문자열) → FREE. "채썰기는 어떻게 해?"가 `어떻게해`로 CURRENT_STEP 오분류 확인 |
| Backend 질문 API | `sessions.answer_step_question`이 '다음/지금' 규칙만 답하고 Agent를 호출하지 않음 확인 |
| 응답 모델·Flutter | `CookingAnswer{answer, state_changed}`. Flutter `askQuestion`은 `answer`와 `state_changed==false`만 읽음 → 선택 필드 추가는 하위 호환 |
| 감지 규칙 중복 | Backend `preparation_help.PATTERNS`, Agent `step_images/actions.py`(이미지용), Flutter 정규식, `cooking_voice` 음성 의도 |
| 단계 이미지 ↔ 도움말 ID | `common-dice`·`common-julienne`·`common-mince`·`common-slice`가 같은 이름 ID와 1:1. 나머지 10종은 그림 없음 |
| RDS `oneshot.preparation_help` | **14행, 전부 `draft` v1, published 0건**(읽기 전용 조회). 공통 4종은 steps·tips 0개. image_refs는 블로그 외부 URL(`rights_status: unconfirmed`) |
| DB 조회 재사용 | `app.repositories.preparation_help.find(ids, include_draft=False)`(한 쿼리, DISTINCT ON 최신 버전) 재사용 가능 |
| 첨부 CSV·JSON | `cutting_help.cleaned.json`의 14개 id = RDS 14개 help_id. RDS v1 draft는 이 정리본(블로그 원문 기반)에서 만든 것 |
| 추가 발견 | EC2가 `APP_ENV=dev`이고 Flutter `preparationHelp()`가 `include_draft=true`를 먼저 보내므로, **배포 앱에서 미검수 draft가 보이는 상태**였음 → PR B에서 draft 미리보기를 local/test로 제한(8장 결정 사항) |

## 2. 설계 요약

```
질문 ─ classify(질문) ─┬ SAFETY ─────────────── 고정 안전 답변 (DB 0, LLM 0)
                       ├ PREP_HELP (정의·방법) ── published 도움말 → 사전 답변 (DB 1, LLM 0)
                       │                          └ 없음/조회 실패 → LLM 1 (source=llm)
                       ├ 기존 규칙 (현재·다음·완료…) ── 현재 계획·상태 (DB 0, LLM 0)
                       └ FREE_QUESTION ──────────── LLM 1 (손질 용어가 있으면 관련 published 도움말을 참고로 같이, DB 1)
```

- 분류는 `agent.cooking.dialogue.classify` 하나만 씁니다. 호출 측은 `help_lookup(질문)`으로 읽을 ID만 받아 한 번 조회하고 `preparation_help`로 넘깁니다. `answer_question`은 DB를 열지 않습니다.
- Agent는 넘겨받은 행 중 `status == 'published'`만 사용합니다(draft가 넘어와도 사용자·모델에 미노출).
- 원문 레시피의 크기·두께가 현재(또는 다음) 단계 문장이나 원문 단계에 있으면 사전 답변 앞에 "지금 레시피는 '…'라고 안내해요"를 붙입니다. 사전의 예시 수치는 레시피 수치로 말하지 않습니다.
- 질문 답변은 상태를 바꾸지 않습니다. "다음 단계로 넘어가 줘"는 기존 `task_completed` 제안(`requires_user_confirmation: true`)만 돌려주며, 확인 항목이 남은 단계는 안내 문구만 줍니다.

## 3. 변경 파일·함수 (재사용 내역 포함)

### PR A — Agent·Streamlit
| 파일 | 내용 |
|---|---|
| `backend/agent/cooking/prep_terms.py` (신규) | 공용 감지. `PATTERNS`(Backend 원본 7개 표현 유지 + 깎둑·채를 썰다), `detect()`(Backend 계약 동일), `detect_common()`(손 안전·칼 부위·얇게 썰기·칼 주의), `help_ids()`(완료 상태 '다져 둔' 제외), `ask_kind()`(definition / situational / mention). DB·FastAPI·Celery·Streamlit 의존 없음 |
| `backend/agent/cooking/dialogue.py` | `classify` 순서 SAFETY→PREP_HELP→규칙→FREE, CURRENT_STEP 오분류 수정(`NOT_CURRENT_STEP`), 이동 요청(`MOVE_ON`)→DONE 제안, `help_lookup()`, `Dialogue.prep_help()`, `recipe_size()`, FREE 맥락에 `menu`·`recipe_source_steps`·`reference_help` 추가, 프롬프트에 레시피 수치 우선·요리 무관 질문 안내 2줄 추가. 공용 함수 `published_help`·`find_help`·`dictionary_answer`·`help_view`·`help_image`. `QuestionResponse`에 선택 필드 `source`·`help_id`·`help`·`image_url` |
| `backend/playground/prep_help_view.py` (신규) | Backend Repository `find()` 재사용(published만, 1회), 실패 시 안내 문구, #256 예시 그림 재사용(검수 상태 캡션) |
| `backend/playground/cooking_panel.py` | 진행 중 단계별 "손질 도움말" 버튼, 질문 답변에 도움말·출처·DB 조회 수 표시 |
| `backend/agent/tests/test_cooking_prep_help.py` (신규) | K01~K29 Agent 측 65건 |
| `docs/agent/preparation_help_review/` | 검수표, v2 자체 작성본 JSON, 승인 후 실행 SQL |

재사용: 기존 `OpenAIDialogueProvider`(모델·Provider 변경 없음, timeout 20초), 기존 안전 문구, 기존 `done()`/`next_step()` 제안 계약, Backend Repository, #256 그림. `step_images/actions.py`는 손대지 않음.

### PR B — Backend 질문 API (김민 리뷰)
| 파일 | 내용 |
|---|---|
| `backend/app/services/cooking_questions.py` (신규) | Agent 세션: 저장된 Agent 스냅샷으로 `answer_question` 호출. 그 외 세션(fixture·reference): 기존 '다음/지금' 규칙 유지 + 안전·사전·LLM 답변. 도움말은 `help_lookup` ID만 1회 조회, `Failure` 시 LLM으로 |
| `backend/app/services/sessions.py` | `answer_step_question` → `cooking_questions.answer` 위임 |
| `backend/app/schemas/contracts.py` | `CookingAnswer` 선택 필드 `intent, source, help_id, help, image_url, suggested_event, task_ids, retryable` (`response_model_exclude_none`이라 비어 있으면 응답에 없음) |
| `backend/app/api/main.py` | 질문 라우트: 소유권 확인(`read`) 후 처리, 선택 `Idempotency-Key`로 기존 `receipts` 저장소 재사용(같은 키 재전송 = 저장된 답, LLM 재호출 없음; 다른 본문 = 409) |
| `backend/app/services/preparation_help.py` | 감지 규칙을 `agent.cooking.prep_terms`에서 가져옴(의존 방향 Backend→Agent 유지), draft 미리보기 local/test 한정 |
| `backend/tests/test_cooking_questions.py` (신규), `test_preparation_help.py` | K24~K30 등 10건 |

## 4. 실행 정책 확인

- 질문 라우트는 동기 `def`라 FastAPI 스레드풀에서 실행되어 이벤트 루프를 막지 않습니다. 모델 제한 시간은 기존 Provider `timeout=20`을 그대로 씁니다. 시간 초과는 `RecognitionTemporaryError` → "잠시 후 다시 물어봐 주세요"(`retryable: true`), 자동 재호출 없음(K25).
- 세션은 한 번 읽고 쓰지 않습니다. 질문 중 다른 Task로 이동해도 답은 질문 시점 스냅샷 기준이며, 제안 이벤트는 그때의 `task_revision`을 담아 기존 CAS가 오래된 제안을 거절합니다(K26).
- 다른 사용자 세션은 `read()`에서 404, 모델 호출 없음(K30). 선택한 `task_id`가 세션에 없으면 기존 `task_for` 오류.
- 연타 방지(K24): Flutter가 탭마다 `Idempotency-Key`(UUID)를 보내고 응답 전 버튼을 잠그면 됩니다. 키가 없으면 지금처럼 매번 답합니다(의도적 재질문은 막지 않음).

## 5. 도움말 14종 검수표 (TASK 5)

- 게시 상태: RDS 14행 모두 `draft` v1, **published 0**. 사람 검수 0건, 게시 승인 0건.
- 자체 작성본 v2: `docs/agent/preparation_help_review/preparation_help_v2_draft.json` — 블로그 문장을 복제하지 않고 새로 쓴 설명·단계·안전 수칙. 이미지는 넣지 않았습니다(블로그 이미지 미사용, `image_refs: []`).
- 1순위(실제 Task 확인): 카레라이스 `task-1` "도톰하게 깍둑썰기"(12/17 Streamlit 계획으로 재확인) → `dice`, 치킨 가라아게 `task-2` "생강과 마늘을 다지고"(12/16 계획 기록 `step_image_mapping.md`) → `mince`, 손 안전 `hand_safety`. 가라아게 `task-1` 닭다리살 손질은 해당 help ID가 없습니다.
- 반영 방법: 승인 후 담당자가 `publish_after_approval.sql` 1단계(v2 draft 추가) → 2단계(승인 ID만 `published`). 개발 에이전트는 공유 RDS에 쓰지 않았습니다. 게시 취소는 같은 파일의 주석 문장(K19).

| 순위 | help_id | 제목·별칭 | 자체 작성 설명 | 수행 단계 | 안전 수칙 | 연결 이미지 | 원 출처 | 현재 상태 | 검수 결과 | 게시 승인 | 실제 사용처 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `dice` | 깍둑썰기 · 깍둑썰기, 깍뚝썰기, 깍둑 썰기, 깎둑썰기 | 재료를 가로·세로·높이가 비슷한 주사위 모양으로 써는 방법이에요. 카레나 찌개처럼 오래 끓이는 요리에서 재료가 고르게 익도록 할 때 써요. | 1. 재료를 레시피에서 말한 두께로 먼저 넓적하게 썰어요.<br>2. 넓적한 조각을 같은 폭의 막대 모양으로 썰어요.<br>3. 막대를 옆으로 돌려 같은 간격으로 썰어 주사위 모양을 만들어요.<br>4. 크기는 레시피 안내를 먼저 따르고, 안내가 없으면 한입에 먹기 좋은 크기로 맞춰요. | 둥근 재료는 한 면을 얇게 잘라 평평한 면을 도마에 대고 썰면 구르지 않아요. | `common-dice` (사람 검수 전) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | 카레라이스 task-1 '도톰하게 깍둑썬다' |
| 1 | `mince` | 다지기 · 다지기, 다져, 다지다 | 재료를 아주 잘게 써는 방법이에요. 마늘·생강·양파처럼 향을 내는 재료를 양념에 고루 섞을 때 많이 써요. | 1. 재료를 얇게 편으로 썰어요.<br>2. 편을 겹쳐 가늘게 채 썰어요.<br>3. 채를 모아 옆으로 돌려 잘게 썰어요.<br>4. 칼끝을 도마에 댄 채 칼 뒤쪽을 위아래로 움직여 원하는 굵기가 될 때까지 더 다져요. | 칼끝을 누르는 손은 손바닥을 펴서 칼등 위에 올리고, 손가락이 칼날 아래로 들어가지 않게 해요. | `common-mince` (사람 검수 전) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | 치킨 가라아게 task-2 '생강과 마늘을 다지고' |
| 1 | `hand_safety` | 칼질할 때 손 안전 · 손 안전, 고양이 손, 손 다치지 않게 | 칼질할 때 재료를 잡는 손가락 끝을 안쪽으로 구부려 '고양이 손' 모양을 만들면 칼날이 손톱 쪽이 아니라 손가락 마디에 닿아 다칠 위험이 줄어요. | 1. 도마 아래에 젖은 행주나 미끄럼 방지 패드를 깔아 도마가 움직이지 않게 해요.<br>2. 재료를 잡는 손은 손가락 끝을 안쪽으로 구부리고 엄지는 손가락 뒤에 숨겨요.<br>3. 칼날 옆면이 구부린 손가락 마디에 가볍게 닿게 두고, 썰 때마다 손을 조금씩 뒤로 옮겨요.<br>4. 재료가 작아져 손이 칼에 가까워지면 더 썰지 말고 남은 부분은 따로 처리해요. | 칼에 베이면 조리를 멈추고 깨끗한 천으로 눌러 지혈하세요. 피가 멈추지 않으면 의료 도움을 받으세요. | 없음(텍스트만) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | 모든 칼질 단계 공통 |
| 2 | `slice` | 썰기 · 썰기, 썰다 | 재료를 원하는 두께로 일정하게 자르는 가장 기본적인 칼질이에요. 대부분의 손질은 썰기에서 시작해요. | 1. 재료를 씻고 양 끝을 정리해 도마 위에 안정적으로 놓아요.<br>2. 칼날을 재료에 수직으로 대요.<br>3. 레시피에서 말한 두께에 맞춰 같은 간격으로 썰어요.<br>4. 칼을 앞으로 밀거나 당기며 썰면 힘을 덜 줘도 돼요. | 재료를 잡는 손은 고양이 손 모양으로 구부려요. | `common-slice` (사람 검수 전) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | 다수 메뉴 일반 썰기 |
| 2 | `julienne` | 채썰기 · 채썰기, 채 썰기, 채를 썰다 | 재료를 성냥개비나 실처럼 가늘고 길게 써는 방법이에요. 볶음, 무침, 전처럼 빨리 익히거나 식감을 살릴 때 써요. | 1. 재료를 얇게 편으로 썰어요.<br>2. 편을 조금씩 겹쳐 가지런히 놓아요.<br>3. 겹친 편을 끝에서부터 같은 폭으로 가늘게 썰어요.<br>4. 굵기는 레시피 안내를 먼저 따라요. | 겹친 편이 미끄러지지 않게 너무 높이 쌓지 말고, 고양이 손으로 눌러 잡아요. | `common-julienne` (사람 검수 전) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | 카레감자전 등 |
| 2 | `round` | 송송썰기 · 송송썰기, 송송 썰기 | 대파·쪽파·고추처럼 가늘고 긴 재료를 끝에서부터 얇고 동그랗게 써는 방법이에요. 고명이나 양념에 많이 써요. | 1. 재료를 가지런히 모아 도마에 놓아요.<br>2. 끝에서부터 칼을 수직으로 내려 얇게 썰어요.<br>3. 같은 간격을 유지하며 끝까지 썰어요. | 여러 줄기를 한꺼번에 썰 때는 묶음이 흩어지지 않게 손으로 잘 모아 잡아요. | 없음(텍스트만) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | - |
| 2 | `diagonal` | 어슷썰기 · 어슷썰기, 어슷 썰기, 어슷하게 | 길쭉한 재료에 칼을 비스듬히 넣어 단면을 넓고 길쭉하게 써는 방법이에요. 대파·고추·오이 등을 찌개나 볶음에 넣을 때 써요. | 1. 재료를 도마에 길게 놓아요.<br>2. 칼을 재료와 비스듬한 각도로 대요.<br>3. 같은 각도와 두께를 유지하며 썰어요. | 비스듬히 썰 때 칼이 미끄러지기 쉬우니 재료를 단단히 잡고 천천히 썰어요. | 없음(텍스트만) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | - |
| 2 | `thin_slice` | 편썰기 · 편썰기, 편 썰기, 편으로 | 마늘·생강처럼 작은 재료를 원래 모양대로 얇고 납작하게 써는 방법이에요. | 1. 재료의 뿌리나 끝을 정리해요.<br>2. 평평한 면을 도마에 대고 놓아요.<br>3. 끝에서부터 같은 두께로 얇게 썰어요. | 작은 재료는 손가락과 칼이 가까워지기 쉬우니 끝부분은 무리해서 썰지 않아요. | 없음(텍스트만) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | - |
| 2 | `flat_square` | 나박썰기 · 나박썰기, 나박 썰기, 나박하게 | 무·당근 등을 얇고 네모난 모양으로 써는 방법이에요. 국이나 나박김치에 많이 써요. | 1. 재료를 원하는 너비의 막대 모양으로 잘라요.<br>2. 막대의 단면이 네모가 되도록 다듬어요.<br>3. 막대를 끝에서부터 얇게 썰어 네모난 조각을 만들어요. | 단단한 재료는 힘이 많이 들어가니 도마를 고정하고 칼을 천천히 눌러 썰어요. | 없음(텍스트만) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | - |
| 2 | `half_moon` | 반달썰기 · 반달썰기, 반달 썰기, 반달 모양 | 둥글고 긴 재료를 길이로 반 가른 뒤 썰어 반달 모양을 만드는 방법이에요. 애호박·당근·감자 등에 써요. | 1. 재료를 길이 방향으로 반으로 갈라요.<br>2. 자른 면을 도마에 대고 엎어 놓아요.<br>3. 끝에서부터 같은 두께로 썰어요. | 자른 면을 아래로 두면 재료가 구르지 않아 안전해요. | 없음(텍스트만) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | - |
| 2 | `rotary_peel` | 돌려깎기 · 돌려깎기, 돌려깍기, 돌려 깎기 | 오이·호박 같은 재료의 겉부분을 재료를 돌려 가며 얇고 길게 벗겨 내는 방법이에요. 씨 부분을 빼고 껍질 쪽만 쓸 때 써요. | 1. 재료를 손질하기 좋은 길이로 잘라요.<br>2. 칼날을 겉면에 얕게 넣어요.<br>3. 재료를 천천히 돌리며 칼을 같은 두께로 따라가게 해요.<br>4. 벗겨 낸 부분은 펼쳐서 필요한 모양으로 썰어요. | 칼날이 손 쪽을 향하는 손질이라 칼을 짧게 쥐고 아주 천천히 움직여요. 익숙하지 않으면 도마 위에서 편으로 썰어도 돼요. | 없음(텍스트만) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | - |
| 2 | `thin_cut_tips` | 채칼 없이 얇게 써는 팁 · 얇게 써는 법, 얇게 썰기 | 채칼이 없어도 재료를 고정하고 칼을 길게 움직이면 얇게 썰 수 있어요. | 1. 재료에 평평한 면을 만들어 도마에 놓아요.<br>2. 칼 전체 길이를 쓰듯 앞으로 밀면서 썰어요.<br>3. 두께는 칼날과 손가락 마디 사이 간격으로 일정하게 맞춰요.<br>4. 물러지는 재료는 차갑게 두었다가 썰면 더 쉬워요. | 얇게 썰수록 손과 칼이 가까워지니 고양이 손을 유지하고 남은 끝부분은 무리하지 않아요. | 없음(텍스트만) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | - |
| 2 | `knife_parts` | 칼 부위별 활용 · 칼 부위, 칼끝, 칼등, 칼 뒤꿈치 | 칼은 부위마다 잘 맞는 일이 있어요. 칼끝은 작은 칼집이나 섬세한 손질, 칼날 가운데는 일반 썰기, 칼 뒤쪽(턱)은 단단한 재료를 누를 때, 칼등은 재료를 두드리거나 긁어 모을 때 써요. | 1. 작은 칼집이나 씨 제거는 칼끝으로 해요.<br>2. 일반 썰기는 칼날 가운데를 써요.<br>3. 단단한 재료는 칼 뒤쪽에 힘을 실어 눌러 썰어요.<br>4. 도마 위 재료를 옮길 때는 칼날이 아니라 칼등으로 모아요. | 칼날로 재료를 긁어 모으면 날이 상하고 손을 다칠 수 있어 칼등을 써요. | 없음(텍스트만) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | - |
| 2 | `knife_cautions` | 칼 사용 주의사항 · 칼 주의사항, 칼 조심 | 칼은 쓰는 동안과 쓰고 난 뒤 모두 조심해야 해요. 떨어지는 칼은 잡지 않고, 칼날은 늘 사람이 없는 쪽을 향하게 둬요. | 1. 떨어지는 칼은 잡으려 하지 말고 뒤로 물러나요.<br>2. 쓰지 않는 칼은 도마 위쪽 끝에 칼날이 바깥을 향하게 두어요.<br>3. 칼은 개수대 물속에 담가 두지 말고 바로 씻어 보관해요.<br>4. 다른 사람에게 건넬 때는 도마에 내려놓고 손잡이 쪽으로 가져가게 해요. | 날음식을 썬 칼과 도마는 다른 재료에 쓰기 전에 세척해요. | 없음(텍스트만) | 블로그 v1 행 참고 후 팀 자체 작성 | draft(v1) | 미검수 | 미승인 | - |

## 6. Streamlit 검증 (카레라이스, 12/17 10:0x KST)

메뉴 인식 탭에서 "카레라이스" → MF-8-v3 → 상세 자동 생성(READY, 12단계) → Cooking 탭(메뉴 인식 탭 계획)에서 `task-1`(도톰하게 깍둑썰기)까지 진행 후 질문.

| 질문·동작 | 의도 | 출처 | 외부 API | 도움말 DB | 결과 |
|---|---|---|---|---|---|
| 손질 도움말 버튼 (`task-1`) | - | - | 0 | 1 | "아직 검수·게시된 도움말이 없어요" (published 0건이라 정상) · 단계 그림(#256)은 그대로 |
| 지금 뭐 해야 해? | CURRENT_STEP | 현재 레시피 | 0 | 0 | 현재 단계 문장 |
| 불났어 | SAFETY | 안전 안내 | 0 | 0 | 고정 안전 문구 |
| 다음 단계가 뭐야? | NEXT_STEP | 현재 레시피 | 0 | 0 | 다음 단계 설명, 제안 없음 |
| 다음 단계로 넘어가 줘 | DONE | 현재 레시피 | 0 | 0 | "필수 확인 항목을 먼저 확인" (확인 항목이 남은 단계라 제안 없음) |
| 깍둑썰기가 뭐야? | FREE_QUESTION (PREP_HELP 대체) | AI 답변 | 1 | 1 | published 없음 → LLM 정의 답변 |
| 쇠고기를 깍둑썰기했는데 너무 커 | FREE_QUESTION | AI 답변 | 1 | 1 | 상황별 답변(레시피 '도톰하게' 언급) · 화면 응답 약 8.6초 |
| 카라멜라이징이 뭐야? | FREE_QUESTION | AI 답변 | 1 | 0 | 일반 지식 + 현재 단계 연결 · 화면 응답 약 2.7초 |
| 질문 뒤 `task-1` 필수 확인 → 단계 완료 | - | - | - | - | 다음 단계(wash-task-1)로 정상 진행 |

- 질문 7회 전후 `task-1` `task_revision` 1 그대로, 완료 목록·활성 단계 변화 없음.
- 실제 LLM 검증 호출 **3회 / 한도 5회**. 사전 답변(LLM 0회) 경로는 RDS에 published가 없어 실DB로는 확인 못 했고, 오프라인 테스트(K01~K04·K08·K20)로만 확인했습니다.
- 치킨 가라아게 화면 검증은 하지 않았습니다(같은 경로, LLM 한도 보존).

### 처리 시간 (분리 측정)
| 구간 | 측정 |
|---|---|
| 분류 + 조회 ID 결정 | 중앙값 0.03ms (6문장 × 200회, 로컬) |
| 도움말 DB 조회 | 이 PC → SSM 터널 → RDS: 쿼리만 338~377ms, 연결 포함 약 6.5초(터널 `localhost`가 IPv6 먼저 시도). **EC2 → RDS 시간은 측정 안 함** |
| LLM 응답 | Streamlit 화면 기준 2.7초(DB 0회)·8.6초(DB 1회 포함). 모델 단독 시간은 따로 재지 않음 |
| TTS | 이번 변경 범위 밖, 측정 안 함 |

## 7. Flutter 인계 계약 (김아현)

요청 (기존 그대로, 헤더만 선택 추가):
```
POST /v1/sessions/{session_id}/questions
Idempotency-Key: <탭마다 새 UUID, 선택>
{"question": "깍둑썰기가 뭐야?", "task_id": "MF-8-v3:task-1"}
```

응답 예시 (값이 없는 필드는 응답에 없음):
```json
{"answer": "깍둑썰기는 재료를 … 크기를 비슷하게 맞추면 익는 시간이 같아져요.", "state_changed": false,
 "intent": "PREP_HELP", "source": "dictionary", "help_id": "dice",
 "help": {"help_id": "dice", "title": "깍둑썰기", "description": "…", "steps": ["…"], "tips": ["…"]},
 "task_ids": ["MF-8-v3:task-1"]}
```
```json
{"answer": "레시피 기준으로 …", "state_changed": false, "intent": "FREE_QUESTION", "source": "llm", "task_ids": ["MF-8-v3:task-1"]}
```
```json
{"answer": "불길이 크거나 …", "state_changed": false, "intent": "SAFETY", "source": "safety"}
```
```json
{"answer": "좋아요. 화면에서 '단계 완료'를 눌러 확인해 주세요.", "state_changed": false, "intent": "DONE", "source": "recipe",
 "suggested_event": {"type": "task_completed", "task_id": "…", "task_revision": 3, "requires_user_confirmation": true}}
```
```json
{"answer": "지금은 답변을 가져오지 못했어요. 잠시 후 다시 물어봐 주세요.", "state_changed": false, "intent": "FREE_QUESTION", "retryable": true}
```

| 화면 규칙 | 내용 |
|---|---|
| 기존 코드 | `askQuestion`은 그대로 동작(`answer`만 읽음). 추가 필드는 선택 |
| 출처 표시 | `source`: dictionary="검수된 손질 도움말", recipe="현재 레시피 기준", llm="AI 답변", safety="안전 안내" |
| 도움말 | `help`가 있으면 제목·단계·팁 카드. `image_url`은 권리 확인된 이미지만 오며 지금은 항상 없음 → 기존 일러스트 또는 텍스트만 |
| 제안 이벤트 | `suggested_event`는 자동 실행 금지. 사용자가 "단계 완료"를 누를 때 기존 이벤트 API로 보냄 |
| 연타·재전송 | 응답 전 버튼 잠금, 탭마다 새 `Idempotency-Key`. 네트워크 재시도만 같은 키 |
| Task 이동 | 답을 받았을 때 화면 Task가 `task_ids`와 다르면 답만 보여 주고 상태 반영 없음(서버도 상태를 바꾸지 않음) |
| 실패 | 4xx/5xx·시간 초과면 "답변을 가져오지 못했어요"만 표시하고 조리·타이머는 그대로 |
| 도움말 버튼 | `preparationHelp()`는 EC2에서 `include_draft=true`가 403(PREPARATION_PREVIEW_DISABLED)이 되어 기존 대체 코드대로 published만 받음. **게시 전에는 도움말이 비어 보임** |
| 음성 | 기존 STT 결과 텍스트를 같은 API로 보냄. LLM 호출 수(텍스트 답변)와 STT/TTS 호출 수는 따로 기록 |

필수 확인(앱): 텍스트·음성 질문 전달, 일반 질문 LLM 답 수신, 칼질 질문 사전 답 수신(게시 후), 도움말 버튼, 답 이후 조리 계속, 질문 중 타이머·병행 유지, 이미지 없음·API 실패 시 정상 동작.

## 8. 결정이 필요한 사항

1. **draft 미리보기 차단(PR B 두 번째 커밋)**: 지시서 "일반 사용자 요청에서 draft 미리보기 불가"에 맞춰 EC2(`APP_ENV=dev`)에서 draft를 막았습니다. 병합하면 게시 전까지 앱 도움말이 비어 보입니다. 시연 일정상 되돌려야 하면 이 커밋만 빼면 됩니다.
2. **도움말 게시**: 1순위 3종(dice·mince·hand_safety) 사람 검수·승인 → 담당자가 SQL 실행. 게시 전에는 칼질 정의 질문도 LLM 답(1회)으로 갑니다.

## 9. 테스트 K01~K30

| ID | 결과 | 위치 |
|---|---|---|
| K01 깍둑썰기가 뭐야? | PASS (PREP_HELP, dice, LLM 0) | Agent `test_k01_k03_k04…`, Backend `test_k27…` |
| K02 깍뚝 썰기 알려줘 | PASS | `test_k02…`, `test_help_ids…` |
| K03 양파 채썰기는 어떻게 해? | PASS (julienne, CURRENT_STEP 아님) | `test_intent_order…`, `test_k01_k03_k04…` |
| K04 칼질할 때 손은 어떻게 잡아? | PASS (hand_safety) | 같음 |
| K05 카라멜라이징이 뭐야? | PASS (FREE, LLM 1, DB 0) · Streamlit 실호출 | `test_k05…` |
| K06 감자가 너무 크게 썰렸는데 어떻게 해? | PASS (FREE, slice 참고) | `test_intent_order…` |
| K07 다진 마늘을 넣는 단계 | PASS (mince 오탐 없음) | `test_k07…`, `test_help_ids…` |
| K08 원문 2cm 깍둑썰기 | PASS (레시피 문장 먼저) | `test_k08…` |
| K09 다음 단계가 뭐야? / 넘어가 줘 | PASS (설명 / 제안) · Streamlit | `test_k09…` |
| K10 병행·타이머 중 질문 | PASS (상태 동일) | `test_k10_k22…` |
| K11 published 0건·DB 실패 | PASS (LLM 대체) | Agent `test_k11_k12…`, Backend `test_k11_k12…`, Playground fetch |
| K12 draft만 존재 | PASS (사용자·모델 미노출) | 같음 |
| K13 불났어 / 손 베였어 | PASS (SAFETY, DB 0, LLM 0) | `test_k13…` 양쪽 |
| K14 요리 무관 질문 | PASS (Fake LLM 1회, 상태 유지). 실제 모델 문구는 미검증 | `test_k14…` |
| K15 공용 감지 규칙 | PASS (Backend 표 14건 동일) | `test_k15…`, 기존 `test_preparation_help.py` |
| K16 깍둑썰기했는데 너무 커 | PASS · Streamlit 실호출 | `test_k06_k16…` |
| K17 깍둑썰기 대신 채썰기 | PASS (두 도움말 1회 조회, 계획 불변) | `test_k17_k23…` |
| K18 게시 이후 반영 | PASS (fixture) | `test_k18_k19…` |
| K19 게시 취소 | PASS (fixture) | 같음 |
| K20 같은 사전 질문 반복 | PASS (LLM 0) | `test_k20…` |
| K21 이미지 없음 | PASS (텍스트만, 권리 확인 이미지만 반환) | `test_k21…` |
| K22 조회·LLM 실패 | PASS (상태 유지) | `test_k10_k22…`, Backend `test_k25…` |
| K23 두 손질법 비교 | PASS (LLM 1) | `test_k17_k23…` |
| K24 동일 질문 연타 | PASS (같은 키 재전송 LLM 0, 새 키는 답함) · 키 없는 연타는 Flutter 잠금 필요 | Backend `test_k24…` |
| K25 LLM 시간 초과 | PASS (안내, 재호출 없음, 상태 불변) | `test_k25…` 양쪽 |
| K26 질문 중 Task 변경 | PASS (질문 시점 revision으로만 제안) | `test_k26…` 양쪽 |
| K27 모바일 질문 API | PASS (TestClient로 Agent 답 반환). 실제 앱 미검증 | Backend `test_k27…` |
| K28 단계 그림·재계획 | PASS (기존 #256 테스트 전부 통과, `step_images` 미변경) | 전체 회귀 |
| K29 안전·진행·일반 질문 DB 0회 | PASS | `test_k29…`, Backend `test_k27…`·`test_k13…` |
| K30 타 사용자 세션 | PASS (404, LLM 0) | Backend `test_k30…` |

전체 회귀(로컬 venv, 외부 키·DB 비움): 기준 `f6365d3` 1591 passed / 18 skipped / 3 xfailed → PR B 브랜치 1665 passed / 18 skipped / 3 xfailed. 기존 테스트 삭제·기대값 변경 없음.

LLM·DB 호출 수 요약: Planning 추가 LLM 0회 · 기본 손질 질문(게시 후) LLM 0회 · 일반·상황별 LLM 1회 · 도움말 무관 요청 DB 0회 · 관련 도움말 조회 요청당 최대 1회 · Redis 0회 · 신규 캐시 없음 · 비의도적 상태 변경 0건.

## 10. 남은 항목 (동결 전)

| 항목 | 담당 | 상태 |
|---|---|---|
| PR A 병합 → PR B 리뷰·병합 | Agent → 김민 | 리뷰 요청 |
| EC2 배포 후 실서버 질문 API 확인 | 한부용·김민 | 미실행 |
| 1순위 도움말 사람 검수·승인·게시 SQL 실행 | 팀·담당자 | 미실행 |
| Flutter 출처·도움말 카드·Idempotency-Key·버튼 잠금 | 김아현 | 미착수 |
| 치킨 가라아게 Streamlit 질문 확인 | Agent | 미실행(필요 시) |
| 사전 답변 경로 실DB 확인 | Agent | 게시 후 가능 |
