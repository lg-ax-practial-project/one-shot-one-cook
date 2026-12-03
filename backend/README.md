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

사진 파일은 서버와 워커만 접근하는 Docker 볼륨에 보관해. 메타데이터를 제거하고 축소한 JPEG를 저장하며, 작업 종료 뒤 정리 작업이 파일을 지워. 질문 대기 중인 사진은 답변 또는 세션 취소까지 유지해. SQLite는 단일 호스트 로컬 통합용이야. 팀 운영 DB 및 객체 저장소는 한부용과 연결할 부분이야.

**AI 응답·레시피·가전은 개발용 샘플**이야. 실제 사진 판독, 영상 분석, 일정 계산과 가전 제어는 팀 통합 단계에서 연결해.

### 팀에 넘길 때

- 김아현은 실행 서버의 `/openapi.json` 또는 [생성한 계약 파일](openapi.json)로 필드와 응답을 확인해.
- 안지성은 워커가 호출하는 함수와 입출력 예시를 [연결 규약](backend-integration.md)에서 확인해.
- 첫 EC2 내부 연동 환경에서 `APP_ENV=dev`와 SSM의 `DEMO_TOKEN_01`, `DEMO_TOKEN_02`를 Compose 실행 환경에 주입해. [Compose](compose.yaml)는 그 값을 API와 워커에 함께 전달해. `APP_ENV`가 비어 있으면 `local`을 사용해.

### EC2 연동 배포

Jenkins의 Compose 실행 환경에 `BACKEND_IMAGE`를 ECR 이미지의 전체 digest 참조로 설정해. 예시는 `<registry>/<repo>@sha256:<digest>`야. `DEMO_TOKEN_01`과 `DEMO_TOKEN_02`는 SSM SecureString에서 읽은 서로 다른 값으로 주입해. ECR 인증을 마친 뒤 저장소 루트에서 실행해.

```bash
docker compose -f backend/compose.yaml -f backend/compose.ec2.yaml up -d --no-build --wait
```

EC2의 Docker Compose에는 `!reset`과 `!override` 지원이 필요해. API와 워커는 같은 ECR 이미지를 사용하고 `APP_ENV=dev`로 실행돼. API 포트는 `0.0.0.0:8080`이야. Redis와 작업 데이터 볼륨은 기본 Compose 구성을 이어서 사용해.

- `GET /health`는 API 프로세스 생존 확인이야. Redis나 저장소 오류와 관계없이 API가 요청을 처리할 수 있으면 200을 반환해.
- `GET /ready`는 Redis 연결과 SQLite 읽기가 가능할 때 200을 반환해. Redis 오류는 `503 QUEUE_UNAVAILABLE`, 저장소 오류는 `503 STORAGE_UNAVAILABLE`야. Jenkins는 배포 후 이 경로로 판정해. 워커와 사진 처리까지는 통합 테스트에서 확인해.

### D4 로컬 PostgreSQL 마이그레이션

개발용 PostgreSQL에서 `migrations/requirements.txt`의 패키지를 설치하고, `DATABASE_URL`을 `postgresql+psycopg://...` 형식으로 설정한 뒤 이 폴더에서 `python -m alembic upgrade head`를 실행해. 현재 마이그레이션은 `oneshot` 스키마에 사용자, 가전 사양, 사용자 가전, 요청 키, 메뉴, 레시피 버전, 메뉴 입력 테이블을 만든다. FastAPI 런타임은 현재 SQLite를 사용하고, PostgreSQL 마이그레이션은 별도 명령으로 실행한다.

### 상태 확인과 종료

```powershell
docker compose -f compose.yaml ps
docker compose -f compose.yaml logs --tail 20 worker
docker compose -f compose.yaml down
```

종료 후에도 볼륨에 이력이 남아. 이전 테스트를 중단해서 진행 중인 세션이 있으면 `GET /v1/me`의 `active_session_id`로 세션을 조회해. 최신 `plan_version`과 `reason=user_stop`으로 취소하면 새 테스트를 시작할 수 있어.
