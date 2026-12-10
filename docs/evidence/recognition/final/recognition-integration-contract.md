# Recognition ↔ Backend·Frontend·Planning 연동 계약서 (2026-12-10)

- 기준: `main` 36e62ef. 코드 경로·필드 이름은 이 커밋에서 확인했다.
- 근거 문서: `recognition-final-handoff.md`. 이 문서는 그 내용을 팀원이 바로 개발할 수 있게 압축했다. 실행 경로의 상세 근거, 시간 제한 표, 검증 체크리스트는 인수인계서를 본다.
- 이 문서는 **새 시간 제한을 정하지 않는다.** 기존 값(인수인계서 5절)을 그대로 쓴다.

## 0. 표기

| 표시 | 뜻 |
|---|---|
| **확정** | 현재 main에 있는 계약 그대로다. 바꾸지 않고 쓴다 |
| **협의** | 새 API, 응답 필드 추가, 기존 필드의 의미 확장이 필요하다. 아래 내용은 **제안**이며, 총괄·Backend·Frontend 합의 전에는 구현하지 않는다 |
| **필수 / 권장** | 제출 전 연동 우선순위 |

## 1. 목표와 원칙

1. 메뉴명, 자연어 메뉴 지정, 완성 음식 사진에서 **Recognition 공통 같은 메뉴 정책**을 쓴다.
   - 같은 메뉴는 제목 일치나 등록 별칭인 경우만이다(`title_order ≤ 1`).
   - 부분 일치(예: 동그랑땡 → 김치동그랑땡)나 다른 요리는 같은 메뉴로 내지 않는다.
   - 이 정책을 구현한 함수는 `agent.entrypoints.run_menu_request`의 DB 판정 단계다.
2. 정상 연결된 경로는 그대로 둔다: 재료 사진, 재료 추천·더 보기, 링크, `/v1/menu-plans`, DB 레시피 조리 세션.
3. `run_menu_request`는 **필요한 진입점에서만** 쓴다. 모든 입력을 하나의 함수로 강제 통일하지 않는다.
4. 웹 검색은 지금처럼 **Celery 작업인 `/v1/menu-plans`에서만** 한다.
   - 동기 HTTP(문장 40초 제한)나 사진 인식 작업(soft 45초)에 웹 검색(최대 60초)을 넣지 않는다.
   - 따라서 DB 판정에 쓸 때는 `allow_external=False`로 부른다.
5. Frontend·Backend는 같은 메뉴 판정, 순위, 조건 필터를 직접 구현하지 않는다. Agent 결과의 `decision`과 후보를 그대로 표시한다.

## 2. 입력 유형별 연동 계약

### 2.1 요약표

| 사용자 입력 | 현재 Frontend 호출 위치 | 현재 Backend API | 현재 Agent Entrypoint | 목표 Entrypoint·연결 방식 | 계약 상태 | 우선순위 | 수정 담당 |
|---|---|---|---|---|---|---|---|
| 재료 사진 | `prototype_flow.dart` `photoMenu` → `submitIngredientPhoto` | `POST /v1/menu-recognitions` (`ingredients_photo`) → Celery `recognize_ingredients` | `run_ingredient_recognition` | 유지 | 확정 | — | 없음 |
| 재료 목록 추천·더 보기 | `recommend`, `recommendMore` | `POST /v1/recommendations`, `GET /v1/recommendations/{set_id}` | `run_menu_recognition_detailed` (`RECOMMEND`) | 유지 | 확정 | — | 없음 |
| 자연어 재료 추천 | `searchMenu` (`isMenuSentence`) → `recognizeText` | `POST /v1/recognitions/text` (동기) | `run_menu_recognition_detailed` (`TEXT`) | 유지 | 확정 | — | 없음 |
| YouTube 링크 | `link` → `submitLink` | `POST /v1/menu-recognitions` (`link`) → Celery `recognize_link` | `run_video_link_recognition` | 유지 | 확정 | — | 없음 |
| **메뉴명** | `searchMenu` (문장 아님) → `getCatalogRecipes` | `GET /v1/catalog/recipes?q=` (부분 일치) | 없음 | `run_menu_request({'kind':'TEXT'}, allow_external=False)`, 동기 | 협의 | **필수** | Backend + Frontend |
| **자연어 메뉴 지정** | `searchMenu` (`isMenuSentence`) → `recognizeText` | `POST /v1/recognitions/text` | `run_menu_recognition_detailed` (`TEXT`) | 메뉴명과 같은 진입점 (같은 메뉴 판정 + 메뉴명 반환) | 협의 | **필수** | Backend + Frontend |
| **완성 음식 사진** | `photoMenu` → `submitDishPhoto` → `_lookupDishRecipes` (앱이 이름을 나눠 카탈로그 검색) | `POST /v1/menu-recognitions` (`dish_photo`) → Celery `recognize_dish` | `recognize_dish` (메뉴명만) | 같은 Celery 작업 안에서 `run_menu_request({'kind':'DISH_PHOTO'}, allow_external=False)` | 협의 | **필수** | Backend + Frontend |
| DB 미등록 → 웹 레시피 | `menuPlanPreview` (버튼) | `POST /v1/menu-plans` → Celery `menu_plan` | `run_menu_plan_preview` | 유지. 위 세 입력의 `NO_FALLBACK` 뒤 앱이 호출 | 확정 (API). 자동 호출 여부는 화면 결정 | 권장 | Frontend |
| 선택 → 계획·조리 (DB 레시피) | `createDetailedPlan` → `createMeal` | `POST /v1/sessions` | Planning (`detailed_planning`) | 유지 | 확정 | — | 없음 |

### 2.2 상세 계약: 필수 연동 3건

#### A. 메뉴명 입력, 자연어 메뉴 지정 (같은 진입점)

| 항목 | 내용 |
|---|---|
| 현재 문제 | 메뉴명은 카탈로그 제목 **부분 일치**로 조회해 같은 메뉴 정책을 우회한다. 문장은 Recognition을 쓰지만 응답에 인식된 메뉴명이 없어서 NO_MATCH 뒤 웹 레시피로 이어지지 않는다 |
| 목표 Agent 호출 | `run_menu_request({'kind': 'TEXT', 'text': <입력>}, allow_external=False)`. 짧은 메뉴명(40자 이하, 요청어 없음)은 LLM 0회로 제목·별칭만 조회한다(T01 카레라이스 1.6초). 문장은 의도 LLM 1회다 |
| 실제 Input | `{"kind": "TEXT", "text": str}` |
| 실제 Output | `menu-request/v1`: `decision`, `decision_reason`, `menu`, `recognition`(`menu-recognition/v1`), `menu_source`(`db_candidates`), `web_search`, `trace` |
| 결과 분기 | 아래 3절 표 |
| 연결 방식 (협의) | **안 1 (권장):** `POST /v1/recognitions/text` 내부를 위 호출로 바꾼다. 기존 필드(`status`, `items`, `issues`, `message`, `safety_notice`)는 유지하고 `decision`, `menu`를 **추가**한다. 동기 유지. 메뉴명 입력도 이 API를 쓴다. **안 2:** 새 동기 API를 만든다. 어느 쪽이든 응답 필드가 바뀌므로 협의 대상이다 |
| 비동기 | 동기. 웹 검색이 없어(`allow_external=False`) 기존 40초 HTTP 제한 안이다. 웹 레시피는 별도 `/v1/menu-plans` 작업으로 한다 |
| 기능 플래그 | 기존 `TEXT_RECOGNITION_ENABLED`. dev compose에 없음 → 켜는 것은 배포 승인 사항 |
| Planning 전달 | `DB_MATCH` → `menu_source.db_candidates[].recipe_id` 중 사용자 선택 → `POST /v1/sessions`(확정 계약). `NO_FALLBACK` → `POST /v1/menu-plans {"menu": <decision의 menu>}` |
| 수정 대상 파일 (협의 후) | Backend: `backend/app/services/text_recognition.py`, `backend/app/schemas/contracts.py` `TextRecognitionResult`(필드 추가). Frontend: `frontend/lib/prototype/prototype_flow.dart` `case 'searchMenu'`(메뉴명도 `recognizeText`로), `frontend/assets/prototype_v7/navigation.js` `askName()`(NO_FALLBACK이면 `offerMenuPlan(menu)`) |
| 완료 판정 | ① "카레라이스" → DB 카레라이스, 웹 0회. ② "동그랑땡" → 김치동그랑땡을 같은 메뉴로 보여 주지 않고 웹 레시피 제안. ③ "완자전 만드는 법 알려줘" → `menu=완자전`, 웹 레시피 제안. ④ "닭고기로 안 매운 요리 추천해줘" → 기존 추천 결과 그대로. ⑤ DB 장애 → 오류 안내, 웹 0회. ⑥ 기존 계약 테스트(`tests/test_contract.py`) 통과 |

#### B. 완성 음식 사진

| 항목 | 내용 |
|---|---|
| 현재 문제 | Backend는 메뉴명만 준다. 앱이 `_dishSeparator`로 이름을 나눠 카탈로그 부분 일치로 조회하므로 같은 메뉴 정책과 Agent의 복합 메뉴 규칙(`COMPONENT_DISHES`)을 우회한다 |
| 목표 Agent 호출 | Celery `jobs.recognize_dish` 안에서 `recognize_dish` 대신 `run_menu_request({'kind': 'DISH_PHOTO', 'image_ref': <저장 사진 ref>}, allow_external=False)`. Vision은 1회 그대로다 |
| 실제 Input | `{"kind": "DISH_PHOTO", "image_ref": "photos/img_<32hex>.jpg"}` (기존 `StoredImageResolver` 형식) |
| 실제 Output | `menu-request/v1`. 추가로 `dish_observation`(`status`: identified / retake / unclear, `dish_name`), 복합 메뉴면 `component_lookup`(`identified_menu`, `components`, `candidates`, `requires_user_confirmation`) |
| 결과 분기 | 아래 3절 표 |
| 연결 방식 (협의) | `MenuResult`에 결과를 싣는다. `DB_MATCH` → `recipe_ids`. `COMPONENT_DISHES` → `candidates` + `lookup_basis="COMPONENT_DISHES"`. 이 두 필드는 현재 "링크 전용"이라 **의미 확장이 필요하다.** `NO_FALLBACK` → `next_action="search_by_name"` + `dish_name`. 재촬영·불명확 → 기존 `retake` / `confirm_menu` |
| 비동기 | 기존 Celery `menu_recognition` 작업 그대로(soft 45초). 웹 검색이 없어 실측 약 5.6초(T04: Vision 3.8 + Recognition 1.0 + 구성 요리 0.8) |
| Planning 전달 | 사용자가 고른 `recipe_id` → `POST /v1/sessions`. 미등록 → `POST /v1/menu-plans {"menu": dish_name}` |
| 수정 대상 파일 (협의 후) | Backend: `backend/app/workers/jobs.py` `recognize_dish`. Frontend: `prototype_flow.dart` `_lookupDishRecipes`(카탈로그 조회 제거, 결과 표시만), `navigation.js` `renderDishPhotoCandidates()` |
| 완료 판정 | ① DB에 있는 음식 사진 → 같은 메뉴 레시피. ② 복합 메뉴 사진 → 구성 요리별 후보, 사용자 선택. ③ 미등록 음식 사진 → 웹 레시피 제안(또는 자동 미리보기). ④ 흐린 사진 → 재촬영, DB·웹 0회. ⑤ 앱 코드에 이름 분리·카탈로그 조회가 남지 않음 |

#### C. DB 미등록 → 웹 레시피 미리보기 (확정 API, 권장)

| 항목 | 내용 |
|---|---|
| 계약 | `POST /v1/menu-plans {"menu": str ≤60, "servings": 1~4}` → 202 `job_id` → `GET /v1/jobs/{id}` → `MenuPlanPreview` (`origin`, `source_status`, `external_source`, `plan_status`, `executable=false`, `tasks`, `issues`, `ingredients`, `source_steps`) |
| 변경 | 없음. A·B의 `NO_FALLBACK` 뒤에 앱이 이 API를 부른다. 버튼으로 둘지 자동으로 부를지는 화면 결정(Frontend·총괄) |
| 중복 방지 | 같은 메뉴·같은 화면에서 진행 중 요청이 있으면 다시 보내지 않는다 (`Idempotency-Key` 재사용) |
| 완료 판정 | "완자전" → `source_status=FOUND`, 출처 URL 표시. 실패 시 "웹에서도 믿을 만한 레시피를 찾지 못했어요". 기존 Flutter 대기(약 300초) 안에 끝남 |
| 배포 | dev에 `AGENT_MENU_PLANNING=1`, `TAVILY_API_KEY`가 필요하다(저장소 compose에 없음). 배포 승인 절차를 따른다 |

## 3. 결과 상태별 분기 (`run_menu_request`, 확정된 Agent 출력)

| `decision` | `decision_reason` | 의미 | 앱 동작 |
|---|---|---|---|
| `DB_MATCH` | `IDENTICAL_DB_MENU`, `IDENTICAL_DB_MENU_BY_ALIAS` | 같은 메뉴가 DB에 있음 | `menu_source.db_candidates` 표시 → 선택 → `/v1/sessions` |
| `COMPONENT_DISHES` | `COMPOSITE_DISH_COMPONENTS_IN_DB` | 음식 사진의 복합 메뉴. 구성 요리가 DB에 있음 | `component_lookup.candidates`에서 사용자 선택 |
| `NO_FALLBACK` | `EXTERNAL_SEARCH_DISABLED` | 특정 메뉴인데 같은 메뉴가 DB에 없음 (`allow_external=False`라 웹 미실행) | `menu`로 웹 레시피 미리보기 제안 → `/v1/menu-plans` |
| `NO_FALLBACK` | `CONDITIONS_FILTERED_DB_MENU` | 문장 조건(제외·알레르기)으로 DB 레시피가 빠짐 | 조건 안내만. 웹 레시피는 조건 검증을 못 하므로 **자동 제안하지 않는다** |
| `NO_FALLBACK` | `NOT_A_SPECIFIC_MENU`, `RECOGNITION_ISSUES` | 재료·추천 요청·범위 밖·불명확 | `recognition`(`menu-recognition/v1`) 결과를 기존처럼 표시 (추천 후보, 안내 문구) |
| `NO_FALLBACK` | `DISH_RETAKE`, `DISH_UNCLEAR` | 음식 사진 품질 문제·불명확 | 재촬영 또는 메뉴명 직접 입력 |
| (예외) | `RecognitionTemporaryError('CATALOG_UNAVAILABLE')` | DB 장애 | 오류 안내. NO_MATCH나 웹으로 바꾸지 않는다 |
| `WEB_FALLBACK` | `NO_IDENTICAL_DB_MENU` | `allow_external=True`일 때만 나온다 | 앱 경로에서는 쓰지 않는다 (Streamlit 전용) |

## 4. 협의 필요 사항 목록

| # | 항목 | 이유 | 결정 주체 |
|---|---|---|---|
| 1 | `/v1/recognitions/text` 응답에 `decision`, `menu` 추가 (또는 새 API) | 응답 계약 변경 | 총괄·Backend·Frontend |
| 2 | 메뉴명 입력을 카탈로그 검색에서 1번 API로 바꾸기 | 화면 흐름 변경. `TEXT_RECOGNITION_ENABLED`가 꺼진 환경의 대체 경로 필요 | Frontend·총괄 |
| 3 | `MenuResult.recipe_ids`·`candidates`·`lookup_basis`를 음식 사진에도 쓰기 | 기존 필드 의미 확장 ("링크 전용" 주석) | Backend·Frontend |
| 4 | NO_FALLBACK 뒤 웹 미리보기를 자동으로 할지, 버튼으로 둘지 | 화면·비용(웹 1건당 문서 최대 6, LLM 최대 3) | Frontend·총괄 |
| 5 | 문장 조건(제외·알레르기·안 매운)을 Planning 입력으로 넘길지 | `CreateSession`·`MenuPlanRequest`에 필드 없음 | Planning·Backend·총괄 |
| 6 | 외부 레시피로 실제 조리를 허용할지 | 현재 `executable=false` 미리보기 전용 | 총괄·Planning·Backend |
| 7 | dev 플래그·키 (`AGENT_MENU_PLANNING`, `TAVILY_API_KEY`, `TEXT_RECOGNITION_ENABLED`, `VIDEO_LINK_RECOGNITION_ENABLED`) | 배포 설정 | 총괄·배포 |
| 8 | STRICT 추천(역할 라벨) 공용 DB 적용 | CP-1 DB 적재 | 총괄·데이터 |

## 5. Planning 담당 전달 계약

### 5.1 DB 레시피 (확정)

- Recognition은 후보만 준다: `MenuCandidate`(`recipe_id`, `recipe_version`, `menu_name`, `matched_ingredients`, `additional_ingredients`, `retrieval_method`, `review_status`). 또는 `run_menu_request`의 `menu_source.db_candidates[]`(`recipe_id`, `title`, `recipe_version`).
- Planning은 DB에서 레시피를 다시 읽는다. 앱 → `POST /v1/sessions` (`SessionCreateRequest`):

```json
{"recipe_ids": ["MF-8-v1"], "servings": 2, "guide_mode": "detailed", "auto_generate": true,
 "preferences": {"MF-8-v1": {"spicy": "...", "salt": "..."}}, "appliance_ids": ["..."],
 "base_servings": {"MF-8-v1": 2}}
```

- `recipe_ids`는 1~2개(중복 금지), `servings`는 1~4, `appliance_ids`는 최대 8개다.
- `base_servings`는 원문에 인분이 없을 때 사용자가 확인한 원본 인분이다. `auto_generate=true`일 때만 받는다.

### 5.2 외부 레시피 `planning_source` (확정, Agent 내부)

```text
recipe_id: "ext-<16hex>"      url + 본문 해시. DB ID와 겹치지 않음
version: 1                    외부 스냅샷 리비전 (DB 버전 아님)
title
base_servings: int | null     원문에 없으면 null. 생성하지 않음 (확보 6건 중 3건 null)
ingredients: [{key: "ing-1", name, amount_text, group: "외부 원문 재료 · ..."}]   원문 그대로
steps: [{seq, instruction}]                                                 원문 그대로
source: {kind: "external_web", url, page_title, retrieved_at, content_sha256,
         db_registered: false, human_reviewed: false, servings_origin: "SOURCE" | "UNKNOWN"}
verification: "external_unreviewed"   사람 검수 없음
```

- **전달:** `agent.recognition.menu_flow.planning_repository(menu_request)` → `(InlineRecipeRepository, "ext-…")`. DB에는 쓰지 않는다.
  - 앱 경로에서는 `/v1/menu-plans` → `plan_menu`가 같은 구조로 Planning을 부른다.
- **검수 상태:** 코드 검증(재료 ≥ 3, 계량 ≥ 2, 단계 ≥ 2, 원문 인용 일치)만 거쳤다. 사람 검수(`human_reviewed`)는 항상 false다. 안전 정보(가열 온도 등)는 원문에 없으면 만들지 않는다.
- **사용자 조건:** 앱 `/v1/menu-plans`는 `menu`, `servings`만 넘긴다. 맛 선호·가전·원본 인분·문장 조건은 이 경로에 없다(4절 협의 5·6).

### 5.3 기존 전달·판정 결과 (현재 Planning 성능 아님)

- 측정 범위: 외부 레시피 6건(T02·T03·T05×4). 측정 당시 Planning 코드는 b88ffdf이고, #139 이후 변경은 반영되지 않았다.
- 계획 반환(전달 성공): 6/6.
- 판정: READY 1/6, LIMITED 4/6, BLOCKED 1/6.
- 주요 사유:
  - `BASE_SERVINGS_MISSING` 3
  - `AUTOGEN_SOURCE_VALIDATION` 3
  - `RAW_FOOD_WITHOUT_HEAT`·`SAFETY_MEASUREMENT_MISSING` 1
  - `EXTERNAL_DEADLINE`(60초) 1
- 같은 완자전 레시피가 한 번은 LIMITED, 한 번은 BLOCKED로 판정됐다(변동).

### 5.4 `executable=false` 제약

- 외부 레시피 계획은 **READY여도 실행할 수 없는 미리보기**다. `MenuPlanPreview.executable`은 `Literal[False]`다.
- 조리 세션(`/v1/sessions`)은 DB `recipe_ids`만 받는다. 외부 레시피의 실제 Cooking 실행 가능은 **0/6(계약상)**이다.
- READY 판정률을 "조리 가능률"로 보고하지 않는다. 실행을 허용하려면 4절 협의 6이 먼저다.

## 6. 변경 금지 (확정 계약)

- `menu-recognition/v1`, `menu-request/v1`, `ingredient-recognition/v1`, `recommendation-page/v1`, `menu-plan-preview/v1`(`executable=false`) 필드
- `MenuPlanRequest`, `SessionCreateRequest`
- `RecognitionLimits`(30초, 웹 0), `ExternalRecipeLimits`(60초·검색 2·문서 6·LLM 3), Celery·Flutter 기존 시간 제한
- 같은 메뉴 정책, DB 장애 = 오류(웹 전환 금지), 외부 레시피 DB 미기록, `ext-` ID, 복합 메뉴는 사용자 선택
