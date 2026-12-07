# 메뉴 저장소 조회 오류 분석 및 수정

2026-12-07 KST · 기준 main `9e79e6d` · `fix/agent-catalog-unavailable`

## 1. 결론과 재현

**임시 `PYTHONPATH=.local/planning-deps`가 정상 `.venv`의 psycopg binary 구현을 가려, 느린 pure Python/system libpq 연결이 Agent의 3초 연결 제한을 초과했다.** DATABASE_URL 누락이나 Gemini 실패가 원인은 아니다.

사용자 증상은 사진 인식 성공 후 확정 재료 `감자, 양파, 당근, 미니 파프리카, 달걀`로 메뉴 추천을 누르면 `CATALOG_UNAVAILABLE`, 세션 Vision 1 / Embedding 0이었다. 같은 `.venv`, `backend/.env`, 실제 Repository·Recognition 요청으로 overlay 유무를 대조했다. 직접 SELECT 1만으로 판정하지 않았다.

| 동일 환경 대조 | 임시 overlay 사용 | 정상 .venv 사용 |
| --- | --- | --- |
| psycopg 버전 | 3.3.9 | 3.3.9 |
| `pq.__impl__` / libpq | python / 170006 | binary / 180004 |
| binary 모듈 | `psycopg_binary.pq` 없음(ModuleNotFoundError), compiled .pyd 없음 | import 성공 |
| 연결 제한 3초 | 4.687초 후 ConnectionTimeout | 0.078초, 성공 |
| 연결 제한 10초 대조 | 4.641초, 성공 | 0.047초, 성공 |
| 실제 확정 재료 요청 | CATALOG_UNAVAILABLE, Embedding 0 | CANDIDATES, 실제 DB 후보 3, Embedding 1 |

10초는 원인 분리 실험에만 사용했다. 코드의 3초 제한을 늘리지 않았다. psycopg의 python 구현은 시스템 libpq를 사용하고 binary 구현은 번들 라이브러리를 사용한다([공식 pq 문서](https://www.psycopg.org/psycopg3/docs/api/pq.html), [공식 설치 문서](https://www.psycopg.org/psycopg3/docs/basic/install.html)). 버전 번호가 같아도 실제 로딩 구현이 달랐다. 정상 `.venv` 직접 접속과 임시 경로를 쓰는 Agent는 동일 드라이버 실행 환경이 아니었다.

## 2. 실패 위치와 배제한 원인

```text
playground.recognition_panel.render_recognition (확정 재료로 메뉴 추천)
→ agent.entrypoints.run_menu_recognition_detailed
→ agent.recognition.graph.recognize_menu
→ agent.recognition.nodes.retrieve_candidates
→ agent.recognition.retrieval.CatalogRepository.vector_search
→ CatalogRepository.metadata
→ agent.planning.repository.read_planning_catalog
→ psycopg.connect: psycopg.errors.ConnectionTimeout
→ CatalogUnavailable → RecognitionTemporaryError(CATALOG_UNAVAILABLE)
```

metadata 확인은 Embedding 생성보다 먼저 실행된다. 재현한 실패에서 Embedding 0을 확인했다. UI 누적량만으로 임의의 모든 실패가 같은 단계라고 단정하지 않는다. 메뉴명 exact-title도 `_rows → read_planning_catalog → connect`에서 같은 overlay 오류를 재현했다.

동일 Agent의 읽기 전용 connection helper로 확인한 사실:

- `DATABASE_URL`은 없고 개별 DB 변수로 연결 가능하다. 해당 fallback은 기존 코드가 이미 지원한다.
- search_path는 `"$user", public`, transaction_read_only는 on. oneshot USAGE와 dishes/recipes/catalog_embedding_pilot/appliance_specs SELECT 권한 모두 true.
- dishes 1,675 / recipes 1,675 / embedding rows 1,751 / appliance_specs 76. 실제 조인·원본 재조회 성공.
- pgvector extension schema public. 기존 `text-embedding-3-large` / 1,536차원 metadata·벡터 연산 성공. SQL 컬럼·스키마·권한·차원 불일치 배제.
- DB endpoint/사용자/비밀번호/DSN/키 값은 기록하지 않았다. DB 데이터·스키마·권한 변경 0.

별도 초기화 문제도 확인했다. 새 프로세스에서 개발 토큰 두 개가 없으면 Backend 설정 import가 `Local integration stack needs two distinct development tokens.`로 거부되어 CONFIGURATION_ERROR가 발생했다. 이는 사용자의 CATALOG_UNAVAILABLE와 구별한다. 개발 launcher가 누락된 토큰을 프로세스 내부에서만 생성하며 기존 인증 가드는 유지한다.

## 3. 변경 파일과 동작

| 파일 | 변경 |
| --- | --- |
| `backend/playground/bootstrap.py` | 정확한 legacy overlay 경로만 제거, Agent import 전 dotenv 로딩, 개발 환경 검사·누락된 토큰 프로세스 초기화, 이미 로딩된 잘못된 드라이버는 재시작 요구 |
| `backend/playground/launch.py` | `.venv` Python 강제·선언된 패키지/driver preflight·깨끗한 자식 환경으로 loopback Streamlit 실행. 명시적 모델 옵션 지원 |
| `backend/playground/main.py` | bootstrap을 Agent/Backend import 앞으로 이동. 네이티브 모듈을 강제 unload하지 않음 |
| `backend/playground/recognition_panel.py` | 모델 미설정 시 명시적 안내. 기존 환경값을 UI 기본값으로 사용, 자동 모델 선택 없음 |
| `backend/agent/planning/repository.py` | 실패 stage(connect/query/configuration/driver_import), 예외 type/module/sqlstate/driver 구현만 개발 로그. 메시지/DSN/SQL 파라미터/traceback 미출력. 의미 검증 예외를 DB 장애로 오분류하지 않음 |
| `backend/agent/tests/test_catalog_environment.py` | 외부 API 없는 회귀 5개: overlay 격리·설정 보존, 개발 전용/파일 미변경, 재시작, timeout 로그 비밀정보 제거, SQL/의미 예외 구분 |
| `backend/playground/README.md`, 본 보고, 문서 색인·handoff·이전 보고 주석 | 실행 명령과 환경 전제·실측 기록 |

오류 시 사용자에게는 안전한 기존 CATALOG_UNAVAILABLE를 유지하고 Fixture로 자동 전환하지 않는다. SQL·벡터 기준·요청/응답 스키마·검수/READY·가전 안전 규칙은 유지한다. `.local`을 삭제하거나 `.env`를 수정하지 않았다.

## 4. 실제 검증

### A. 확정 재료 텍스트 및 B. 메뉴명

위 5개 재료로 실제 Graph 결과 CANDIDATES. DB 원본 ID/version과 매칭 재료를 재검증했다.

| 메뉴 | 실제 recipe_id / version | 일치 재료 | cosine distance |
| --- | --- | --- | --- |
| 옥수수감자샐러드 | FS-733-v1 / 1 | 감자, 달걀 | 0.27603587486024384 |
| 감자수프 | MF-334-v1 / 1 | 감자, 양파 | 0.27625690008296366 |
| 채소피클 | MF-491-v1 / 1 | 당근 | 0.26875090011270353 |

모두 UNREVIEWED. 후보 정렬은 기존 재료 일치 후 거리 기준이다. 메뉴명 `카레라이스`는 MF-8-v1/version1, exact_title, Embedding 0, 약 0.14초. `김치볶음밥` 직접 CatalogRepository exact-title도 MF-320-v1을 반환했다.

### C. 실제 사진 → 재료 수정 → 추천 → Planning 브라우저

실제 파일 `backend/playground/samples/recognition/multiple_01.jpg`를 육안으로 먼저 확인하고 localhost:18509에서 업로드했다. 사진은 도마 위 양파·당근·셀러리이며 사용자의 5개 재료 사진으로 주장하지 않는다. Gemini `gemini-3.5-flash-lite` 실제 분석은 SUCCESS, 양파/당근/셀러리, 3.063초, Vision 1. 이후 **재료 편집 기능 검증으로** 확정 목록을 사용자 제시 5개로 수정하고 추천 버튼을 눌렀다.

브라우저에 위 실제 후보 3개가 표시되었고 세션 누계 Vision1/Embedding1/LLM0/Search0/Extract0, 4.673초였다. 옥수수감자샐러드 선택 → 목표 3인분 → 가전 미선택·도구 `{}`·외부 Planning 분석 off → Planning 실행 성공. FS-733-v1/version1, target_servings3, data_mode live, **LIMITED / execution_ready=false**, CURATED_MISSING·REFERENCE_ONLY, BASE_SERVINGS_MISSING. 원본 재료량은 참고값으로 남고 인분 보정을 임의 계산하지 않는다. Planning 약 0.079초, 추가 외부 호출 0. 조리 시작 제한 유지. 브라우저 최종 누계 elapsed 4.752초.

### 참고 영상과 회귀

FS-2958-v1 기존 로컬 캐시 warm: cache_hit=true, 요청 0.656초, Gemini0/YouTube search0/details0. 저장된 최초 분석 소요 12.828초는 이번 요청 시간이 아니다. 새 추천 메뉴에 영상 모델을 자동 지정하지 않아 추가 영상 분석은 실행하지 않았다.

전체 회귀 **603 passed, 1 skipped, 29.20초**(기존 598 + 신규 5). Windows symlink 권한 시험 1개는 기존 skip이다. `APP_ENV=test`와 서로 다른 프로세스 전용 개발 토큰을 주입하고 PYTHONPATH를 제거한 `.venv`에서 `python -m pytest agent/tests tests -q --basetemp=.local/pytest-catalog-all2`를 실행했다. 첫 제한 환경 실행은 Streamlit AppTest에서 정지하여 중단했고 정상 로컬 실행으로 위 결과를 확인했다. 사전 기존 UI·신규 환경 테스트 9개 통과, 의존성 `uv pip check` 92패키지 호환. 단위 테스트는 외부 API 0, 실제 DB/API 검증은 별도 명시 실행이다.

세부 실측은 [키·DB 접속정보를 제외한 증거 JSON](../evidence/recognition/catalog-fix-validation.json)에 기록했다.

이번 오류 수정 세션 실제 애플리케이션 API 합계: **Gemini Vision1, OpenAI Embedding3**(정상 환경 초기 대조1 + bootstrap 후 재현1 + 실제 브라우저1). OpenAI Planning LLM0, Tavily Search/Extract0, YouTube search/details0, 영상 Gemini0. 실패 overlay 재현은 metadata 연결 전 단계에서 멈춰 Embedding0. 문서 조회용 검색은 이 애플리케이션 API 합계에 포함하지 않는다.

## 5. 최종 환경·실행

Windows `backend/.venv` Python, psycopg3.3.9 binary/libpq180004, Streamlit1.68.0. 의존성 선언은 기존 requirements.txt + requirements-dev.txt(Agent 포함)를 사용하며 패키지 업그레이드나 운영 requirements 수정은 필요 없었다. 새 환경 설치/검사는 [Playground 실행 안내](../../backend/playground/README.md).

`backend` 폴더에서:

```powershell
.\.venv\Scripts\python.exe playground/launch.py --check
.\.venv\Scripts\python.exe playground/launch.py --port 18509 --vision-model gemini-3.5-flash-lite
```

모델은 이번 실제 요청에서 검증한 명시적 실행 예시다. 환경 `RECOGNITION_VISION_MODEL`이 있으면 옵션 없이 그 값을 사용한다. 모델 기본값 하드코딩 없음. 참고 영상은 필요 시 확인한 모델을 별도 `--video-model`로 지정한다.

DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD 또는 DATABASE_URL, OPENAI_API_KEY, GEMINI_API_KEY를 기존 backend/.env에서 읽는다. 실제 Planning 근거 기능을 선택할 때는 기존 PLANNING_LLM_MODEL/TAVILY_API_KEY 설정을 사용한다. **임시 PYTHONPATH 불필요**. 이미 잘못된 네이티브 모듈을 로딩한 서버는 종료 후 새 launcher로 시작한다. API 키·DB 값·영구 환경파일은 변경/출력하지 않는다.

## 6. Backend 영향과 남은 제한

- 직접 재현은 로컬 Streamlit 개발 실행 환경의 의존성 shadowing 문제다. 운영 이미지가 동일 overlay를 사용한다는 증거는 없다. 운영도 잘못된 패키지 경로나 드라이버면 같은 timeout 가능성은 있지만 이번에 운영 API/Worker 실행으로 검증하지 않았다.
- Repository의 안전한 진단은 실제 Agent를 호출하는 환경에도 적용된다. 운영에서 timeout을 늘리거나 인증을 우회하는 수정은 없다. 개발 토큰 초기화는 Playground 전용이며 Worker/API에서 사용하지 않는다.
- 기존 [C1–C5 계약 충돌](../contracts/agent-backend-handoff.md)은 해소되지 않았고 새 필드 충돌은 추가되지 않았다. C5 의존성 설치 시 `.local` overlay가 아닌 선언된 패키지와 실제 드라이버 구현을 검증해야 한다는 환경 전제를 추가했다. Backend 담당자의 코드·Docker·운영 AGENT_MODULE은 수정하지 않았다.
- 실제 READY 미확보, 운영 Backend 상세 Planning/Cooking/영상 미연결, 실제 Flutter·가전 제어·실조리 미검증은 그대로다. 이번 LIMITED는 기대한 안전 제한이며 성공을 위해 READY로 올리지 않는다.
- `미니 파프리카`와 원본 `미니파프리카`의 띄어쓰기 일치는 기존 처리 범위 밖으로 남아 채소피클의 추가 재료로 표시된다. 이번 DB 장애 수정에서 별칭 확장으로 범위를 넓히지 않았다.
- 기존 공개 사진 한 장으로 기능 흐름을 확인했다. 새로운 Vision 정량 정확도 평가를 수행한 것으로 해석하지 않는다. 실제 파일/expected.json/.local/사용자 개인 D5 문서는 Git 제외·보존한다.
- PR·main CI/ECR 최종 식별자와 결과는 병합 후 채팅 및 로컬 handoff-status에 기록한다. 운영 배포를 실행한 것으로 보고하지 않는다.
