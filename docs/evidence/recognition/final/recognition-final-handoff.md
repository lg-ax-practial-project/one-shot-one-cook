# Recognition 최종 서비스 연동 상태 및 인수인계서 (2026-12-10)

- 분석 기준: `main` **36e62ef** (Recognition 코드는 PR #138 병합 커밋 f2dc3c5와 같음, 이후 변경은 CI 알림 workflow뿐)
- main CI: f2dc3c5·36e62ef 모두 success
- 확인 방법: 최신 main 소스 코드 읽기와 기존 실행 기록. 이번 문서 작업에서 새로 실행한 API·LLM·Vision·Tavily 호출은 0건
- 상태 표기
  - 코드 연결: CONNECTED / PARTIAL / NOT_CONNECTED / NOT_VERIFIED
  - 실제 실행: PASSED / FAILED / NOT_MEASURED (기존 기록이 있는 것만 PASSED)
- 팀원 개발용 압축 계약(확정/협의 구분, 결과 분기, Planning 전달)은 `recognition-integration-contract.md`에 있다. 이 문서는 그 근거다.
- 12/10 분류: 메뉴명·완성 음식 사진의 같은 메뉴 정책 우회(3절 3·6번)는 **필수 연동 항목**이다. 웹 자동 전환·문장 NO_MATCH 웹 안내는 권장 항목이다.
- 수정 금지 확인: Recognition·Planning·Cooking·Backend·Frontend·Streamlit 구현, API·DB 계약, 배포·환경 설정은 이 문서 작업에서 바꾸지 않았다.

## 1. 현재 main에 반영된 Recognition 기능

| 기능 | 위치 | 반영 PR |
|---|---|---|
| Recognition Graph (TEXT·IMAGE·INGREDIENTS·RECOMMEND·MENU_ID) | `backend/agent/recognition/graph.py`, `nodes.py`, `recommendation_nodes.py` | #43, #77, #119 |
| 재료 사진 Vision (관찰·분기 분리, 재촬영) | `agent/recognition/service.py`, `vision.py` | #51, #107, #119 |
| 완성 음식 사진 메뉴명 관찰 | `agent/recognition/dish.py` `recognize_dish` | #109, #119 |
| 재료 기반 추천 (역할·필수·적합도·조건) | `recommendation_*.py`, `quality.py`, `search_policy.json` | #117, #119 |
| 문장 의도·조건 (제외·알레르기·안 매운) | `nodes.inspect_text`, `text_conditions` | #119, #134 |
| 공유 YouTube 영상 → 같은 메뉴/구성 요리 | `agent/recognition/video_link.py` | #119, #134 |
| DB 미등록 메뉴 외부 레시피 (`resolve_menu_source` → `find_external_recipe`) | `agent/recognition/menu_plan.py`, `external_recipe.py` | 앱 미리보기 #119 이전, 탐색 개선 #138 |
| Agent 공통 경로 `run_menu_request` (`menu-request/v1`) | `agent/recognition/menu_flow.py` | #138 |
| Streamlit Agent 테스트 탭 | `backend/playground/recognition_panel.py`, `menu_source_view.py` | #138 (Playground 커밋 포함) |

## 2. 주요 Agent 진입점 (`backend/agent/entrypoints.py`)

| 함수 | 계약 | 호출하는 곳 (main 기준) |
|---|---|---|
| `run_ingredient_recognition(data)` | `ingredient-recognition/v1` | Backend Celery `jobs.recognize_ingredients` (재료 사진) |
| `run_menu_recognition_detailed(data)` | `menu-recognition/v1` | Backend `text_recognition._run` (문장), `recommendations.execute` (재료 추천), Streamlit |
| `run_video_link_recognition({'url'})` | `video-link-recognition/v1` | Backend Celery `jobs.recognize_link` |
| `run_menu_plan_preview(data)` | `menu-plan-preview/v1` (실행 불가 미리보기) | Backend Celery `jobs.menu_plan_preview` (`/v1/menu-plans`) |
| `run_menu_request(data, allow_external=True)` | `menu-request/v1` | **Streamlit과 평가 스크립트만.** Backend는 호출하지 않음 |
| `run_selected_menu_planning(data)` | Planning `run_plan_detailed` | Streamlit, 평가 스크립트 |
| `agent.recognition.dish.recognize_dish(image_ref)` | `DishObservation` | Backend Celery `jobs.recognize_dish` (직접 import) |

## 3. 입력 유형별 실제 호출 경로와 연동 상태표

경로 표기: Frontend(`frontend/lib/prototype/prototype_flow.dart` 핸들러, `frontend/lib/share/menu_recognition_api.dart`) → Backend(`backend/app/api/main.py`) → Agent.

| # | 입력 및 기능 | Frontend 호출 위치 | Backend API | Agent 함수 | 최신 로직 사용 | 코드 연결 상태 | 실제 실행 검증 | 후속 작업 및 담당 |
|---|---|---|---|---|---|---|---|---|
| 1 | 재료 사진 | `photoMenu` → `submitIngredientPhoto` | `POST /v1/menu-recognitions` (multipart `kind=ingredients_photo`) → Celery | `run_ingredient_recognition` | 예 (관찰·분기 분리) | CONNECTED (`RECOGNITION_VISION_PROVIDER` 설정 시, dev compose에 `openai` 있음) | PASSED: 흐린 사진 재촬영 2종 (로컬 E2E 12/10). 정상 재료 사진 앱 흐름은 NOT_MEASURED | 없음. 정상 사진 1회 확인 (QA) |
| 2 | 재료 목록 → 추천 | `recommend` → `submitRecommendation` | `POST /v1/recommendations` | `run_menu_recognition_detailed({'kind':'RECOMMEND'})` | 예. 단 역할 모드 HEURISTIC·인기도 OFF·LLM 검토 OFF (기본값, dev 미설정) | CONNECTED | PASSED: 재료 3개 추천 5개 4.0초 (로컬 dev 서버, 9617bb6) | STRICT 적용은 CP-1 적재·플래그 승인 후 (데이터·총괄) |
| 3 | 메뉴명 텍스트 | `searchMenu` (문장이 아니면) → `getCatalogRecipes` | `GET /v1/catalog/recipes?q=` | 없음 (`app/repositories/catalog.recipes` 제목 부분 일치 + 별칭) | 아니오 (Recognition의 "같은 메뉴" 규칙 미사용) | PARTIAL | PASSED: 카레라이스 검색·선택 (로컬 E2E) | **필수 연동.** 부분 일치 결과(예: 동그랑땡 → 김치동그랑땡)가 같은 메뉴처럼 보임. 연동 계약서 2.2 A (Backend·Frontend) |
| 4 | 자연어 메뉴 지정 | `searchMenu` (`isMenuSentence`) → `recognizeText` | `POST /v1/recognitions/text` (동기, `TEXT_RECOGNITION_ENABLED`) | `run_menu_recognition_detailed({'kind':'TEXT'})` | 예 | PARTIAL (NO_MATCH 뒤 웹 레시피 안내 없음. 503이면 제목 검색으로 대체) | PASSED: 6개 문장 (로컬, 12/10). dev는 플래그 미설정 → NOT_VERIFIED | 6.2절 (Backend·Frontend) |
| 5 | 자연어 재료 추천 | 4와 같음 | 4와 같음 | 같은 TEXT 경로 → 추천 노드 | 예 | CONNECTED (플래그 켰을 때) | PASSED: "닭고기로 안 매운 요리 추천해줘" 9.2초 (로컬) | dev 플래그 켜기 (배포·총괄) |
| 6 | 완성 음식 사진 | `photoMenu` → `submitDishPhoto` → `_lookupDishRecipes` | `POST /v1/menu-recognitions` (`kind=dish_photo`) → Celery `jobs.recognize_dish` → 앱이 `GET /v1/catalog/recipes`로 메뉴명마다 조회 | `recognize_dish` (메뉴명만). Recognition Graph·`run_menu_request` 미사용 | 부분 (Vision은 최신, DB 조회·구성 요리 분리는 앱 문자열 규칙) | PARTIAL | 흐린 음식 사진 재촬영 PASSED (로컬). 실제 음식 사진의 앱 흐름은 NOT_MEASURED. Agent 직접 T04는 레시피 확보 실패 | **필수 연동.** 연동 계약서 2.2 B (Backend·Frontend) |
| 7 | DB에 있는 특정 메뉴 | 3과 같음 | 3과 같음 | 없음 | 아니오 (제목 검색) | CONNECTED (결과 표시) | PASSED (카레라이스·치킨 가라아게 로컬 E2E) | 없음 |
| 8 | DB 미등록 메뉴 NO_MATCH | 메뉴명: `offerMenuPlan` 대화상자. 문장: 안내 문구만. 음식 사진: 카드 + 버튼 | 3·4·6 | 3·4·6 | 입력마다 다름 | PARTIAL (문장 입력은 웹 안내 없음) | PASSED: 짜장면 → 웹 미리보기 제안 (로컬, 9617bb6). "마라샹궈 만들고 싶어" → NO_MATCH (로컬 12/10) | 6.2절 |
| 9 | 웹 레시피 검색 | `menuPlanPreview` (사용자가 "웹 레시피로 조리 계획 보기"를 눌러야 실행) | `POST /v1/menu-plans` | `run_menu_plan_preview` → `find_external_recipe` | 예 (#138 탐색 개선 자동 반영) | PARTIAL (수동 실행만. 자동 실행은 Agent `run_menu_request`에만 있음) | 수동 버튼 PASSED (짜장면 85.5초, #138 이전 코드). #138 이후 앱 실행 NOT_MEASURED | 6.1·6.3절 |
| 10 | `/menu-plans` 외부 레시피 | 9와 같음 | `POST /v1/menu-plans` → Celery `menu_plan` | `plan_menu` → `resolve_menu_source` → `find_external_recipe` → `run_plan_detailed` | 예 | CONNECTED (코드). dev 배포는 `AGENT_MENU_PLANNING`·`TAVILY_API_KEY` 미전달로 동작하지 않을 것으로 예상 (NOT_VERIFIED) | 로컬 PASSED (#138 이전). dev NOT_MEASURED | 5.3절 (배포) |
| 11 | 복합 메뉴 후보 | 링크: `link` → 결과 `candidates`만 표시. 음식 사진: 앱이 `_dishSeparator`로 이름을 나눔 | 링크: `MenuResult.candidates`, `lookup_basis`. 음식 사진: 없음 | 링크: `video_link` 구성 요리. 음식 사진: 없음 (Agent의 `COMPONENT_DISHES`는 Streamlit만) | 링크 예, 음식 사진 아니오 | PARTIAL | 링크 PASSED (치킨 가라아게 / 카레, 로컬). 음식 사진 복합 메뉴 NOT_MEASURED | 6.1절 |
| 12 | YouTube 링크 | `link` → `submitLink` | `POST /v1/menu-recognitions` (JSON `kind=link`, `VIDEO_LINK_RECOGNITION_ENABLED`) | `run_video_link_recognition` | 예 | CONNECTED (플래그 켰을 때) | PASSED: 김치볶음밥 EXACT_MENU 6.06초 (로컬 E2E). dev NOT_VERIFIED | dev 플래그 (배포·총괄) |
| 13 | 추천 더 보기·메뉴 선택 | `recommendMore` → `getRecommendationPage`, 선택 후 S04 | `GET /v1/recommendations/{set_id}?cursor=` | 저장된 추천 세트 페이지 (재계산 없음) | 예 | CONNECTED | PASSED: 10개 중복 없음, 7번째 후보 선택 (로컬, 9617bb6) | 없음 |
| 14 | Recognition 결과 → Planning | DB 레시피: `createDetailedPlan` → `createMeal`. 외부 레시피: 미리보기만 | `POST /v1/sessions` (`guide_mode=detailed`, `auto_generate=true`). 외부: `/v1/menu-plans` (`executable=false`) | `detailed_planning.run` → Agent Planning. 외부: `plan_menu` | 예 | DB 레시피 CONNECTED. 외부 레시피는 PARTIAL (조리 시작 불가, 계약상 의도) | DB: 카레라이스·가라아게 READY → 조리 완료 PASSED (로컬 E2E). 외부: Agent 직접 6/6 전달 (Planning 코드 b88ffdf 시점) | 7절 (Planning) |

### 3.1 반드시 확인할 사항에 대한 답

| 질문 | 답 (근거) |
|---|---|
| `/menu-plans`가 개선된 `resolve_menu_source`·`find_external_recipe`를 쓰는가 | 예. `jobs.menu_plan_preview` → `run_menu_plan_preview` → `app_planning.menu_plan_preview` → `menu_plan.plan_menu` → `resolve_menu_source` → `find_external_recipe` (`ExternalRecipeLimits`). Backend 코드 변경 없이 반영됨 |
| 음식 사진 NO_MATCH 뒤 웹 검색은 자동인가 | **수동.** `navigation.js` `renderDishPhotoCandidates`가 레시피 없는 이름에 "웹 레시피로 조리 계획 보기" 버튼을 붙인다 |
| 메뉴명·자연어 입력이 `run_menu_request`를 쓰는가 | **아니오.** 메뉴명은 카탈로그 제목 검색, 문장은 `run_menu_recognition_detailed`. `run_menu_request`는 Streamlit과 평가 스크립트만 쓴다 |
| 재료 사진·재료 목록 추천이 최신 정책을 쓰는가 | 예 (`/v1/recommendations` → RECOMMEND 노드). 단 운영 기본값은 HEURISTIC·인기도 OFF·LLM 검토 OFF. 평가 최종안(STRICT)과 다르다 |
| 복합 메뉴 후보가 기존 계약으로 전달되는가 | 링크는 `MenuResult.candidates`(최대 10)·`lookup_basis=COMPONENT_DISHES`로 전달. 음식 사진은 Backend가 메뉴명만 주고 앱이 이름을 나눠 검색한다 |
| 외부 레시피가 Planning에 전달될 수 있는가 | Agent 안에서는 예 (`InlineRecipeRepository`, `ext-` ID, version 1). 앱에서는 미리보기(`executable=false`)까지만. 조리 세션 시작은 DB 레시피만 |
| 공용 DB 역할 라벨·인기도 적재 여부에 따라 정책이 달라지는가 | 예. STRICT는 역할 라벨 테이블(migration 0003)이 필요하다. 마지막 기록(`docs/agent/agent-handover-status.md`)은 공용 DB revision 0002, **CP-1 승인 대기**다. 이번 작업에서 DB를 조회하지 않았으므로 현재 상태는 NOT_VERIFIED. 기본 HEURISTIC은 적재 없이 동작한다 |
| 기존 타임아웃 | 5절 표 |

## 4. API 및 반환 계약 (변경 금지)

호출 예시는 실제 스키마(`backend/app/schemas/contracts.py`, `schemas/recommendations.py`)에서 옮겼다. 모든 요청에 `Authorization: Bearer <게스트 또는 데모 토큰>`. 상태를 바꾸는 POST에는 `Idempotency-Key: <UUID4>`가 필요하다. 예외는 `/v1/recognitions/text`.

### 4.1 웹 레시피 미리보기

```http
POST /v1/menu-plans
Idempotency-Key: 6f1c...-uuid4
{"menu": "완자전", "servings": 2}            # allow_external 기본 true, menu ≤60자, servings 1~4
→ 202 {"job_id": "job_...", "session_id": null, "plan_version": null}
GET /v1/jobs/{job_id} → {"status": "completed", "result": { menu-plan-preview/v1 }}
```

기대 결과 (`MenuPlanPreview`, extra 허용):

- `origin`: `"external"`
- `source_status`: `"FOUND"`
- `external_source`: `{"url", "page_title", "retrieved_at", "human_reviewed": false}`
- `plan_status`: `READY`/`LIMITED`/`BLOCKED`
- `executable`: `false`
- `tasks`, `issues`, `ingredients`, `source_steps`

레시피를 못 찾으면:

- `plan_status`: `null`
- `source_status`: `"INSUFFICIENT"`, `"NOT_FOUND"` 또는 `"UNAVAILABLE"`
- `source_issues`: 실패 코드 목록
- `db_partial_titles`: 같은 이름이 들어간 다른 DB 메뉴

기능이 꺼져 있으면 503 `FEATURE_DISABLED`.

### 4.2 문장 입력

```http
POST /v1/recognitions/text
{"text": "닭고기로 안 매운 요리 추천해줘"}       # 1~200자
→ 200 {"status": "CANDIDATES|LIMITED|NO_MATCH", "items": [...최대 3], "issues": [...], "message": null, "safety_notice": null}
```

기능이 꺼져 있으면 503이 오고, 앱은 제목 검색으로 대체한다.

### 4.3 사진·링크

```http
POST /v1/menu-recognitions   (multipart: kind=ingredients_photo|dish_photo, photo=<file>)
POST /v1/menu-recognitions   (JSON: {"kind": "link", "url": "https://www.youtube.com/watch?v=..."})
→ 202 {"job_id": ...}; GET /v1/jobs/{job_id}
```

`result`는 `MenuResult`다.

- `source`, `detected_ingredients`, `recipe_ids`
- `next_action`: `confirm_ingredients` | `confirm_menu` | `search_by_name` | `retake`
- `dish_name`, `retake`
- 링크에서만: `candidates`(최대 10), `lookup_basis`(`EXACT_MENU` | `COMPONENT_DISHES`), `notice`

재료 사진은 `IngredientRecognitionOutput`(`ingredient-recognition/v1`)을 돌려준다.

### 4.4 재료 추천

```http
POST /v1/recommendations
{"request_context_id": "ctx_1", "request_revision": 1, "confirmed_ingredients": ["감자","양파","당근"],
 "selection_mode": "MAIN_SELECTED", "main_ingredients": ["감자"]}
→ 200 recommendation-page/v1 {"recommendation_set_id", "status", "items"(≤5), "next_cursor", "has_more",
      "allergy_check_candidates", "safety_notice", "issues", "policy_version", ...}
GET /v1/recommendations/{set_id}?cursor=... → 다음 5개
```

### 4.5 Agent 공통 경로 (Backend 연결 시 사용할 함수, 현재 미연결)

```python
from agent.entrypoints import run_menu_request
out = run_menu_request({'kind': 'TEXT', 'text': '완자전 만드는 법 알려줘'}, allow_external=True)
# 또는 {'kind': 'DISH_PHOTO', 'image_ref': 'photos/img_<32hex>.jpg'}  (StoredImageResolver 형식)
```

반환은 `menu-request/v1`이다.

- `input_kind`, `dish_observation`
- `recognition`: `menu-recognition/v1` 그대로
- `menu`
- `decision`: `DB_MATCH` | `WEB_FALLBACK` | `COMPONENT_DISHES` | `NO_FALLBACK`
- `decision_reason`
- `menu_source`: `status`, `origin`, `planning_source`, `candidates`, `failure_reasons`, `api_usage`, `verification`
- `web_search`: `{triggered, allowed, api_usage, candidates, failure_reasons}`
- `trace`

DB 장애면 `RecognitionTemporaryError('CATALOG_UNAVAILABLE')`가 나고 웹 검색은 0회다.

외부 레시피로 Planning을 하려면 `planning_repository(out)`이 돌려주는 `(repository, recipe_id)`를 `run_selected_menu_planning`에 넘긴다.

## 5. 기존 시간 제한과 위험 (변경하지 않음)

| 층 | 값 | 위치 |
|---|---|---|
| Recognition Graph | 30초, LLM 2, Vision 2, Embedding 2, 검색·추출 0 | `agent/recognition/runtime.py` `RecognitionLimits` |
| 외부 레시피 탐색 | 60초, 검색 2, 추출 요청 3, 문서 6(기본 4 + Advanced 2), 구조화 LLM 3 | `external_recipe.ExternalRecipeLimits` |
| Planning 자동 생성 | 60초 (`BudgetLimits` 상한) | `agent/planning/runtime.py` |
| Celery `menu_plan`·`plan` | soft 290초 / hard 300초, 작업 deadline 300초 | `app/workers/broker.py:30`, `app/services/jobs.py:28` |
| Celery `menu_recognition` | soft 45초 / hard 55초, 작업 deadline 90초 | 같은 곳 |
| Flutter 사진·링크 대기 | 80초 폴링 (`_poll`) | `prototype_flow.dart` |
| Flutter `menuPlanPreview` 대기 | 최대 150회 × 2초 대기 (+ 요청당 15초 제한) ≈ 300초 이상 | `prototype_flow.dart` `menuPlanPreview` |
| Flutter 문장 입력 | HTTP 40초 | `menu_recognition_api.dart` `recognizeText` |

실측과 비교한 위험은 다음과 같다.

- **웹 미리보기:** 웹 탐색 최대 36.6초(T04)에 Planning 최대 60.0초를 더하면 약 97초다. Celery 290초 안이다.
- **문장 입력에 웹 검색을 붙일 때:** 웹 검색을 `/v1/recognitions/text`처럼 **동기 HTTP**로 붙이면 외부 탐색 상한 60초가 Flutter 40초 제한을 넘는다. 웹 검색은 반드시 Celery 작업(`/v1/menu-plans` 방식)으로 연결해야 한다.
- **음식 사진 작업에 웹 검색을 붙일 때:** Celery `menu_recognition`은 soft 45초다. 같은 작업 안에 웹 검색(최대 60초)을 넣으면 시간 초과가 난다. 별도 `menu_plan` 작업으로 분리해야 한다.

## 6. 담당별 후속 작업

### 6.1 Frontend: 음식 사진 NO_MATCH 뒤 웹 레시피 자동 전환 (권장)

> 음식 사진의 DB 조회를 Recognition 같은 메뉴 정책으로 바꾸는 작업은 **필수**이며 연동 계약서 2.2 B에 있다. 이 절은 그 뒤의 웹 전환만 다룬다.

- **현재 구현 위치:** `frontend/assets/prototype_v7/navigation.js` `renderDishPhotoCandidates()`(848행)와 `menuPlanPreview(name)`(1344행), `frontend/lib/prototype/prototype_flow.dart` `case 'menuPlanPreview'`.
- **현재 상태:** PARTIAL. 레시피 없는 이름마다 카드에 버튼만 표시한다.
- **필요한 작업 (자동 전환을 택하는 경우):** `showDishPhotoResults` 이후 `recipe`가 없는 그룹이 하나뿐이면 `menuPlanPreview(name)`을 자동으로 한 번 호출한다.
  - 그룹이 둘 이상(복합 메뉴)이면 지금처럼 버튼을 둔다. 구성 요리 정책(사용자 선택)을 유지하기 위해서다.
  - 같은 이름의 진행 중 요청이 있으면 다시 보내지 않는다.
- **수정하지 말 것:** `/v1/menu-plans` 요청 본문(`menu`, `servings`), `MenuPlanPreview` 해석, `executable=false` 미리보기 정책.
- **검증:**
  1. DB 미등록 음식 사진 → 버튼 없이 진행 화면 → 미리보기(출처 URL·재료·단계 또는 "웹에서도 찾지 못했어요")가 뜨는지 본다.
  2. 같은 사진으로 다시 들어가거나 화면을 갱신해도 `/v1/menu-plans`가 1회만 전송되는지 네트워크 기록으로 확인한다.
- **완료 판정:** 위 두 조건, 기존 Flutter 테스트 통과, 실패 시 "웹에서도 믿을 만한 레시피를 찾지 못했어요" 안내 표시.
- **시간:** 앱 대기 약 300초 이상, 실측 97초 이내. 진행 문구에 "웹 레시피를 찾고 있어요(최대 1~2분)"를 권장한다.

### 6.2 Backend·Frontend: 문장·메뉴명 입력 NO_MATCH 뒤 웹 레시피 연결 (메뉴명 DB 조회는 필수, 웹 연결은 권장)

> 확정·협의 구분과 권장안(`run_menu_request(..., allow_external=False)` 동기 호출 + 기존 `/v1/menu-plans`)은 연동 계약서 2.2 A에 있다. 아래 "공통 경로 방안"의 Celery 작업 추가보다 그 안이 변경 범위가 작다.

- **현재 상태:**
  - 문장(`isMenuSentence` 참)이 NO_MATCH면 `navigation.js` `askName()`이 "조건에 맞는 레시피를 찾지 못했어요"만 표시하고 웹 안내를 하지 않는다.
  - 메뉴명은 카탈로그 부분 일치라 "동그랑땡" 입력에 "김치동그랑땡" 같은 다른 메뉴가 결과로 뜨고 웹 안내가 나오지 않는다.
- **최소 변경 방안 (Backend 변경 없음):** `askName()`에서 `result.sentence && result.status === 'NO_MATCH'`이면 `offerMenuPlan(name)`을 띄운다.
  - 메뉴명 추출이 필요하다. 문장 전체를 `/v1/menu-plans` `menu`로 보내면 60자 제한과 검색 품질 문제가 생긴다.
  - 따라서 Backend가 `TextRecognitionResult`에 인식 메뉴명을 실어 주는 것이 필요하다. 이것은 **계약 변경이라 이번 범위 밖**이다. 담당 합의가 먼저다.
- **공통 경로 방안 (Backend):** Celery 작업 유형을 하나 추가해 `run_menu_request({'kind':'TEXT','text':...})`를 부르고 결과를 앱이 폴링한다.
  - 5절 시간 제약 때문에 동기 `/v1/recognitions/text`에 넣지 않는다.
  - 새 API·작업 유형은 계약 변경이므로 Backend 담당과 총괄 승인 대상이다.
- **검증:**
  - "완자전 만드는 법 알려줘" → 웹 레시피 미리보기(출처 URL)가 나와야 한다.
  - "카레라이스 만드는 법" → DB 카레라이스(웹 0회)가 나와야 한다.
  - DB 장애를 흉내 내면 오류 안내가 나오고 웹 검색은 0회여야 한다.
- **완료 판정:** 위 3건과, "닭고기로 안 매운 요리" 같은 문장 추천에 기존 결과가 그대로 유지되는 것.

### 6.3 배포 (Backend·인프라): dev에서 웹 미리보기와 문장·링크 켜기 (승인 필요)

- **현재 저장소 설정:** `backend/compose.ec2.yaml`에 `AGENT_MENU_PLANNING`, `TAVILY_API_KEY`, `TEXT_RECOGNITION_ENABLED`, `VIDEO_LINK_RECOGNITION_ENABLED`가 없다. compose의 `environment:`에 적힌 값만 컨테이너에 들어간다. 실제 EC2 설정은 NOT_VERIFIED.
- **필요한 작업 (승인 후):**
  - api·worker 환경에 `AGENT_MENU_PLANNING: "1"`와 `TAVILY_API_KEY: ${TAVILY_API_KEY:-}`를 넣는다.
  - 문장·링크를 쓰려면 `TEXT_RECOGNITION_ENABLED: "1"`, `VIDEO_LINK_RECOGNITION_ENABLED: "1"`도 넣는다.
  - 키 값은 비밀 저장소에 둔다.
- **검증:** dev에서 다음 세 가지를 확인한다.
  - `POST /v1/menu-plans {"menu":"완자전","servings":2}` → 작업 완료, `source_status=FOUND`, `external_source.url` 존재, 작업 시간 290초 미만.
  - `{"menu":"카레라이스"}` → `origin=db`.
  - 키를 빼면 `source_status=UNAVAILABLE`.
- **위험:** dev의 `PLANNING_LLM_MODEL`은 `gpt-4.1-mini`다. 실측은 `gpt-6.1-terra`였으므로 구조화·Planning 결과가 다를 수 있다. 배포 후 1회 재확인이 필요하다.

### 6.4 데이터·총괄: STRICT 추천 적용 (승인 필요)

- **절차:** `docs/agent/recognition-cp1-package.md`
  1. migration 0003
  2. 역할 라벨·인기도 적재 (`--apply --cp1-approved`)
  3. `RECOMMEND_ROLE_MODE=STRICT`
- **검증:** 같은 27건 평가 실행기로 Top-1 19/22가 재현되는지 확인한다.
- **현재 상태:** 공용 DB 0002, 승인 대기 (마지막 기록 기준).

## 7. Planning 연동 계약 (Planning 담당 참고, 구현하지 않음)

Recognition이 넘기는 외부 레시피는 `external_recipe.planning_source_from_external`이 만든다.

```text
recipe_id: "ext-<16hex>"          (url + 본문 해시. DB ID와 겹치지 않음)
version: 1                        (외부 스냅샷 리비전, DB 버전 아님)
title, base_servings (원문에 없으면 null, 생성하지 않음)
ingredients: [{key: "ing-1", name, amount_text, group: "외부 원문 재료 · ..."}]
steps: [{seq, instruction}]
source: {kind: "external_web", url, page_title, retrieved_at, content_sha256, db_registered: false,
         human_reviewed: false, servings_origin: "SOURCE"|"UNKNOWN"}
verification: "external_unreviewed"
```

- 전달 방식: `InlineRecipeRepository(source)`. DB에는 쓰지 않는다.

**Planning 쪽에서 발생한 문제** (측정 당시 Planning 코드는 origin/main b88ffdf. #139 이후 변경은 반영되지 않았다):

| 문제 | 건수 (확보 6건 중) | 내용 |
|---|---|---|
| 기준 인분 없음 | 3 | `BASE_SERVINGS_MISSING` (T02, T03, T05-3). 원문에 인분이 없으면 Recognition은 null로 넘긴다 |
| 자동 생성 근거 검증 | 3 | `AUTOGEN_SOURCE_VALIDATION` (T02, T05-1, T05-4) |
| 가열·안전 | 1 | `RAW_FOOD_WITHOUT_HEAT`, `SAFETY_MEASUREMENT_MISSING` (T03) |
| 시간 | 1 | `EXTERNAL_DEADLINE` 60초 (T05-3) |
| 판정 변동 | 1쌍 | 같은 레시피(완자전 같은 URL)가 T02 LIMITED, T03 BLOCKED |

**Planning 담당에게 전달할 사항:**

1. 외부 레시피는 `base_servings`가 null일 수 있다. 앱의 `/v1/menu-plans` 경로는 사용자 원본 인분을 받지 않는다(`MenuPlanRequest`에 필드 없음).
2. 외부 레시피 계획은 `executable=false` 미리보기라 READY여도 조리 세션을 시작할 수 없다(실제 Cooking 실행 가능 0/6, READY 1/6과 구분). 이것은 Backend 계약의 의도이며, 실행을 원하면 별도 합의가 필요하다.
3. Recognition은 외부 레시피의 안전 정보(가열 온도 등)를 생성하지 않는다. 원문에 없으면 없는 그대로 넘긴다.

## 8. 실행·검증 체크리스트 (담당자용)

| # | 항목 | 방법 | 기대 |
|---|---|---|---|
| 1 | Agent 공통 경로 | Streamlit Agent 테스트 탭에서 "완자전" 입력 (웹 자동 확보 체크) | 웹 레시피 표시, 출처 URL, [웹] 레시피 선택 후 계획 |
| 2 | DB 같은 메뉴 | "카레라이스" | DB MF-8-v1, 웹 0회 |
| 3 | 웹 끄기 | 체크 해제 후 "완자전" | `NO_FALLBACK` / `EXTERNAL_SEARCH_DISABLED`, 웹 0회 |
| 4 | 앱 웹 미리보기 | 앱 메뉴 이름 "짜장면" → 버튼 | 미리보기(출처 URL) 또는 실패 안내, 300초 안 |
| 5 | dev 설정 | 6.3절 | 3개 확인 |
| 6 | 회귀 | Docker `oneshot-test`: Recognition·외부 레시피·공통 경로·Playground·영상 테스트 + `tests/test_contract.py` | 전부 통과 (#138 병합 직전 223 passed) |

## 9. 수정 금지 Recognition 기능 및 계약

- `menu-recognition/v1` 출력 필드와 status enum(`INGREDIENT_RESULT`, `CANDIDATES`, `NO_MATCH`, `LIMITED`)
- `RecognitionLimits`(30초, 검색·추출 0). 웹 검색은 Graph 밖 외부 레시피 예산으로만 한다.
- 같은 메뉴 판정: 제목 일치 또는 등록 별칭(`title_order ≤ 1`)만 같은 메뉴다. 부분 일치나 다른 단백질은 같은 메뉴가 아니다.
- 다른 요리를 같은 메뉴처럼 반환하지 않는다. 미등록이면 NO_MATCH 또는 웹 레시피다.
- DB 장애는 오류다. NO_MATCH로 바꾸거나 웹으로 넘기지 않는다.
- 외부 레시피는 DB에 쓰지 않는다. `ext-` ID와 `human_reviewed=false`를 유지한다.
- 복합 메뉴는 구성 요리당 같은 메뉴 1개, 최대 2개 후보를 내고 사용자가 선택한다.
- 사용자 지정 YouTube 원본을 다른 레시피로 대체하지 않는다.
- 사진만으로 식품 안전·익힘을 확정하지 않는다.
- `ingredient-recognition/v1`, `MenuResult`, `menu-plan-preview/v1`(`executable=false`), `recommendation-page/v1` 필드
