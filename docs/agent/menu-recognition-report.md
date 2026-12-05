# Menu Recognition R1·R2 개발 보고

기준: PR 1(#41, 0634290) 위의 `feat/agent-menu-recognition`. 계약 세부는 [연동 계약](../contracts/ingredient-recognition-contract.md), 실측 원본은 [공개 이미지 평가 JSON](../evidence/recognition/public-image-evaluation.json)과 [Mock 예시](../evidence/recognition/mock-contract-examples.json)에 있다.

## 1. 구조

```text
validate_input ─┬─ IMAGE ─────── inspect_image → validate_vision ──────────────┐
                ├─ INGREDIENTS ─ retrieve_candidates → validate_candidates ────┤
                ├─ TEXT ──────── inspect_text → (exact_lookup | retrieve) ─────┤→ finalize
                └─ MENU_ID ───── exact_lookup → validate_candidates ──────────┘
```

- LangGraph `StateGraph(RecognitionState)`, `agent/recognition/graph.py`. 각 노드의 시간·누적 호출 수를 `execution_trace`에 기록한다.
- 사진 분석은 재료 결과까지만 반환하고 끝난다. 사용자가 재료를 고친 뒤 INGREDIENTS로 별도 요청한다. Graph 안에서 사용자 입력을 기다리지 않는다.
- 예산은 기존 Planning `RequestRuntime`을 재사용한다: 요청당 30초, Vision 2, Embedding 2, LLM 2.

| 진입점 (`agent.entrypoints`) | 역할 |
| --- | --- |
| `run_ingredient_recognition` | 사진 → ingredient-recognition/v1 (PR 1 계약 유지, `runtime` 인자만 추가) |
| `run_menu_recognition_detailed` | IMAGE/INGREDIENTS/TEXT/MENU_ID → menu-recognition/v1 후보 |
| `run_selected_menu_planning` | 선택 메뉴 버전 고정 후 기존 `run_plan_detailed` 호출 |
| `run_menu_recognition` | 기존 운영 MenuResult 진입점, 변경 없음 |

## 2. Vision

- Provider: Gemini REST `generateContent`, 모델 `gemini-3.5-flash-lite`(Codex가 선택·검증, 이번에 재사용). JSON schema 구조화 응답, 1회 요청으로 품질과 재료를 함께 관찰한다.
- Gemini는 `VisionObservation`(품질 이슈, 분석 가능 여부, 확정/불확실 재료, 제안 상태, 재촬영 사유)만 내고 Python `finalize_observation`이 상태를 확정한다. 모순이면 PROVIDER_RESPONSE_INVALID로 1회만 재요청한다.
- 실제 실패를 Mock·재촬영으로 바꾸지 않는다. 일시/영구 오류 구분은 계약 문서 표 참조.
- 이미지 처리: 저장 → image_ref → 제한된 Resolver → 형식·크기·픽셀·손상 검사, EXIF 방향, RGB, 긴 변 1600, EXIF 제거 JPEG. Backend·CLI·Streamlit이 같은 경로를 쓴다.

## 3. 벡터 검색과 Planning 연결

- 기존 `catalog_embedding.query_vector`(text-embedding-3-large, 1536차원), `PILOT_MAX_COSINE_DISTANCE=0.50`, `oneshot.catalog_embedding_pilot`을 그대로 쓴다. 검색 전에 저장된 모델·차원을 확인한다. 새 임베딩 생성·DB 변경은 없다.
- 후보마다 `oneshot.recipes` 원본과 recipe_id·dish_id·version 일치를 재확인하고, 재료가 하나도 겹치지 않으면 버린다. 정렬은 일치 재료 수 → 거리 → 검수 여부.
- 실측(실제 DB): `감자, 양파, 당근` → 당근잎 감자전·야채칩·감자조림(모두 UNREVIEWED, 거리 0.21~0.27), Embedding 1회 2.9초. `MF-334-v1` MENU_ID → exact_id, 외부 호출 0회.
- Planning: 선택 메뉴 MF-334-v1 v1, 3인분, 매운맛 low, 가전 catalog:BEF3AMB4 → LIMITED(CURATED_MISSING, REFERENCE_ONLY), execution_ready=false. 같은 입력의 기존 `run_plan_detailed` 결과와 동일하다. 검수 데이터가 없는 레시피는 참고 경로에서 멈춰 가전 설정 계산까지 가지 않는다. 버전을 2로 바꾸면 RECIPE_VERSION_CHANGED로 멈춘다.
- 이 LIMITED는 연동 실패가 아니다. 다만 **실제 조리를 시작할 수 있는 READY 레시피는 아직 확보되지 않았다.**

## 4. 실제 이미지 평가

테스트셋(로컬 전용, Git 제외): Wikimedia Commons 공개 원본 10장(정상 5, 복합 3, 비식재료 2) + Pillow 변형 6장(흐림 2, 어두움 2, 가림 2, 정상 원본에서 파생). 출처·라이선스·SHA-256·변형 방법·파생 관계는 평가 JSON에 있다. 라벨과 제외 사유는 Gemini 호출 전 고정했고(expected.json SHA-256 잠금, 이번 확인에서도 16장 해시와 라벨 해시 모두 일치) 모델 응답을 보고 바꾸지 않았다.

정량 제외 4장: 파 종류·샬롯 식별이 모호한 복합 2장, 인위적 가림의 잔여 단서로 판정이 모호한 가림 2장. 정량 분모는 12장이다.

1차 전체 실행(Codex, 16요청·Vision 16회): 15 실행, 1 실패, 0 미실행.

| 지표 | 결과 |
| --- | --- |
| 상태 정확도(유효 응답 기준) | 11/11 |
| 상태 작업 성공률(정량 전체 요청 기준) | 11/12 (실패 1은 시스템 오류) |
| 식재료 Precision / Recall (정량 SUCCESS 실행 5장) | 7/7 / 7/7 |
| 재촬영 Precision / Recall | 4/4 / 4/4 |
| 재촬영 사유 일치 | 4/4 |
| 비식재료 판정 | 2/2 |
| 응답 시간(실행 15건) | 평균 8.94초, 중앙값 8.86초, 7.04~11.96초 |

- 실패 1건: normal_01(감자), PROVIDER_TIMEOUT. Vision 호출 1회가 요청 전체 30초 예산(EXTERNAL_DEADLINE)을 다 쓰고 끝났다. 재시도 없음. Provider 내부 지연 원인은 확인하지 못했다(미확인). RETAKE_REQUIRED로 집계하지 않았고 30초 제한도 바꾸지 않았다.
- 재평가(별도 기록): normal_01 1회 → SUCCESS/감자, 6.76초. 같은 이미지는 앞선 단독 연결 시험에서도 SUCCESS(9.55초)였다.
- 정량 제외 표본(기능 확인): 복합 2장 모두 SUCCESS였으나 리크·파·샬롯 세부 구분은 라벨과 달랐다. 가림 2장은 RETAKE_REQUIRED, 사유는 OCCLUDED 1·UNIDENTIFIABLE 1.
- 메뉴 Top-1/Top-3 적중률: 정답 메뉴 라벨이 없어 계산하지 않았다.
- 한계: 16장 초기 기능 검증용이며 사용자 실사진·대규모 최종 평가셋을 대체하지 않는다. 변형 6장은 원본 3장에서 파생되어 독립 표본이 아니다.

이번 세션 실제 API 호출: Gemini Vision 4회(재평가 1, 브라우저 3), OpenAI Embedding 2회, LLM 0회.

## 5. Streamlit·CLI 검증

실제 브라우저(Claude 앱 내장 브라우저)에서 `playground/main.py`의 Menu Recognition 탭을 조작했다. 파일은 Streamlit 업로드 위젯에 실제 파일로 넣었다(로컬 샘플 원본 바이트 그대로).

| 단계 | 결과 |
| --- | --- |
| 정상 normal_03 업로드 → 분석 | SUCCESS/양파, Vision 1회. session 저장소에 `recognition/img_<hex>.jpg` 생성 |
| 재료 수정 `양파, 감자` → 추천 | CANDIDATES 3개(감자수프 등), Embedding 1회, Vision 추가 호출 없음 |
| 메뉴 선택·3인분·매운맛·가전 입력 → Planning | LIMITED · live, 제한 사유 표시, 실행 버튼만으로 조리 불가 안내 |
| 새 파일 blur_01 업로드 | 이전 사진 결과·후보·계획이 모두 사라짐 |
| blur_01 분석 | RETAKE_REQUIRED/BLUR, 재촬영 안내 표시, 추천 버튼 비활성 |
| nonfood_01 분석 | NOT_INGREDIENT, 재촬영 안내 표시 |

- 누적 호출량 표시는 사진 3장에 Vision 3회로, 재렌더링에 의한 중복 호출은 없었다. Provider·모델은 입력란과 분석 상세에 표시된다.
- 브라우저에서 확인하지 않은 것: HEIC 업로드 거부, 메뉴 변경 시 계획 무효화(AppTest로만 확인), TEXT 자유 문장의 LLM 분기, 2개 메뉴 동시 Planning.
- CLI(`python -m agent.recognition.cli`): `--image`(normal_01 재평가), `--text "감자, 양파, 당근"`, `--menu-id MF-334-v1` 실행 확인. `--eval`은 기존 결과가 있어 다시 돌리지 않았다.

실행(backend 폴더, PowerShell):

```powershell
$env:DEMO_TOKEN_01 = "local-dev-01"; $env:DEMO_TOKEN_02 = "local-dev-02"   # 기존 app 설정이 요구하는 로컬 더미 값
$env:RECOGNITION_VISION_PROVIDER = "gemini"
$env:RECOGNITION_VISION_MODEL = "gemini-3.5-flash-lite"
.\.venv\Scripts\python.exe -m streamlit run playground/main.py --server.address 127.0.0.1
.\.venv\Scripts\python.exe -m agent.recognition.cli --image "playground/samples/recognition/normal_01.jpg"
.\.venv\Scripts\python.exe -m agent.recognition.cli --text "감자, 양파, 당근"
.\.venv\Scripts\python.exe -m agent.recognition.cli --menu-id MF-334-v1
```

backend/.env에 DEMO_TOKEN_01/02가 비어 있으면 카탈로그 검색이 CONFIGURATION_ERROR로 멈추므로 위 더미 값을 프로세스에만 설정한다(.env는 수정하지 않음).

## 6. 회귀 테스트

`APP_ENV=test DEMO_TOKEN_01=ci-token-01 DEMO_TOKEN_02=ci-token-02 python -m pytest agent/tests tests` (backend 폴더, 외부 API 호출 없음):

- 수집 428 / 통과 427 / 실패 0 / skip 1 (Windows symlink 권한이 필요한 경로 탈출 시험)
- 신규 52(test_recognition 48, test_recognition_playground 4), PR 1 계약 37(36 + skip 1), 나머지는 Planning 1~3차·Appliance·Backend 계약 회귀
- 이번에 고친 것: (1) `test_appliance_playground.py`가 삭제된 `playground/app.py`를 가리켜 5건 실패 → `main.py`로 경로만 수정. (2) Streamlit이 `backend/.env`를 읽어 개발자 키·모델이 UI 테스트에 들어가던 문제(실제 OpenAI 요청 1회 발생, 1건 실패) → `agent/tests/conftest.py`에 `dotenv.load_dotenv` 격리 fixture 추가. 테스트 조건은 바꾸지 않았다.

## 7. 운영 제한과 다음 작업

- 운영 AGENT_MODULE은 fixture 그대로다. Worker·Job 결과 타입·배포 이미지 연결은 Backend 요청 사항(계약 문서 4장)이다.
- 검수된 READY 레시피가 없다. 시연·Cooking P0 전에 검수 레시피 확보가 가장 중요한 후속 작업이다. 검수 데이터 임의 생성이나 게이트 완화로 READY를 만들지 않는다.
- 사진 1회 응답이 평균 약 9초, 최대 30초 예산 초과 사례 1건이 있다. 운영 전 사용자 실사진으로 지연·정확도를 다시 측정해야 한다.
- 범위 밖: Cooking Graph, R3(링크·완성 음식 사진·포장지·영상), 운영 DB 변경, 임베딩 재생성, ThinQ 제어.
