# Menu Recognition 연동 계약 (R1·R2)

2026-12-07 검색 품질 보완: 기존 후보 필드·enum은 유지한다. 재료 조합 DB 조회 후보는 ID/version 재검증 후 `retrieval_method=exact_id`, 거리=null이며, 조회 경로·활용/부족 설명은 기존 자유형 `statistics.recommendation_details[recipe_id]`에 담는다. 단순 미등록 메뉴는 다른 요리를 벡터로 대체하지 않고 기존 `NO_MATCH`/빈 후보를 반환한다. [점수·별칭·평가·제한](../agent/recognition-search-quality-report.md). Backend C1–C5 및 운영 모듈은 변경하지 않는다.

담당: Agent 안지성 / Backend 김민 협의. 기준 코드: `feat/agent-menu-recognition` (PR 2). 이 문서의 함수·필드·코드는 현재 소스 기준이며, 소스와 다르면 소스가 우선한다. 기존 운영 `run_menu_recognition`(MenuResult)과 `AGENT_MODULE`(현재 fixture)은 변경하지 않았다.

## 1. 사진 분석 (ingredient-recognition/v1)

```python
from agent.entrypoints import run_ingredient_recognition
from agent.recognition.errors import RecognitionTemporaryError, RecognitionPermanentError

result = run_ingredient_recognition({"image_ref": image_ref})        # -> dict
# 실제 시그니처
# run_ingredient_recognition(data: dict, *, resolver=None, provider=None,
#                            detailed=False, runtime=None) -> dict
```

- 입력(IngredientRecognitionInput): 필수 `image_ref: str`, 선택 `job_id`/`session_id`/`task_id: str|None`. 그 외 필드는 거부(INVALID_INPUT). [입력 schema](ingredient-recognition-input.schema.json)
- 반환: Pydantic 검증을 거친 JSON-safe dict. [출력 schema](ingredient-recognition-output.schema.json)
- `resolver`, `provider`, `runtime`은 신뢰된 서버 코드만 주입한다. 사용자 요청으로 지정하게 하지 않는다.
- `detailed=True`는 `{"result": <위 dict>, "analysis": {provider, model, image_hash, width, height, calls, elapsed_sec, observation, statistics, actual_api_calls}}`를 반환한다. 개발·평가용이며 Job result에 그대로 넣지 않는다.

### image_ref

Backend `app.services.photos.save_photo()`가 돌려주는 `photos/img_<32자리 소문자 hex>.jpg` 를 그대로 넘긴다. 기본 `StoredImageResolver`는 `app.core.config.DATA` 아래 `photos/img_[0-9a-f]{32}.(jpg|png|webp)`만 읽고 URL·절대경로·상위경로·저장소 밖 링크를 거부한다. 소유자·업로드 동의·Job 최신성 확인은 Backend 책임이며 Resolver가 대체하지 않는다.

모든 진입점(Backend, CLI, Streamlit, Mock 포함)은 같은 경로를 거친다: 저장 → image_ref → Resolver → `preprocess_image`(형식/크기/픽셀/손상 검사 → EXIF 방향 반영 → RGB, 긴 변 최대 1600 → EXIF 없는 JPEG) → Provider. CLI·Streamlit은 `DevelopmentImageStore`(backend/.local 하위, `recognition/img_<hex>.jpg`)에 저장한 뒤 image_ref로 호출하며 bytes를 직접 넘기지 않는다.

### 응답 3종

```json
{"schema_version":"ingredient-recognition/v1","status":"SUCCESS","ingredients":[{"name":"감자"},{"name":"양파"}],"uncertain_ingredients":[{"name":"대파","reason":"일부가 가려져 확실하지 않습니다."}],"retake":null}
```

```json
{"schema_version":"ingredient-recognition/v1","status":"RETAKE_REQUIRED","ingredients":[],"uncertain_ingredients":[],"retake":{"reason_code":"BLUR","reason":"사진이 너무 흐리거나 흔들려 재료를 식별할 수 없습니다.","guidance":"초점을 맞추어 밝은 곳에서 다시 촬영해 주세요."}}
```

```json
{"schema_version":"ingredient-recognition/v1","status":"NOT_INGREDIENT","ingredients":[],"uncertain_ingredients":[],"retake":{"reason_code":"NOT_INGREDIENT","reason":"식재료를 찾지 못했습니다.","guidance":"식재료가 잘 보이도록 다시 촬영해 주세요."}}
```

(위 RETAKE/NOT_INGREDIENT 문구는 실제 Gemini 브라우저 검증 응답이다. reason/guidance 문구는 모델이 생성할 수 있으므로 화면 분기는 `status`와 `reason_code`로만 한다.)

- `reason_code`: BLUR / LOW_LIGHT / OCCLUDED / TOO_FAR / GLARE / UNIDENTIFIABLE / NOT_INGREDIENT
- SUCCESS는 확정 재료 1개 이상, retake=null. RETAKE_REQUIRED/NOT_INGREDIENT는 두 재료 배열이 비고 retake가 있다.
- `uncertain_ingredients`는 확정 재료가 아니다. 사용자가 직접 확인한 경우에만 확정 목록에 더한다.
- 이름은 NFKC·공백 정규화, 대소문자 무시 중복 제거. 무게·인분·신선도·내부 상태는 판정하지 않는다.
- Gemini는 관찰(VisionObservation)만 제안하고, `agent.recognition.validator.finalize_observation`이 일관성을 검사해 최종 상태를 확정한다. 모순된 관찰은 PROVIDER_RESPONSE_INVALID다.
- RETAKE_REQUIRED와 NOT_INGREDIENT는 정상 업무 결과다. 시스템 오류가 아니며 재시도 대상이 아니다.

### 예외와 재시도 경계

| 예외 | retryable | 코드 | Backend 처리 |
| --- | --- | --- | --- |
| `RecognitionTemporaryError` (ConnectionError 하위) | true | PROVIDER_TIMEOUT, PROVIDER_TEMPORARY, PROVIDER_RATE_LIMIT, CATALOG_UNAVAILABLE | 기존 Worker의 ConnectionError 재시도(최대 2회)에 맞는다. Job deadline 안에서만 |
| `RecognitionPermanentError` (RuntimeError 하위) | false | IMAGE_REF_INVALID, IMAGE_UNAVAILABLE, IMAGE_TOO_LARGE, IMAGE_PIXELS_EXCEEDED, IMAGE_UNSUPPORTED, IMAGE_CORRUPT | 자동 재시도 금지. 새 사진 업로드 안내 |
| 〃 | false | CONFIGURATION_ERROR, PROVIDER_NOT_IMPLEMENTED, MOCK_NOT_ALLOWED, PROVIDER_AUTHENTICATION, PROVIDER_MODEL_INVALID, PROVIDER_QUOTA_EXHAUSTED, CALL_BUDGET_EXHAUSTED | 자동 재시도 금지. 서버 설정/한도 점검 |
| 〃 | false | PROVIDER_RESPONSE_INVALID, INVALID_INPUT, EMBEDDING_UNAVAILABLE, EMBEDDING_INCOMPATIBLE, RECIPE_VERSION_CHANGED | 자동 재시도 금지 |

- 모든 예외는 `.code`, `.message`(고정 안전 문구), `.retryable`, `.as_dict()`를 가진다. Provider 원문·경로·키는 담지 않는다.
- 한 호출의 예산: 전체 30초, Vision 최대 2회(형식이 깨진 응답 1회 재요청 포함), Embedding 최대 2회. 30초를 넘기면 PROVIDER_TIMEOUT(일시 오류)이다.
- 실제 Gemini 실패는 절대 Mock이나 RETAKE_REQUIRED로 바뀌지 않는다.
- 429는 응답에 RetryInfo가 있고 일/결제 한도 표시가 없을 때만 PROVIDER_RATE_LIMIT(일시), 그 외는 PROVIDER_QUOTA_EXHAUSTED(영구)다.

### Mock 설정

```dotenv
RECOGNITION_VISION_PROVIDER=mock
RECOGNITION_MOCK_SCENARIO=success   # retake_blur | not_ingredient | temporary_error | permanent_error
```

APP_ENV가 local/development/dev/test일 때만 허용하고 매 호출 재검사한다. Mock도 Resolver·전처리를 거친다. 예시: [Mock 실행 결과](../evidence/recognition/mock-contract-examples.json)

### 실제 Gemini 설정

```dotenv
RECOGNITION_VISION_PROVIDER=gemini          # 미설정 시 기본값도 gemini
RECOGNITION_VISION_MODEL=gemini-3.5-flash-lite
GEMINI_API_KEY=<secret>
```

모델 미설정이면 PROVIDER_MODEL_INVALID, 키 미설정이면 CONFIGURATION_ERROR이며 둘 다 API 호출 0회로 끝난다. REST `generateContent` + JSON schema 구조화 응답을 사용하고 httpx 자동 재시도는 끈다. 이미지 상한은 `RECOGNITION_IMAGE_MAX_BYTES`(기본 10MiB), `RECOGNITION_IMAGE_MAX_PIXELS`(기본 4천만), `RECOGNITION_IMAGE_MAX_SIDE`(기본 1600)로 낮출 수 있다. Backend 업로드 제한(5MiB/1600만 픽셀)은 그대로 둔다.

## 2. 메뉴 추천 (menu-recognition/v1)

```python
from agent.entrypoints import run_menu_recognition_detailed

result = run_menu_recognition_detailed({
    "kind": "INGREDIENTS",
    "ingredients": [{"name": "감자"}, {"name": "양파"}],   # 사용자가 확정한 재료
})
# run_menu_recognition_detailed(data: dict, *, repository=None, resolver=None,
#                               provider=None, runtime=None) -> dict
```

입력 `kind`와 그 값 하나만 넣는다(다른 필드가 있으면 INVALID_INPUT).

| kind | 필드 | 처리 | 외부 호출 |
| --- | --- | --- | --- |
| INGREDIENTS | `ingredients: [{name}]` (최대 60) | 기존 pgvector 검색 | Embedding 1 |
| TEXT | `text` (최대 500) | 정확한 메뉴명 → 쉼표 재료 목록 → 짧은 메뉴명 부분 일치 → 그 외 문장은 LLM 의도 구조화 | 0~1 LLM, 0~1 Embedding |
| MENU_ID | `menu_id` (recipe_id 또는 dish_id) | DB 정확 조회 | 0 (LLM·Embedding 생략) |
| IMAGE | `image_ref` | 사진 분석만 하고 끝냄(INGREDIENT_RESULT). 추천은 사용자 확인 후 INGREDIENTS로 다시 호출 | Vision 1 |

Graph는 사용자 입력을 기다리지 않는다. 사진 → 사용자 재료 확인 → 추천은 별도 두 요청이다.

반환:

```json
{"schema_version":"menu-recognition/v1","status":"CANDIDATES",
 "ingredient_result":null,
 "candidates":[{"dish_id":"dish-mf-334","recipe_id":"MF-334-v1","recipe_version":1,"menu_name":"감자수프",
   "matched_ingredients":["감자","양파"],"additional_ingredients":["대파","버터","육수"],
   "retrieval_method":"vector","cosine_distance":0.2869,"review_status":"UNREVIEWED"}],
 "issues":[],"statistics":{"embedding_calls":1,"llm_calls":0,"vision_calls":0,"elapsed_sec":2.9},
 "execution_trace":[{"node":"validate_input","elapsed_ms":0.1,"api_calls":{}}]}
```

- `status`: INGREDIENT_RESULT(IMAGE 입력) / CANDIDATES / NO_MATCH / LIMITED(지원하지 않거나 모호한 입력, `issues`에 사유)
- 후보는 최대 3개. `retrieval_method`: exact_id / exact_title / title / vector. vector일 때만 `cosine_distance`가 있다.
- `review_status`: REVIEWED(검수 데이터 존재·버전 일치) / UNREVIEWED / UNKNOWN. 현재 DB 후보는 대부분 UNREVIEWED이며 Planning은 LIMITED가 된다.
- 검색은 기존 `app.services.catalog_embedding`(text-embedding-3-large, 1536차원)과 `app.repositories.catalog.PILOT_MAX_COSINE_DISTANCE`(0.50), `oneshot.catalog_embedding_pilot`을 그대로 쓴다. 저장 모델·차원이 다르면 EMBEDDING_INCOMPATIBLE. 임베딩 재생성·새 모델 검색은 하지 않는다.
- 각 후보는 `oneshot.recipes` 원본과 recipe_id·dish_id·version 일치를 다시 확인한 뒤에만 반환한다.

## 3. 메뉴 선택 후 Planning

```python
from agent.entrypoints import run_selected_menu_planning

output = run_selected_menu_planning({
    "recipe_ids": ["MF-334-v1"],
    "selected_recipes": [{"recipe_id": "MF-334-v1", "recipe_version": 1}],   # 후보의 recipe_version
    "servings": 3,
    "preferences": {"MF-334-v1": {"spicy": "low", "salt": "normal"}},
    "appliance_ids": ["<등록 가전 ID>"],
}, appliance_provider=..., runtime=..., capacities=None)
# -> run_plan_detailed와 같은 DetailedPlanningOutput dict {plan, plan_status, task_drafts, execution_trace}
```

- 입력은 기존 PlanningRequest + `selected_recipes`(1~2개). `recipe_ids`와 순서까지 같아야 한다.
- 실행 전 원본·검수 레시피 버전을 고정(PinnedRepository)하고 다르면 RECIPE_VERSION_CHANGED(영구)로 멈춘다. 사용자에게 메뉴 재선택을 안내한다.
- 내부적으로 기존 `run_plan_detailed`를 그대로 호출한다. READY/LIMITED/BLOCKED 정책은 바꾸지 않았다.
- `runtime`을 넘기지 않으면 live 모드의 기본 `live_runtime()`이 실제 LLM·근거 검색을 쓸 수 있다. 외부 호출 없이 실행하려면 `runtime=RequestRuntime()`을 넘긴다.
- 검수 데이터가 없는 레시피는 CURATED_MISSING/REFERENCE_ONLY로 LIMITED이며 가전 설정 계산 단계에 들어가지 않는다. 정상 결과이며 조리 시작은 불가하다.

## 4. 12/8 게스트 흐름 API

- 재료 사진은 기존 `ingredients_photo`로 인식하고, 사용자가 확인한 최종 재료 목록을 `GET /v1/catalog/recipes?ingredient=…`에 넘긴다. 응답은 보유 재료 `used`, 미확인 재료 `missing`과 매칭 근거 `match_reason`을 포함한다. 기본 조미료만 겹친 후보는 제외한다.
- 음식 사진 `dish_photo`는 Vision이 관찰한 `dish_name`, 재촬영이 필요할 때 `retake`를 반환한다. 앱은 메뉴 이름으로 카탈로그를 조회한다. 이름을 특정할 수 없으면 직접 입력할 수 있다. 카탈로그에 없는 이름은 실제 레시피를 추가하기 전까지 지원하지 않는다.
- 카탈로그 레시피를 선택하면 `POST /v1/sessions`의 `guide_mode=reference`로 기준 레시피 세션을 만든다. 레시피 ID는 하나이며 취향과 가전 설정을 보내지 않는다. 원본 단계 순서대로 진행하고 사용자 확인으로 각 단계를 완료한다. 이력 저장에는 기존 별도 동의가 필요하다. 이 경로는 원본 안내를 제공하며 맞춤 계산, 조리 상태 판정, 가전 명령은 수행하지 않는다.
- 기준 레시피 상태는 세션의 `guide_mode`, `recipe_title`로 식별한다. 이력 재조회와 다시 만들기에 같은 제목과 레시피 ID를 사용한다.

## 5. 기존 Backend(PR #35, #37, #42)와의 차이와 요청 사항

확인한 현재 상태:

- PR #35 Planning 미리보기(PlanningPreview)는 이미 반영됨. 다시 요청하지 않는다.
- PR #37 Flutter 재료 수정·추천 화면은 있으나 `app.services.menu.recommendations`가 고정 RECIPES/REQUIRED 두 레시피만 쓴다.
- Worker(`app/workers/jobs.py`)는 `menu_recognition` Job에서 `agent.run_menu_recognition`을 호출하고 결과를 MenuResult로 저장한다. 새 사진 분석 함수는 호출하지 않는다.
- Worker는 `TimeoutError`/`ConnectionError`만 재시도하고, 그 밖의 예외는 AGENT_CONTRACT_ERROR로 저장한다. `RecognitionPermanentError`는 RuntimeError라서 지금 구조에서는 코드가 사라진다.
- Dockerfile은 `app`, `tests`만 복사하고 `requirements.txt`에 langgraph·openai 등 `requirements-agent.txt` 의존성이 없다. 운영 이미지에 Agent가 없다.

Backend에 요청하는 변경(이번 PR에서는 Backend 코드를 수정하지 않았다):

1. `ingredients_photo` Job: Worker가 `run_ingredient_recognition({"image_ref": job.input.image_ref, "job_id":..., "session_id":..., "task_id":...})`를 호출하고, 결과를 ingredient-recognition/v1 그대로 새 Job result 타입(예: `IngredientRecognitionResult`)으로 저장한다. MenuResult로 손실 변환하지 않는다. 공통 Job result Union과 OpenAPI에 추가한다.
2. 상태 분기: SUCCESS → 재료 확인 화면(확정 + 불확실 재료 따로 표시). RETAKE_REQUIRED/NOT_INGREDIENT → Job은 completed로 두고 `retake.guidance`를 보여 준 뒤 새 업로드 요청으로 잇는다. 실패 Job으로 만들지 않는다.
3. 예외: `RecognitionTemporaryError`는 기존 ConnectionError 재시도 경로를 그대로 쓴다(최대 2회, Job deadline 안). `RecognitionPermanentError`는 `except RecognitionPermanentError as e: fail_job(..., e.code)`로 재시도 없이 실패 처리하고 `e.code`를 사용자 안내에 매핑한다. 일반 Exception 분기보다 먼저 잡아야 한다.
4. 확정 재료 추천: `recommendations()`의 고정 목록 대신 `run_menu_recognition_detailed({"kind":"INGREDIENTS","ingredients":[{"name":x} for x in confirmed]})`의 `candidates`를 응답으로 변환한다(recipe_id, menu_name, review_status, matched/additional 재료). 메뉴 선택 시 `recipe_version`을 함께 보관해 Planning 요청의 `selected_recipes`로 넘긴다.
5. 배포: 운영 이미지에 `agent/` 소스와 `requirements-agent.txt` 의존성을 포함하고 Worker 환경에 `RECOGNITION_VISION_MODEL`, `GEMINI_API_KEY`를 Secret으로 주입한다.
6. AGENT_MODULE 전환 전 조건: (a) 위 1~5 반영, (b) 운영 이미지 안에서 Mock 시나리오 5종 계약 테스트 통과, (c) 실제 키로 정상·재촬영·비식재료 각 1건 스모크, (d) 검수된 READY 레시피 최소 1개 확보 또는 LIMITED 화면 처리 합의.

dish_photo, 링크 입력은 이번 계약 범위가 아니다.
