# Recognition 웹 검색 Fallback 연결 및 검증 보고 (2026-12-10)

- 작업 브랜치: `claude/project-thread-8x47ja` (worktree `.worktrees/web-fallback`)
- 기준: Playground 브랜치 `ce95d78`(origin/feat/streamlit-agent-playground, 미병합) + `origin/main` `b88ffdf` 병합
- 원자료: `menu-request-live-after.json`(개선 후 실제 호출), `external-recipe-live-before.json`(개선 전 실제 호출), `t04-dish-photo-live.json`(T04 실제 음식 사진, 12/10 추가)
- 갱신(2026-12-10, 문서 전용): 웹 단계·전체 경로 시간과 토큰 증가율 구분, READY와 실제 조리 실행 구분, T04 결과 반영, 최종 지표 7건 기준으로 갱신, 5절 검증 건수 정정(4→3, 원자료 기준), 10절 배포 설정 확인 추가. 과거 원자료 JSON은 수정하지 않았다. 통합 보고서는 `../final/recognition-final-performance-report.md`
- 실행 환경: 로컬 Docker `oneshotcook-api-local`, 공용 DB 읽기 전용, Tavily·OpenAI 실제 호출, 가전 명령 없음, DB 쓰기 없음

## 1. TASK-0 연결 구조 확인

| 확인 항목 | 실제 코드 위치 | 현재 동작 | 개선 방법 | 수정 가능 여부 |
|---|---|---|---|---|
| Recognition 출력 계약 | `agent/recognition/schemas.py` `MenuRecognitionOutput` (`menu-recognition/v1`) | status `INGREDIENT_RESULT/CANDIDATES/NO_MATCH/LIMITED`. 메뉴명 필드 없음 | 계약 유지. `graph.recognize_menu_state`가 같은 실행의 graph state(query, method, rows)를 함께 반환 | 가능 (Agent) |
| NO_MATCH와 인식 메뉴명 전달 | `nodes.inspect_text` → state `query`, `dish.recognize_dish` → `dish_name` | NO_MATCH 출력에는 메뉴명이 없고 state에만 있음 | 공통 함수가 state의 `query`를 메뉴명으로 사용 | 가능 |
| 외부 레시피 전달 | `menu_plan.resolve_menu_source` → `external_recipe.find_external_recipe` | `planning_source`(ext- ID, version 1, 출처) 반환 | 그대로 재사용, DB 조회 결과(`title_rows`) 재사용 인자 추가 | 가능 |
| `/menu-plans` | `app/api/main.py:619`, `app/schemas/contracts.py:384` | `menu`(≤60), `servings`(1~4), `allow_external`(기본 True) 지원 | 변경 없음. 개선된 `find_external_recipe`를 자동으로 공유 | Backend: 수정 금지(불필요) |
| Flutter NO_MATCH 이후 | `frontend/assets/prototype_v7/navigation.js:848,1336` → `prototype_flow.dart:376` → `POST /menu-plans` | 사용자가 **"웹 레시피로 조리 계획 보기" 버튼**을 눌러야 호출(자동 아님). 요청 body에 allow_external 없음(기본 True) | 자동 호출은 Frontend 변경 필요 → 인수인계 | Frontend: 수정 금지 |
| 재사용 가능한 Agent 함수 | `entrypoints.run_menu_plan_preview`(앱), `run_menu_recognition_detailed`, `run_selected_menu_planning` | Streamlit은 Recognition만 호출 | 신규 `entrypoints.run_menu_request`(공통 경로) | 가능 |
| Recognition 예산 | `agent/recognition/runtime.py` `RecognitionLimits` | 30초, search/extract 0회 | **변경 없음** | — |
| 외부 레시피 예산 | `external_recipe.external_runtime` | 개선 전: 60초, search 1, extract 1, 문서 2, LLM 2 | `ExternalRecipeLimits`: 60초, search ≤2, extract 호출 ≤3, 문서 ≤6(기본 4 + Advanced 2), 구조화 LLM ≤3 | 가능 (Agent 내부) |
| Celery 시간 제한 | `app/workers/broker.py:30` menu_plan soft 290s / hard 300s | 외부 60s + Planning 예산 | 실측 최대 웹 27.9s + Planning 60.0s ≈ 89s → 여유 있음 | 변경 불필요 |
| 웹 검색 중복 가능성 | 앱: 음식 사진 작업(`jobs.recognize_dish`)은 웹 검색 없음, `/menu-plans` 1회 | 버튼을 다시 누르면 요청마다 새 검색(요청 간 캐시 없음) | Agent 공통 경로는 요청당 DB 제목 조회 1회·웹 검색 1회 | 앱 재클릭 중복 방지는 Frontend/Backend 영역 |

## 2. 실행 흐름

수정 전: Streamlit 텍스트/사진 → `run_menu_recognition_detailed` → NO_MATCH에서 종료(웹 검색 경로 없음). 앱은 사용자가 버튼을 눌러야 `/menu-plans` → `resolve_menu_source` → `find_external_recipe`(후보 2건만 basic 추출).

수정 후(Agent 공통 경로 `run_menu_request`, `menu-request/v1`):

1. 완성 음식 사진이면 `recognize_dish` (retake/unclear면 종료, DB·웹 0회)
2. Recognition Graph 1회 (`menu-recognition/v1` 출력 그대로)
3. 판단
   - 후보 중 같은 메뉴(제목·등록 별칭, `title_order ≤ 1`) → `DB_MATCH`, 웹 0회
   - 사진의 복합 메뉴이고 구성 요리가 DB에 있음 → `COMPONENT_DISHES`(기존 `video_link.db_lookup` 정책), 웹 0회
   - 문장 조건으로 DB 레시피가 제외됨 → 자동 웹 검색 안 함(조건 미검증 레시피 방지)
   - 특정 메뉴인데 같은 메뉴 없음 → `resolve_menu_source`(Recognition의 제목 조회 결과 재사용) → 웹 허용 시 `find_external_recipe`
   - 재료·추천·범위 외·LIMITED → 기존 결과 그대로, 웹 0회
   - DB 장애 → `RecognitionTemporaryError(CATALOG_UNAVAILABLE)`, 웹 0회
4. 외부 레시피 탐색: 정확한 메뉴명 검색 → 제목 관련성 확인(최대 6후보) → 관련 후보 basic 추출(최대 4) → 계량 줄이 부족한 본문은 LLM에 보내지 않음 → 관련성·본문 점수 순으로 구조화·원문 검증 → 실패 시 다음 후보 → 본문이 누락·부족한 관련 후보만 Advanced 추출(최대 2) → 그래도 없으면 등록 별칭 또는 재표현으로 2번째 검색 → 검증 통과 즉시 종료

## 3. 기능 검증 (실제 호출, 개선 후)

| 테스트 | 인식 | DB 결과 | 웹 검색 | 레시피 확보 | Planning | 실패 사유 |
|---|---|---|---|---|---|---|
| T01 카레라이스 | 텍스트 | CANDIDATES (MF-8-v1, 같은 메뉴) | 0회 | DB 레시피 | — | — |
| T02 완자전 | 텍스트 | NO_MATCH | 1회 | FOUND (네이버 블로그, 재료 22·단계 9) | LIMITED | 기준 인분 없음, 자동 생성 근거 검증 실패 |
| T03 완자전 만드는 법 알려줘 | 문장 의도 MENU (LLM 1회) | NO_MATCH | 1회 | FOUND (T02와 같은 페이지) | BLOCKED | 기준 인분 없음, 가열 확인 불가·안전 검증 실패 |
| T05-1 동그랑땡 | 텍스트 | CANDIDATES (김치·콩비지동그랑땡, 같은 메뉴 아님) | 1회 | FOUND (만개의레시피, 16·10, 4인분) | LIMITED | 자동 생성 근거 검증 실패 |
| T05-2 감바스 | 텍스트 | NO_MATCH | 1회 | FOUND (10·4, 4인분, 일부 분량 미확인) | **READY** (execution_ready=true) | — |
| T05-3 마파두부 | 텍스트 | CANDIDATES (마파두부덮밥, 같은 메뉴 아님) | 1회 | FOUND (20·10) | LIMITED | 기준 인분 없음, Planning 60초 도달 |
| T05-4 에그인헬 | 텍스트 | NO_MATCH | 1회 | FOUND (10·7, 1인분) | LIMITED | 자동 생성 근거 검증 실패 |
| T06 감자, 양파, 돼지고기 | 재료 목록 → 추천 | CANDIDATES (감자탕 등) | 0회 | — | — | — |
| T17 치킨 가라아게 카레 (사진 경로, **메뉴명 주입**) | 주입 | 전체명 NO_MATCH → 구성 요리 치킨 가라아게·카레라이스 | 0회 | — | — | — |
| T19 완자전, 외부 검색 끔 | 텍스트 | NO_MATCH | 0회 | NOT_FOUND (`DB_NOT_REGISTERED`) | — | 외부 검색 비활성화 |
| T04 미등록 완성 음식 사진 (실제 Vision, 12/10 추가) | Vision `identified` "닭고기 브로콜리 덮밥" (3.8초) | NO_MATCH, 구성 요리 조회 해당 없음 | 1회 (문서 6 = 기본 4 + Advanced 2, LLM 3, 30.5초) | **INSUFFICIENT** | 미실행 | `BODY_INCOMPLETE`, `CALL_LIMIT_REACHED` (원문 검증 실패 3, 본문 부족 1, 미시도 1) |

Mock·단위 테스트로 확인한 분기(실제 외부 호출 아님): T07 재료 사진(공통 경로 미사용, 기존 테스트), T08 재촬영·판단 불가(DB·웹 0회), T09 상위 후보 본문 누락 → 다음 후보, Advanced 선별 추출, T10 모든 후보 실패 시 상한 내 종료(LLM 3, 문서 ≤6, 후보 6), T13 DB 오류 → 오류(웹 0회), T14 Streamlit 재렌더·선택 시 재호출 0회(AppTest), T15 기존 Recognition 계약·회귀, T18 시간 초과 → `EXTERNAL_DEADLINE`, T19 비활성화.

실행 후 수정한 표시 항목 2건(재측정하지 않음): ① T19의 decision 표기를 `WEB_FALLBACK`에서 `NO_FALLBACK / EXTERNAL_SEARCH_DISABLED`로 정정(단위 테스트로 확인), ② `failure_reasons`에서 시도하지 않은 후보(`not_tried`)를 제외. 원자료 JSON은 수정 전 표기 그대로입니다.

## 4. 성능 및 비용

| 지표 | 값 (분자/분모) |
|---|---|
| 자동 웹 검색 실행율 (DB에 같은 메뉴 없는 특정 메뉴, 웹 허용) | 7/7 실행 (T02·T03·T05×4·T04. 고유 메뉴 6) |
| DB MATCH에서 불필요한 웹 검색 | 0/1 (T01) |
| 재료·추천·복합 메뉴에서 웹 검색 | 0/2 (T06, T17) |
| 레시피 확보율 (실행 기준) | 6/7 FOUND (T04 INSUFFICIENT). 고유 메뉴 기준 5/6 |
| 레시피 확보율 (같은 5개 메뉴, 개선 전 → 후) | 4/5 → 5/5 (완자전 INSUFFICIENT → FOUND) |
| 동일 메뉴 일치 (코드 검증: 제목/원문 메뉴명 일치) | 6/6. 사람 검수 NOT_MEASURED |
| 필수 정보 확보 (재료 ≥3, 계량 ≥2, 단계 ≥2) | 6/6 |
| 기준 인분 원문 확보 | 3/6 (동그랑땡 4, 감바스 4, 에그인헬 1) |
| Planning 전달 성공 (계약 오류 없이 계획 반환) | 6/6 |
| READY 판정율 | 1/6 (LIMITED 4, BLOCKED 1). 측정 당시 Planning 코드 b88ffdf |
| 실제 Cooking 실행 가능 | 0/6. 외부 레시피 계획은 READY여도 `executable=false` 미리보기라 조리 세션을 시작할 수 없음 (계약상) |
| 같은 요청 내 중복 호출 | DB 제목 조회 1회/요청, 웹 검색 1회/요청, Streamlit 재렌더 재호출 0 |
| Advanced 추출 실제 발생 | 1/7 (T04, 문서 2건). 나머지는 Mock으로 검증 |
| 호출 상한 내 종료 (실제) | 7/7. 상한 도달은 1/7 (T04: LLM 3·문서 6 상한에서 `CALL_LIMIT_REACHED`로 종료) |

| 비교 (같은 5개 메뉴) | 개선 전 | 개선 후 |
|---|---|---|
| 확보 | 4/5 | 5/5 |
| Tavily search / extract 호출 | 5 / 5 | 5 / 5 |
| 추출 문서 수 | 10 | 19 |
| 구조화 LLM 호출 | 6 | 5 |
| 입력 토큰 | 13,451 | 15,085 (+12.1%) |
| 출력 토큰 | 5,427 | 5,690 (+4.8%) |
| 전체 토큰 | 18,878 | 20,775 (약 +10.1%) |
| 웹 단계 시간 평균 / 최대 (같은 범위) | 20.8s / 25.4s | 22.5s / 27.9s (+1.7s) |
| 전체 경로 시간 평균 / 최대 | NOT_MEASURED (공통 경로 없음) | 22.9s / 28.6s |

- 웹 단계(`resolve_menu_source`) 시간: 웹 실행 6건 평균 22.7s, T04 포함 7건 평균 23.8s, 최대 30.5s(T04).
- 전체 경로 시간(Vision·Recognition 포함): 웹 실행 6건 평균 23.7s, T04 포함 7건 평균 25.6s, 최대 36.6s(T04).
- 개선 전후 비교는 웹 단계끼리만 한다(20.8s → 22.5s, +1.7s). 전체 경로는 개선 전 값이 없다.
- Planning 17.7s~60.0s(평균 44.2s)는 위 시간에 포함되지 않는다.
- 비교 조건 차이: 개선 전은 `resolve_menu_source`만, 개선 후는 Recognition 포함 전체 경로. 검색 결과는 시점에 따라 달라짐.
- 미측정: 사람 기준 동일 메뉴 검수, T04 메뉴명 정답 여부(사람 검수 필요), 독립 평가셋(이번 메뉴는 개발용 사례), Cooking 실제 시작, Vision 토큰(통계에 집계되지 않음).

### T04 실제 음식 사진 검증 (2026-12-10, 코드 f2dc3c5, 1회)

- 입력: 사용자가 스레드에 첨부한 음식 사진 1장(출처 미확인, SHA256 `d1629a8f…`, Git 미포함). 밥을 곁들인 닭고기·브로콜리 플레이트.
- 경로: `run_menu_request({'kind': 'DISH_PHOTO'})` → `recognize_dish`(gpt-4.1-mini) → Recognition Graph → 구성 요리 조회 → `resolve_menu_source` → `find_external_recipe`.

| 검증 항목 | 결과 |
|---|---|
| 실제 Vision 호출 | 수행 완료 (`identified`, "닭고기 브로콜리 덮밥", 3.8초) |
| DB 미등록 확인 | 성공 (NO_MATCH, 후보 0, 구성 요리 조회 0건) |
| 자동 웹 검색 전환 | 성공 (`WEB_FALLBACK`, `NO_IDENTICAL_DB_MENU`) |
| Advanced 추출 실제 실행 | 성공 (2건 실행, 본문은 여전히 부족) |
| 호출 상한 내 종료 | 성공 (검색 1, 추출 요청 2, 문서 6, LLM 3, 30.5초 < 60초) |
| 레시피 확보 | **실패** (`INSUFFICIENT`) |
| 메뉴명 정답 여부 | 사람 검수 필요 (NOT_VERIFIED) |
| Planning | 미실행 (레시피 없음) |
| 전체 응답시간 | 36.6초 (Vision 3.8 + Recognition 1.0 + 구성 요리 0.8 + 웹 30.5) |

후보별 처리 (검색 1회, 후보 5건 모두 "닭고기 덮밥" 계열, 제목 관련성 `MODIFIER_UNSUPPORTED`):

| 후보 | 결과 |
|---|---|
| 브로콜리 닭가슴살 현미덮밥 (tistory) | 기본 추출 본문 부족 → Advanced 추출 → 여전히 부족 (`body_incomplete`) |
| 닭고기덮밥 레시피 (tistory) | 구조화 후 원문 검증 실패 |
| 닭고기덮밥 · 오야꼬동 (네이버 블로그) | 구조화 후 원문 검증 실패 |
| 닭고기 덮밥 (우리의식탁) | 구조화 후 원문 검증 실패 |
| 닭고기 덮밥 · 오야꼬동 (만개의레시피) | 상한 도달로 미시도 |

- 실패 원인(판단): Vision이 붙인 일반화된 이름("닭고기 브로콜리 덮밥")과 같은 이름의 레시피가 웹에 드물고, 상위 후보가 수식어(브로콜리)가 빠진 다른 요리(오야꼬동 등)였다. 정책대로 다른 요리를 같은 메뉴로 반환하지 않았다.
- 개선 가능성(구현하지 않음): 사진 메뉴명을 사용자가 확인·수정한 뒤 검색, 수식어를 뺀 상위 메뉴명으로 검색할지 사용자에게 묻기. 둘 다 정책·화면 결정이 필요한 사항이라 인수인계로 남긴다.

## 5. Planning 결과 분류 (READY 외)

| 분류 | 건수 | 내용 |
|---|---|---|
| 인분 | 3 | `BASE_SERVINGS_MISSING` (원문에 기준 인분 없음, 생성하지 않음) |
| 검증 | 3 | `AUTOGEN_SOURCE_VALIDATION` (자동 생성 계획의 원문 근거 검증 실패: T02, T05-1, T05-4). 12/10 갱신: 처음 4로 적었으나 원자료 기준 3건 |
| 안전 | 1 | `RAW_FOOD_WITHOUT_HEAT`, `SAFETY_MEASUREMENT_MISSING` (T03) |
| 기타 | 1 | `EXTERNAL_DEADLINE` (Planning 60초 예산 도달, T05-3) |
| 원문 데이터 / 가전 / 계약 | 0 | — |

같은 레시피(T02, T03)가 LIMITED와 BLOCKED로 갈린 것은 Planning 자동 생성 LLM 결과의 변동입니다. Planning은 이번 작업에서 수정하지 않았고 LIMITED·BLOCKED를 승격하지 않았습니다. READY(감바스)도 Backend 세션 계약을 통한 실제 Cooking 시작은 실행하지 않았습니다(NOT_MEASURED).

## 6. 기존 Recognition 성능 보존 (TASK-5)

`docs/evidence/recognition/final/recognition-final-report.md`의 결과(28번 RETAKE 2/5→4/5, 추천 Top-1 7/22→19/22 등)는 재실행하지 않았습니다. 이번 변경은 Recognition Graph 노드·추천 필터·점수·정렬·인기도를 바꾸지 않았고(graph.py는 state 반환 함수 추가만), 관련 회귀 173건과 Backend 계약 테스트 53건이 통과했습니다. 회귀 통과 수는 AI 정확도가 아닙니다.

## 7. 링크 입력 (TASK-6)

YouTube 링크는 기존 `video_link` 경로 그대로이며 공통 경로에 넣지 않았습니다(사용자 지정 원본을 다른 레시피로 대체하지 않음). 일반 레시피 URL 입력은 현재 Agent 진입점이 없어 미지원 그대로입니다.

## 8. 앱 연동 및 인수인계

| 항목 | 상태 |
|---|---|
| `/menu-plans`의 메뉴명·allow_external | 지원 (Backend 수정 불필요) |
| 개선된 외부 레시피 탐색의 앱 반영 | 코드상 자동 반영 (`/menu-plans` → `find_external_recipe`). 실제 앱·배포 환경 실행은 미확인 |
| Flutter NO_MATCH 이후 | 사용자 버튼으로 `/menu-plans` 호출. **자동 전환은 Frontend 수정 필요** (담당: Frontend, 파일 `frontend/assets/prototype_v7/navigation.js` `renderDishPhotoCandidates`/`offerMenuPlan`) |
| 문장·텍스트 입력의 웹 fallback | 앱은 `run_menu_request`를 호출하지 않음. 앱 문장 입력 NO_MATCH 이후 버튼 제공 여부는 이번에 실행 확인하지 않음. 자동 연결이 필요하면 Backend가 공통 경로를 호출하도록 연결 (담당: Backend·Frontend, 검증: 문장 "완자전 만드는 법 알려줘" → 웹 레시피 미리보기) |
| Celery 시간 제한 | 충족 (실측 ≈ 89s < 290s) |
| Streamlit 검증과 앱 검증 차이 | Streamlit은 Agent 함수를 직접 호출. 앱은 Celery·Backend 스키마(`MenuPlanPreview`, extra 허용)를 거침 → 배포 환경에서 `/menu-plans` 1회 확인 필요 |
| 담당자 검증 방법 | dev에서 완성 음식 사진(DB 미등록) → 버튼 → 미리보기에 출처 URL·재료·단계 표시, 작업 시간 < 290s |

## 9. 병합 준비 확인 (2026-12-10 17시 KST)

| 항목 | 결과 |
|---|---|
| 최신 origin/main(446a60d, #139·#140 포함) 병합 | 충돌 없음 |
| 병합 후 관련 회귀 | Recognition·외부 레시피·앱 미리보기·공통 경로·Playground·영상 adapter + Backend 계약 223 passed, CI 기준 ruff(E9,F63,F7,F82) 통과 |
| 금지 영역 변경 | `backend/app`, `frontend`, `agent/planning`, `agent/cooking`, `cooking_panel.py`, `video_panel.py`, Docker·CI·`.env` 변경 0건 |
| Playground 의존 | PR이 Playground 커밋 ce95d78(PR 없음, origin/feat/streamlit-agent-playground)을 포함. 이 PR이 병합되면 Playground 브랜치는 main에 포함된 상태가 되며, 이후 Playground 작업은 최신 main을 병합해 이어가면 됨 |

### 사진 검증 기록 구분

| 항목 | 상태 | 근거 |
|---|---|---|
| 사용자 직접 확인 | 최신 Streamlit에서 웹 검색 Fallback 정상 동작 확인 (주원, 12/10) | 사용자 보고. 사용한 입력 종류·사례·화면 기록은 이 보고서에 첨부되지 않음 |
| 실제 음식 사진 Vision → 웹 Fallback (T04) | 12/10 병합 후 실제 1회 실행 (3절 T04). Vision·자동 웹 전환·Advanced 추출 확인, 레시피 확보 실패 | 병합 시점에는 미실행이었고, 사용자가 사진을 첨부한 뒤 실행했다 |

### Backend·Frontend 연동 사항

| 담당 | 필요 사항 | 필수 여부 | 검증 방법 |
|---|---|---|---|
| Backend | 없음. `/menu-plans` → `run_menu_plan_preview` → `find_external_recipe`가 개선된 탐색을 그대로 사용. `MenuPlanPreview`는 extra 허용이라 새 필드(`candidates`, `failure_reasons`)와 호환 | 필수 아님 | dev에서 `POST /v1/menu-plans {"menu":"완자전","servings":2}` → `source_status=FOUND`, `external_source.url` 존재, 작업 시간 < 290s |
| Backend | 텍스트·문장 입력도 NO_MATCH 뒤 자동으로 웹 레시피를 받으려면 `run_menu_request`(menu-request/v1) 호출 경로 추가 | 선택(기능 확장) | 문장 "완자전 만드는 법 알려줘" → 웹 레시피 미리보기 |
| Frontend | 음식 사진 NO_MATCH 뒤 현재는 "웹 레시피로 조리 계획 보기" 버튼으로 `/menu-plans` 호출. 자동 전환을 원하면 `navigation.js`의 `renderDishPhotoCandidates`/`offerMenuPlan`에서 버튼 대신 자동 호출 | 선택 | DB 미등록 음식 사진 → 버튼 없이 미리보기 표시, 재진입 시 중복 요청 없음 |
| Frontend | 버튼 재클릭 시 요청마다 웹 검색이 다시 실행됨(요청 간 캐시 없음). 진행 중 버튼 비활성화 권장 | 권장 | 연속 클릭 시 `/menu-plans` 1회만 전송 |
| 공통 | 외부 레시피는 사람 검수 전 스냅샷(`external_unreviewed`, DB 미저장). READY여도 미리보기(`executable=false`) | 정보 | — |

## 10. 배포 설정 확인과 정정 (2026-12-10 문서 갱신)

9절의 "Backend 필수 변경 없음"은 **코드** 기준이다. 저장소의 배포 설정을 다시 확인한 결과는 다음과 같다(설정 변경은 하지 않았다).

| 확인 항목 | 저장소 기준 상태 | 영향 |
|---|---|---|
| `AGENT_MENU_PLANNING` | `backend/compose.yaml`·`compose.ec2.yaml`에 없음 (기본 꺼짐) | dev에서 `/v1/menu-plans`가 503 `FEATURE_DISABLED`를 돌려줄 것으로 예상 |
| `TAVILY_API_KEY` | 두 compose 파일 모두 컨테이너에 넘기지 않음 | 플래그를 켜도 외부 검색이 `UNAVAILABLE`로 끝날 것으로 예상 |
| `TEXT_RECOGNITION_ENABLED`, `VIDEO_LINK_RECOGNITION_ENABLED` | 없음 (기본 꺼짐) | 앱 문장 입력은 제목 검색으로 대체, 링크 분석은 503 안내 |
| `PLANNING_LLM_MODEL` | `gpt-4.1-mini` (compose.ec2) | 이번 실측은 `gpt-6.1-terra`. dev와 모델이 달라 결과가 다를 수 있음 |

실제 EC2의 환경(인프라 저장소·호스트 설정)은 이 저장소에서 확인할 수 없어 **NOT_VERIFIED**다. dev에서 웹 레시피 미리보기를 쓰려면 배포 담당이 위 두 항목을 넣어야 한다. 이 작업은 승인 절차를 따른다. 상세 절차는 `../final/recognition-final-handoff.md`에 있다.
