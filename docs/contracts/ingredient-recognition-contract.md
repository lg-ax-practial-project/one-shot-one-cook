# 재료 사진 분석 계약 v1 (PR 1)

담당: Agent 안지성 / Backend·Flutter 연동 협의. 이 계약은 실제 호출 가능한 **명시적 개발 Mock** 계약이다. Gemini는 PR 2에서 구현하며 지금 선택하면 PROVIDER_NOT_IMPLEMENTED다. 기존 운영 AGENT_MODULE과 run_menu_recognition은 변경하지 않았다.

## 호출과 반환

```python
from agent.entrypoints import run_ingredient_recognition
result = run_ingredient_recognition({"image_ref": image_ref})
# 실제 시그니처:
# (data: dict, *, resolver=None, provider=None, detailed=False) -> dict
```

입력은 IngredientRecognitionInput: 필수 image_ref:string, 선택 job_id/session_id/task_id:string|null. 기타 필드는 금지한다. Backend가 소유자·업로드 동의·Job 최신성을 확인한 뒤 호출한다. 사용자 요청으로 provider/resolver/scenario를 지정하지 못하게 한다. 반환은 Pydantic IngredientRecognitionOutput으로 검증한 JSON-safe **dict**다. [입력 schema](ingredient-recognition-input.schema.json), [출력 schema](ingredient-recognition-output.schema.json).

기본 응답 키는 schema_version=ingredient-recognition/v1, status, ingredients:[{name}], uncertain_ingredients:[{name,reason}], retake:null|{reason_code,reason,guidance}다. 이름은 NFKC/공백 정규화·중복 제거한다. SUCCESS는 확정 재료가 하나 이상이며 retake=null이어야 한다. 재촬영/비식재료는 두 재료 배열이 비어 있고 안내가 필요하다. 확정·불확실 재료 중복과 상태/사유 모순은 거부한다. 무게·인분·신선도·내부 상태는 판정하지 않는다.

## 정상·재촬영·비식재료

```json
{"schema_version":"ingredient-recognition/v1","status":"SUCCESS","ingredients":[{"name":"감자"},{"name":"양파"},{"name":"당근"}],"uncertain_ingredients":[{"name":"대파","reason":"일부가 가려져 확실하지 않습니다."}],"retake":null}
```

```json
{"schema_version":"ingredient-recognition/v1","status":"RETAKE_REQUIRED","ingredients":[],"uncertain_ingredients":[],"retake":{"reason_code":"BLUR","reason":"사진이 흐려 식재료를 구분하기 어렵습니다.","guidance":"식재료 전체가 보이도록 초점을 맞추고 다시 촬영해 주세요."}}
```

```json
{"schema_version":"ingredient-recognition/v1","status":"NOT_INGREDIENT","ingredients":[],"uncertain_ingredients":[],"retake":{"reason_code":"NOT_INGREDIENT","reason":"식재료를 찾지 못했습니다.","guidance":"식재료 전체가 보이도록 초점을 맞추고 다시 촬영해 주세요."}}
```

사유 코드는 BLUR/LOW_LIGHT/OCCLUDED/TOO_FAR/GLARE/UNIDENTIFIABLE/NOT_INGREDIENT다. 재촬영과 비식재료는 정상 업무 결과다. 기존 Worker의 waiting_input은 PhotoOutput의 질문+답변 계약이므로 이 응답을 그대로 넣을 수 없다. 재료 사진 Job의 독립 결과를 저장하고 Flutter에서 새 업로드 또는 재료 확인으로 이어주는 확장이 필요하다.

## Image Resolver 및 보안 경계

Backend는 기존 app.services.photos.save_photo의 `photos/img_<uuidhex>.jpg` 참조를 그대로 전달한다. 기본 StoredImageResolver는 app.core.config.DATA 아래 **photos/img_32자리소문자hex.jpg/png/webp**만 읽는다. URL·절대경로·상위경로·백슬래시·허용 저장소 밖으로 향하는 symlink/reparse 경로를 거부한다. 인증 책임을 이 Resolver로 대체하지 않는다. bytes를 반환하는 ImageResolver Protocol을 신뢰한 서버 코드에서 주입할 수 있다.

공통 preprocess_image는 파일 크기 확인→실제 JPEG/PNG/WebP 형식·헤더 픽셀 검사→손상 검증→EXIF 방향 반영→RGB/긴 변 최대1600→EXIF 없는 JPEG로 만든다. HEIC 미지원은 명시적으로 안내한다. 초기 상한10MiB/4천만픽셀(Backend 업로드의 현행5MiB/1600만픽셀 제한은 그대로 유지). Agent는 운영 업로드 제한을 완화하지 않는다. 내부 경로·EXIF·키·Provider 예외 원문은 응답/로그에 내보내지 않는다.

## 환경·Mock 호출

PR 1은 RECOGNITION_VISION_PROVIDER=mock을 **명시해야** 한다. APP_ENV는 local/development/dev/test에서만 허용한다(기존 기본 local). RECOGNITION_MOCK_SCENARIO 기본 success, 선택 retake_blur/not_ingredient/temporary_error/permanent_error. 주입한 Mock도 매 호출 환경을 재검사한다. production은 차단하며 Gemini 실패를 Mock으로 대체하지 않는다. Mock 시나리오는 파일명과 무관하다.

backend 폴더에서 개발 프로세스 예:

```powershell
$env:APP_ENV = 'local'
$env:RECOGNITION_VISION_PROVIDER = 'mock'
$env:RECOGNITION_MOCK_SCENARIO = 'success' # retake_blur, not_ingredient 등
# 기존 Backend 저장소의 소유권 검증된 참조를 호출한다.
.venv/Scripts/python.exe -c "from agent.entrypoints import run_ingredient_recognition; import json; print(json.dumps(run_ingredient_recognition({'image_ref':'photos/img_<실제32자리hex>.jpg'}),ensure_ascii=False))"
```

테스트의 임시 합성 이미지로 호출하려면 backend에서 `python -m pytest -q agent/tests/test_recognition_contract.py`를 실행한다. 실제 사진 인식 정확도 검증이 아니다. 다른 저장소를 쓰는 개발 코드는 StoredImageResolver(root=trusted_root)를 서버 인자로 주입한다. 파일 업로드·개발용 저장소/CLI는 PR 2에서 제공한다.

RECOGNITION_IMAGE_MAX_BYTES(기본10485760, 최대20971520), RECOGNITION_IMAGE_MAX_PIXELS(기본/최대40000000), RECOGNITION_IMAGE_MAX_SIDE(기본/최대1600, 최소64)로 제한을 낮출 수 있다. .env를 자동 수정하지 않는다. detailed=True는 별도 {result,analysis}를 반환하며 analysis에 provider=mock/model/hash/크기/시간/calls=1/validation_issues를 기록한다. 이 wrapper를 기존 Job result로 임의 삽입하지 않는다.

## 예외·재시도

실제 모듈 `agent.recognition.errors`:

- RecognitionTemporaryError: ConnectionError 호환, retryable=true. 코드 PROVIDER_TIMEOUT/PROVIDER_TEMPORARY/PROVIDER_RATE_LIMIT. 시스템 장애를 RETAKE_REQUIRED로 바꾸지 않는다.
- RecognitionPermanentError: retryable=false. IMAGE_REF_INVALID/IMAGE_UNAVAILABLE/IMAGE_TOO_LARGE/IMAGE_PIXELS_EXCEEDED/IMAGE_UNSUPPORTED/IMAGE_CORRUPT는 새 파일 안내, CONFIGURATION_ERROR/PROVIDER_NOT_IMPLEMENTED/MOCK_NOT_ALLOWED/PROVIDER_AUTHENTICATION/PROVIDER_MODEL_INVALID/PROVIDER_QUOTA_EXHAUSTED는 서버 설정/결제 한도 점검이다. 유효하지 않은 결과는 PROVIDER_RESPONSE_INVALID다.

예외 `.code`, `.message`, `.retryable`, `.as_dict()`는 안전한 고정 메시지만 제공한다. Mock temporary_error/permanent_error로 각 분류를 재현한다. PR 1 내부 자동 재시도는 없다. 기존 Worker는 ConnectionError를 최대 두 번 복구하지만 현재 새 함수 자체를 호출하지 않는다. 이후 Job 전체 예산·deadline을 통합해야 한다.

## 최신 Backend/Flutter에 필요한 변경만

PR #35의 Planning Fixture 미리보기는 이미 별도 PlanningPreview 계약으로 저장/조회되며 중복 요청하지 않는다. 이것은 live 상세 Planning 완료가 아니다. PR #37의 Flutter 재료 수정·추천 화면은 존재하지만 기존 MenuResult(source/detected_ingredients/recipe_ids/next_action)와 시연용 두 레시피 추천을 사용한다.

추가 작업은 ingredients_photo Job에서 새 함수를 선택, 새 입력/결과를 공통 모델·Job result Union/OpenAPI에 연결, 안전한 오류코드/재촬영·확인 UI 전달, 사용자 확정 재료의 실제 카탈로그 추천 계약 연결이다. dish_photo/link는 이번 계약에 연결하지 않는다. Backend 공통 모델·Worker·인증·AGENT_MODULE은 이번 PR에서 변경하지 않았다. 현재 Docker의 app/tests COPY와 운영 requirements에는 Agent/의존성이 없으므로 Worker/API 이미지에 소스·Agent SDK를 포함하는 별도 배포 연결이 필요하다.

실행 가능한 결과 예시는 [Mock 증거](../evidence/recognition/mock-contract-examples.json)에 있다. 실제 Gemini·사용자 사진은 PR 1에서 호출하지 않았다.
