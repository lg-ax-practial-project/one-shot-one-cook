# 김민의 API 서버

Docker Desktop을 켜고 저장소의 backend 폴더에서 실행해. 별도 Python 설치나 AI 키 없이 사용할 수 있어.

```powershell
.\run.cmd
.\check.cmd inputs
.\check.cmd
.\test.cmd
```

| 명령 | 확인할 것 |
| --- | --- |
| `.\run.cmd` | FastAPI, Redis, Celery 워커가 모두 준비되면 터미널이 돌아와. 코드를 고친 뒤 다시 실행하면 새 코드로 재시작해. |
| `.\check.cmd inputs` | 재료 사진 → 재료 확인·메뉴 추천, 완성 음식 사진 → 후보, 공유 링크 → 후보, 메뉴명 → 검색. 마지막 줄은 PASS야. |
| `.\check.cmd` | 테스트 사진 생성 → 계획 접수 → 조리 시작 → 사진 접수 → 재촬영 → 추가 질문·답변 → 완료·이력까지 실행해. 마지막 줄은 PASS야. |
| `.\check.cmd "C:\사진\감자.jpg"` | 같은 흐름에 내 사진을 사용해. 결과는 연결 확인용 고정 응답이야. |
| `.\test.cmd` | 임시 DB로 응답 형식, 인증, 소유권, 중복 접수, 오래된 결과, 실패 복구를 검사해. |

서버 주소는 [로컬 API](http://127.0.0.1:8000/docs)야. Windows의 8080은 다른 프로세스가 사용해서 컴퓨터 쪽은 8000, 컨테이너 안은 팀 예시대로 8080을 써. Mac·Linux에서는 `docker compose -f compose.yaml up -d --build --wait` 후 `docker compose -f compose.yaml exec -T api python -m tests.smoke`를 실행해.

Windows의 `run.cmd`는 첫 실행 시 `.env`와 외부 토큰 설정이 없으면 서로 다른 임의 토큰 두 개를 생성해. Mac·Linux에서는 Compose를 실행하기 전에 `.env.example`을 `.env`로 복사하고 두 토큰을 각각 임의의 값으로 채워. 기존 `.env`가 있으면 두 토큰이 모두 들어 있는지 확인해.

### 무엇이 실제로 실행돼?

FastAPI가 작업 번호와 발행 대기 기록을 DB에 함께 저장해. 발행기가 Redis로 번호를 보내면 **별도 컨테이너의 Celery 워커**가 처리하고, 서버는 Agent의 답을 검사해 세션과 작업 결과를 함께 기록해. 앱은 작업 번호로 진행 상태를 조회해.

사진 파일은 서버와 워커만 접근하는 Docker 볼륨에 보관해. 메타데이터를 제거하고 축소한 JPEG를 저장하며, 작업 종료 뒤 정리 작업이 파일을 지워. 질문 대기 중인 사진은 답변 또는 세션 취소까지 유지해.

### PostgreSQL로 조리 기록을 옮겨 로컬에서 시험하기

기본값은 `RECORDS_BACKEND=sqlite`다. PostgreSQL 모드에서는 카탈로그와 같은 DB의 `oneshot.users.user_id`에 세션·작업·동의·추천(`records`), 게스트 토큰 해시(`guest_tokens`), 중복 요청 처리 결과(`receipts`), 발행 대기 작업(`outbox`)을 연결한다. 로그인은 별도 기능이다. 사진 파일은 기존 공유 경로를 사용하고 Redis는 작업을 전달한다.

1. 개발 PC의 별도 PostgreSQL DB와 Redis를 준비한다. `backend`에서 앱 의존성과 `migrations/requirements.txt`를 설치하고, 개발 토큰 두 개와 시험 DB 전용 `DATABASE_URL`(postgresql+psycopg 드라이버)을 프로세스 환경변수로 지정한다. `python -m alembic current`로 현재 버전을 확인한다. `0004_runtime_records`에는 `0003_recommendation_data`가 선행한다. 새 로컬 DB에서 `python -m alembic upgrade 0004_runtime_records`를 실행한다. 앱 시작 시 PostgreSQL 스키마를 생성하지 않는다.
2. 기존 데이터가 있다면 새 접수를 막고 대기·처리·입력 대기 작업과 발행 대기열을 비운다. API와 워커를 정지하고 SQLite 백업을 만든다. `python -m scripts.migrate_runtime_records ./snapshot.sqlite3`로 건수를 확인한다. 동일 명령 끝에 `--apply`를 붙이면 빈 대상에 한 번에 복사하고 전체 값을 대조한다. 같은 원본으로 재실행하면 검증만 한다. 대상에 다른 내용이 있으면 중단한다.
3. API와 워커 양쪽에 `RECORDS_BACKEND=postgresql`과 같은 `DATABASE_URL`, `CELERY_BROKER_URL`, `DATA_DIR`를 설정해 아래 프로세스 실행 명령으로 시작한다. 기본 Compose는 전환 변수를 전달하지 않는다. `/ready`, 이력, 재접속, 중복 제출과 다른 사용자의 접근 거절을 확인한다. PostgreSQL 장애 시 SQLite로 자동 전환하지 않는다.
4. 새 쓰기 전에는 두 프로세스를 멈추고 기존 SQLite 백업과 설정으로 복귀할 수 있다. 새 쓰기가 발생했다면 양쪽 쓰기를 멈춘 후 PostgreSQL 변경분을 보존하고 대조해야 한다. 이전 도구는 역방향 복사를 지원하지 않는다.

자동 테스트는 기본적으로 임시 SQLite를 쓴다. 로컬 관리자 DB(`127.0.0.1` 또는 `::1`의 `postgres`) 접속 URL을 `RECORDS_TEST_DATABASE_URL`로 지정한 뒤 `python -m pytest -q tests`를 실행하면 무작위 이름의 전용 DB를 생성해 마이그레이션과 동시 요청까지 시험하고 해당 DB만 정리한다. 이 계정에는 로컬 DB 생성 권한이 필요하다.

**AI 응답·레시피·가전은 개발용 샘플**이야. 실제 사진 판독, 영상 분석, 일정 계산과 가전 제어는 팀 통합 단계에서 연결해.

### 팀에 넘길 때

- 김아현은 실행 서버의 `/openapi.json` 또는 [생성한 계약 파일](openapi.json)로 필드와 응답을 확인해.
- 안지성은 워커가 호출하는 함수와 입출력 예시를 [연결 규약](backend-integration.md)에서 확인해.
- 첫 EC2 내부 연동 환경에서 `APP_ENV=dev`와 SSM의 `DEMO_TOKEN_01`, `DEMO_TOKEN_02`를 Compose 실행 환경에 주입해. [Compose](compose.yaml)는 그 값을 API와 워커에 함께 전달해. `APP_ENV`가 비어 있으면 `local`을 사용해.

### 로컬 조리 계획 미리보기

실제 Planning Agent 연동을 로컬에서 확인하려면 API와 워커 양쪽에
`DETAILED_PLANNING_ENABLED=1`을 설정하고 `requirements.txt`와
`requirements-agent.txt`를 설치한다. 실제 DB는 읽기 전용으로 사용한다.
OpenAI 호출을 시험할 때는 워커에 `OPENAI_API_KEY`와 `PLANNING_LLM_MODEL`을 넣는다.

기존 `POST /v1/sessions` 요청에 `guide_mode: "detailed"`를 보내면
상세 작업을 접수한다. `auto_generate: true`를 함께 보내면 Agent의 자동 정제 경로를 사용한다.
예시 요청은 `{"guide_mode":"detailed","auto_generate":true,"recipe_ids":["MF-8-v1"],"servings":2,"appliance_ids":[]}`이다.
`appliance_ids`는 요청 소유자에게 등록된 ID만 받는다.
`GET /v1/jobs/{job_id}`의 `result`와
`GET /v1/sessions/{session_id}`의 `planning_result`에서 같은 계획을 조회할 수 있다.
자동 정제 경로의 가전 안내는 공식 가이드가 제공되는 경우
`plan.recipe_analysis[].appliance_guidance`에 포함된다.
정제 여부는 `execution_trace`의 `generate_plan`과 `plan.cooking_tasks`에서 확인한다.
현재 상세 계획은 조회 전용이어서 `start_allowed: false`를 반환한다.
기존 상태 계약에서는 세션이 `plan_failed`이며, 상세 업무 결과는 `plan_status`로 확인한다.

Agent 소스가 있는 이 폴더에서 개발 환경에 `requirements.txt`와 `requirements-agent.txt`를 설치한다. Redis를 띄운 뒤 API와 워커에 같은 `DATA_DIR`, `CELERY_BROKER_URL`, 개발 토큰 두 개, `APP_ENV=local`, `PLANNING_FIXTURE=1`을 설정한다. API는 `python -m uvicorn app.api.main:app --host 0.0.0.0 --port 8080`, Linux 워커는 `python -m celery -A app.workers.broker:queue worker --concurrency=1`로 실행한다. 기본 Compose 이미지는 기존 시연용 고정 응답을 사용한다.

1. 동의한 테스트 사용자로 `POST /v1/sessions`에 `{"recipe_ids":["fixture-prep-a"],"servings":2,"appliance_ids":[]}`를 보낸다.
2. HTTP 202 응답의 `job_id`로 `GET /v1/jobs/{job_id}`를 조회한다. 완료되면 `result.contract_version`은 `planning-3.0`이고, `result.plan.validation_issues`에서 제한 사유를 읽을 수 있다.
3. `LIMITED` 또는 `BLOCKED`는 조회 가능한 결과다. 세션은 `plan_failed`로 기록되며 조리 시작은 HTTP 409를 반환한다.

샘플 데이터와 실제 Planning Graph로 연동을 시험한다. 외부 AI 키와 공용 DB 없이 실행할 수 있다. [Agent 상세 계약](../docs/contracts/planning-backend-integration.md)

### DB에 없는 메뉴: 웹 레시피로 조리 계획 (REVIEW-R03)

웹 레시피는 레시피 카탈로그(`oneshot.recipes`)에 넣지 않고, 요청한 사용자의 실행 기록(`records`, kind `external_recipe`)에 원본 그대로 저장한다.

1. `POST /v1/menu-plans`에 `{"menu":"치킨 가라아게","servings":2,"allow_external":true}`를 보낸다. `allow_external`은 사용자가 웹 검색에 동의했을 때만 `true`로 보낸다(기본 `false`, DB만 조회). 워커에 `AGENT_MENU_PLANNING=1`과 `TAVILY_API_KEY`가 필요하다.
2. 작업 결과가 `origin: "external"`이면 `result.external_recipe_id`(`ext-…`)가 함께 온다. 미리보기 자체의 `executable`은 항상 `false`이고, 이 id가 있으면 조리를 시작할 수 있다.
3. `POST /v1/sessions`에 `{"guide_mode":"detailed","auto_generate":true,"recipe_ids":["ext-…"],"servings":2,"appliance_ids":[]}`를 보낸다. 기준 인분이 원문에 없으면 `base_servings`로 사용자가 확인한 인분을 넣는다. DB 레시피 id와 함께 두 메뉴로 보낼 수도 있다.
4. 세션 조회 결과의 `external_sources`에 출처 URL·수집 시각·`human_reviewed: false`가 있다. 앱은 이 값을 출처로 표시한다.

저장한 웹 레시피는 사용자 계정에 남는다. `GET /v1/external-recipes`(최신순 목록), `GET /v1/external-recipes/{id}`(재료·순서), `DELETE /v1/external-recipes/{id}`(Idempotency-Key 필요)로 사용자가 직접 보고 지운다. 계획 중·조리 중인 세션이 쓰는 레시피는 409 `EXTERNAL_RECIPE_IN_USE`로 지우지 않는다. 지운 뒤에도 끝난 세션의 `external_sources`(출처 URL·제목·수집 시각)는 남는다.

다른 사용자의 `ext-` id는 404, 참고 안내(`guide_mode: "reference"`)나 기본 모드는 422다. 같은 id에 다른 내용이 저장되지 않고(409), 저장된 내용이 바뀌었으면 쓰지 않는다(409).

### EC2 연동 배포

Jenkins의 Compose 실행 환경에 `BACKEND_IMAGE`를 ECR 이미지의 전체 digest 참조로 설정해. 예시는 `<registry>/<repo>@sha256:<digest>`야. `DEMO_TOKEN_01`과 `DEMO_TOKEN_02`는 SSM SecureString에서 읽은 서로 다른 값으로 주입해. ECR 인증을 마친 뒤 저장소 루트에서 실행해.

```bash
docker compose -f backend/compose.yaml -f backend/compose.ec2.yaml up -d --no-build --wait
```

EC2의 Docker Compose에는 `!reset`과 `!override` 지원이 필요해. API와 워커는 같은 ECR 이미지를 사용하고 `APP_ENV=dev`로 실행돼. API 포트는 `0.0.0.0:8080`이야. Redis와 작업 데이터 볼륨은 기본 Compose 구성을 이어서 사용해.

- `GET /health`는 API 프로세스 생존 확인이야. Redis나 저장소 오류와 관계없이 API가 요청을 처리할 수 있으면 200을 반환해.
- `GET /ready`는 Redis 연결과 선택한 기록 저장소 읽기가 가능할 때 200을 반환해. Redis 오류는 `503 QUEUE_UNAVAILABLE`, 저장소 오류는 `503 STORAGE_UNAVAILABLE`야. Jenkins는 배포 후 이 경로로 판정해. 워커와 사진 처리까지는 통합 테스트에서 확인해.

### D4 로컬 PostgreSQL 마이그레이션

개발용 PostgreSQL에서 `migrations/requirements.txt`의 패키지를 설치하고, `DATABASE_URL`을 `postgresql+psycopg://...` 형식으로 설정한 뒤 이 폴더에서 `python -m alembic upgrade head`를 실행해. 현재 마이그레이션은 `oneshot` 스키마에 사용자, 가전 사양, 사용자 가전, 요청 키, 메뉴, 레시피 버전, 메뉴 입력 테이블을 만든다. FastAPI 런타임은 현재 SQLite를 사용하고, PostgreSQL 마이그레이션은 별도 명령으로 실행한다.

### 상태 확인과 종료

```powershell
docker compose -f compose.yaml ps
docker compose -f compose.yaml logs --tail 20 worker
docker compose -f compose.yaml down
```

종료 후에도 볼륨에 이력이 남아. 이전 테스트를 중단해서 진행 중인 세션이 있으면 `GET /v1/me`의 `active_session_id`로 세션을 조회해. 최신 `plan_version`과 `reason=user_stop`으로 취소하면 새 테스트를 시작할 수 있어.

### PostgreSQL 카탈로그 및 벡터 검색 시험

로컬 Compose의 API에만 `DATABASE_URL`과 `OPENAI_API_KEY`를 선택적으로 전달한다. 값은 Git에 넣지 않는다. D4 마이그레이션과 pgvector가 적용된 개발 DB에서 `migrations/catalog_embedding_pilot.sql`을 명시적으로 실행하면 시험용 벡터 테이블이 생성된다. FastAPI는 테이블 생성이나 일괄 임베딩을 자동으로 실행하지 않는다.

- 가전 모델명 조회는 `GET /v1/catalog/appliances/MW23FDI`를 사용한다.
- 레시피 이름 조회는 `GET /v1/catalog/recipes?q=카레감자전`을 사용한다.
- 문장 검색은 `GET /v1/catalog/vector-search?kind=dish&q=감자랑 카레가루로 만드는 부침 요리`를 사용한다. 가전은 `kind=appliance`를 사용한다.
- 벡터 적재와 검색어 변환은 `text-embedding-3-large`의 1,536차원 설정을 공유한다. 검색 요청마다 OpenAI를 호출하며, 임계값을 통과하는 후보가 없으면 빈 목록을 반환한다. 팀 개발 DB의 데이터는 이미 적재되어 있다. 새 DB에서 빈 테이블을 만들면 벡터를 채우기 전까지 결과가 비어 있다.
- 벡터 테이블과 유사도 기준은 시험용이다. D4의 최종 벡터 저장 위치와 EC2 환경 연결은 후속 범위다.

새 개발 DB에 카탈로그 데이터와 시험용 테이블을 준비한 뒤, Python 환경에 `migrations/requirements.txt`를 설치한다. 현재 셸의 환경변수로 `DATABASE_URL`, `OPENAI_API_KEY`, `CATALOG_TARGET_DB`(대상 DB 이름)를 설정하고 `python scripts/backfill_catalog_embeddings.py`를 실행한다. 완료한 대상은 검색용 문장이 바뀐 경우에만 다시 변환한다. 신규 변환에는 API 사용료가 발생한다.

## 공개 시연용 체험 토큰

API 컨테이너의 `GUEST_DAILY_LIMIT`는 최근 24시간 전체 발급 상한이며 기본값 0이면 발급이 닫힌다. `GUEST_TTL_SECONDS`는 토큰 수명(기본 3600초, 최대 86400초)이다. 웹은 첫 접속 때 `POST /v1/guest-tokens`를 본문 없이 호출하고, 응답의 `access_token`을 해당 브라우저에서 재사용한다. 이후 요청에는 `Authorization: Bearer <access_token>`을 보낸다. 발급 상한에 도달하면 429, 만료된 토큰으로 조회하면 401이다. 새 토큰은 새 사용자로 시작한다.

dev에서는 `compose.ec2.yaml`의 `x-ec2-runtime.environment`에서 두 값을 설정한다. `GUEST_DAILY_LIMIT=0`이면 발급 API는 403을 반환한다.
