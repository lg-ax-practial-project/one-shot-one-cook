# 원샷원쿡 Planning Graph 1차 개발 결과

작성일: 2026-12-04 (Asia/Seoul). 브랜치: `feat/agent-planning-1`. 구현과 로컬 테스트를 완료했으며 commit/push는 수행하지 않았다. 실제 운영 조리가 가능한 검수 레시피와 Backend 확장 계약은 아직 확보되지 않았다.

## 1. 시작 상태 및 보존 범위

- 시작 브랜치는 `main`, 로컬 `main...origin/main` 차이는 `0 / 0`이었다. 원격 fetch는 수행하지 않았으므로 로컬 원격 추적 참조 기준이다.
- Cooking 작업 브랜치와 `backend/agent/` 구현은 없었다. `agent.entrypoints`와 Cooking/Planning 검수 JSON도 없었다. 기존 동작은 `app.services.fixture_agent`였다.
- `docs/planning-db-analysis.md`와 `docs/agent/` 문서가 미추적 상태로 존재했다. 해당 파일을 수정하거나 삭제하지 않았다.
- 기존 공통 Backend 스키마, Cooking/Vision 규칙, Docker/Compose, CI/CD, `.env`, 운영 DB는 변경하지 않았다. `.env`는 DB 확인 전후 SHA-256 비교가 일치했다. 환경변수 값이나 키는 출력하지 않았다.

## 2. 생성한 파일

| 경로 | 내용 |
| --- | --- |
| `backend/agent/__init__.py`, `entrypoints.py` | Agent 패키지, C0 입력 및 실행 차단 Adapter, 기존 Fixture 진입점 유지 |
| `backend/agent/planning/{__init__,graph,state,schemas,nodes}.py` | LangGraph, State, Pydantic 입력·출력, 명시적 업무 노드 |
| `backend/agent/planning/repository.py` | DB 상세 조회, 검수 파일 조회, 명시적 Fixture 저장소 |
| `backend/agent/planning/quantity.py` | Decimal 파싱·변환·분량 계산·템플릿 렌더링 |
| `backend/agent/planning/utensils.py` | 준비 도구, 단계 참조, 세척 및 안전 선행 관계 |
| `backend/agent/planning/scheduler.py` | DAG 병합, 위상 정렬, 자원 슬롯, Stage |
| `backend/agent/planning/appliances.py` | 요구/결과 모델 사용, 사용자 사양 조회 Protocol, 미구현 반환 |
| `backend/agent/planning/validator.py` | 수량 재계산, DAG·Stage·자원 배정 검증, 상태 분류 |
| `backend/agent/recipes/README.md` | 실제 검수 레시피 저장 위치와 Cooking 필드 보존 규칙 |
| `backend/agent/tests/conftest.py`, `test_{quantity,scheduler,graph,repository_contract,playground}.py` | 외부 API·DB 없이 실행하는 테스트 |
| `backend/agent/tests/fixtures/recipes/*.json` | `fixture-prep-a`, `fixture-prep-b`, `fixture-appliance` 합성 데이터 |
| `backend/playground/{__init__,app,trace}.py` | Streamlit 입력, 결과, DAG 및 실행 추적 |
| `backend/requirements-agent.txt`, `requirements-dev.txt` | Agent 및 개발 UI 의존성 별도 관리 |
| `backend/scripts/check_planning_catalog.py` | 민감 값 없이 실행하는 실제 DB 읽기 전용 확인 |
| `docs/planning-backend-contract-proposal.md` | 미합의 계약 확장 및 운영 연결 선행 조건 |
| `docs/planning-phase1-report.md` | 이 보고서 |

## 3. 실제 Graph 동작

정상 경로는 `load_context → resolve_recipes → customize_recipes → prepare_tools → adapt_appliances → build_cooking_plan → validate_plan`이다. 입력 오류는 `blocked → validate_plan`, 전체 검수 데이터 미확보는 `limited → validate_plan`으로 조건부 분기한다. 메뉴 이름으로 분기하지 않는다. 두 레시피 중 하나라도 검수 데이터를 확보하지 못하면 전체를 참고 결과로 제한한다.

State에서 원본, 정규화/계산 레시피, 도구, 사양, 설정, 작업, Stage, 검증 이슈, 최종 결과를 분리했다. Graph를 `stream_mode="updates"`로 한 번 실행하여 결과와 추적을 함께 확보한다. 각 노드의 실제 함수 실행 시간, 변경 필드명/배열 건수, 분기를 기록한다. 원본 요청의 Job/Session ID, 접속 정보, 환경변수, 예외 원문은 추적에 포함하지 않는다.

수량은 정수·소수·분수, 정성/미확인/`각` 표현을 구분한다. 명시적 scale 규칙만 계산하고 g↔kg, mL↔L만 단위 변환한다. 온도와 시간은 인분 배율로 변경하지 않는다. 템플릿은 재료 키로 렌더링한다. `quantity_template_complete=true`는 변경 대상 수량의 템플릿 적용 범위를 검수했음을, `quantity_safe_without_templates=true`는 수량 변경과 무관한 원문임을 나타낸다. 이 근거가 없으면 실행을 제한한다. 자유 문장 숫자를 추정해서 바꾸지 않는다.

도구에는 전역 ID, 공통 `resource_id`, 수량, 사용/세척 단계와 용기 조건이 있다. 작업의 도구 참조도 레시피 ID로 namespace 처리한다. 같은 도구명에 다른 자원 ID를 지정한 경우 동일 자원으로 보수적으로 합치고 제한 사유를 반환한다. 필수 세척 참조와 `required_safety_tasks`의 선행 관계를 검사한다.

스케줄러는 `(요청 내 레시피 순서, seq, task_id)`로 결정적 위상 정렬을 수행한다. ACTIVE/MONITORED/CHECK 및 병행 안전 근거 없는 PASSIVE는 사용자 자원을 1개 점유한다. PASSIVE는 `parallel_safe=true`가 있어야 병행 후보가 되며 MONITORED와 병행하려면 `allow_with_monitored=true`도 필요하다. `allow_parallel_active` 하나만으로 감독 자원을 분할하지 않는다. 각 물리 자원의 슬롯을 배정하고 앞선 점유 작업과 DAG 의존성을 만든다. 자원 수량이 2개 이상일 때도 Stage에만 의존하지 않고 DAG 자체로 초과 동시 사용을 차단한다. 무관한 Stage 전체 대기 의존성은 추가하지 않는다. 시간 미확인은 `null`이다.

가전 요구가 없으면 미구현 오류를 만들지 않는다. 요구가 있으면 `NOT_IMPLEMENTED`, `unsupported`, 최종 설정 `null`, 승인 필요 상태와 2차 개발 제한을 반환한다. 실제/Mock 전송과 원격 작동은 없다.

## 4. 실제 PostgreSQL 검증

**읽기 전용 조회 성공.** `DATABASE_URL`이 비어 있는 환경에서 기존 `.env`의 개별 DB 환경변수로 접속했다. 연결은 `default_transaction_read_only=on`, statement timeout 3초를 사용하며 `SHOW transaction_read_only` 결과는 `on`이었다. URL 설정 시 기존 `app.repositories.catalog.read_catalog()`를 재사용하고, ID 상세 조회는 파라미터 바인딩 SELECT로 수행한다.

카레/가라아게/카라아게 제목 검색으로 **25건**을 확인했고 각각 상세 조회와 Graph를 실행했다. 25건 모두 `LIMITED`, `execution_ready=false`, `CURATED_MISSING/REFERENCE_ONLY`였으며 경로는 `load_context → resolve_recipes → limited → validate_plan`이었다. 실패를 Fixture로 바꿔 실행하지 않는다. 네트워크 제한 안에서의 첫 조회 실패 후 허용된 실행 환경에서 실제 조회에 성공했다.

## 5. 시연 레시피 확보 상태

| 후보 | 실제 recipe ID | 버전 | 기준 인분 | 출처 | 상태 |
| --- | --- | ---: | --- | --- | --- |
| 카레라이스 | `MF-8-v1` | 1 | NULL | 농정원 레시피 API, source_recipe_id=8 | imported |
| 버터치킨카레 | `FS-3270-v1` | 1 | NULL | 식품안전나라 COOKRCP01, source_recipe_id=3270 | imported |
| 소고기 가라아게, 칠리소스 | `FS-2959-v1` | 1 | NULL | 식품안전나라 COOKRCP01, source_recipe_id=2959 | imported |
| 오징어 가라아게&칠리소스 | `FS-3367-v1` | 1 | NULL | 식품안전나라 COOKRCP01, source_recipe_id=3367 | imported |

카레 관련 23건과 가라아게 관련 2건이다. **치킨 가라아게 제목에 해당하는 레시피는 이번 검색에서 확인되지 않았다.** 닭고기카레튀김(`MF-233-v1`)도 있으나 치킨 가라아게로 동일시하지 않았다. 기존 Backend의 `rcp_curry_v1`, `rcp_karaage_v1`는 실제 DB에 없다.

실제 검수 레시피는 0건이다. `verified` 데이터를 임의 생성하지 않았다. 테스트 폴더의 3개 JSON은 조리법이 아닌 합성 알고리즘 데이터이며 운영 검수 폴더에서 로딩하지 않는다. 독립 팀/제조사 레시피 로딩, DB 기반 ID·버전 검증, READY 판정은 메모리 저장소로만 검증했다.

## 6. Fixture 실행 예시

두 준비 Fixture를 목표 4인분으로 실행한 실제 결과:

| 항목 | 계산 |
| --- | --- |
| A 비례 재료 | 2인분 100g → 4인분 200g |
| A 고정 물 | 200mL 유지 |
| A 정성 재료 | 적당량 유지 |
| B 분수 재료 | 1인분 1/2큰술 → 4인분 2큰술 |

Stage 1은 `fixture-prep-a:prep`, Stage 2는 `fixture-prep-a:wait`와 `fixture-prep-b:prep`, Stage 3은 `fixture-prep-b:check`다. 단계 안내에 변경된 수량이 반영된다. 결과는 항상 `LIMITED`, `FIXTURE_ONLY`이며 운영 실행 가능성을 의미하지 않는다.

## 7. Backend 계약 상태

기존 `PlanOutput`과 `Draft`를 변경하지 않았다. C0는 제한 상태와 DAG를 보존할 수 없으므로 Adapter는 `PlanningContractNotSupported`로 실행 전환을 차단한다. 내부 READY도 기존 label-only 초안으로 변환하지 않는다. 현재 운영 Agent 모듈과 Docker 설정은 그대로다. 내부 Graph 성공과 Backend 운영 통합 성공을 구분한다.

독립 레시피 로딩 성공은 Backend 세션 실행 성공이 아니다. 현재 Backend는 시연용 두 ID만 허용하며, 다른 ID 허용 정책과 계획/작업/의존성의 저장 계약이 필요하다. 자세한 제안은 [계약 확장 문서](planning-backend-contract-proposal.md)에 있다.

## 8. 설치 및 실행

이번 검증에는 기존 `C:\Users\AnJiseong\anaconda3\python.exe` (Python 3.13.9)를 사용했다. 기존 프로젝트 전용 가상환경은 확인되지 않았다. 주요 설치 버전은 LangGraph 1.2.11, Pydantic 2.12.4, Streamlit 1.51.0, pytest 8.4.2, psycopg 3.3.9, python-dotenv 1.1.0이다. 프로젝트 기존 `requirements.txt`의 모든 고정 버전을 새로 설치해서 검증한 것은 아니다.

기존 Python 환경에서 표준 실행:

```powershell
cd 'C:\Users\AnJiseong\Documents\AJS\Project\LGAX5팀_실전프젝\one-shot-one-cook\backend'
python -m pip install -r requirements-dev.txt
python -m pytest -q agent/tests
python -m streamlit run playground/app.py --server.address 127.0.0.1
```

실제 검증 시 누락된 psycopg/graphviz만 Git에서 무시되는 `backend/.local/planning-deps`에 별도로 설치했다. 설치된 로컬 보조 의존성을 그대로 사용하는 명령:

```powershell
$env:PYTHONPATH = (Resolve-Path '.local/planning-deps').Path
python -m pytest -q agent/tests
python -m streamlit run playground/app.py --server.address 127.0.0.1
python scripts/check_planning_catalog.py
```

Playground는 내부 계약 테스트임을 표시하고 Fixture/live, 복수 레시피, 인분, 취향 JSON, 가전, 도구 수량과 운영 `AgentPlanInput` JSON 입력을 받는다. 원본/계량/계산/도구/가전/작업/DAG/Stage/오류/최종 JSON과 1회 실행 추적을 출력한다. Menu Recognition과 Cooking은 미연결 안내만 제공한다.

기존 Dockerfile은 `app`, `tests`만 COPY하므로 Playground와 새 개발 의존성은 운영 이미지에 들어가지 않는다. 운영 요구사항 파일을 변경하지 않고 `requirements-agent.txt`를 별도로 둔 이유다.

## 9. 테스트 결과

최종 실행 기준:

| 검증 | 성공 | 실패 | skip/미실행 | 근거 |
| --- | ---: | ---: | ---: | --- |
| 계량·인분 | 27 | 0 | 0 | `agent/tests/test_quantity.py` |
| DAG·병행·자원 | 20 | 0 | 0 | `agent/tests/test_scheduler.py` |
| Graph·검증·출력 | 44 | 0 | 0 | `agent/tests/test_graph.py` |
| 저장소·C0 계약 | 9 | 0 | 0 | `agent/tests/test_repository_contract.py` |
| Streamlit AppTest | 4 | 0 | 0 | `agent/tests/test_playground.py` |
| 신규 테스트 합계 | **104** | **0** | **0** | `.local/planning-agent-tests.xml` |
| 기존 Backend 계약 회귀 | **19** | **0** | **0** | `tests/test_contract.py`, 3.05초 |
| 실제 DB 상세 조회 및 참고 Graph | 25 | 0 | 0 | 읽기 전용 실측, 자동 단위 테스트와 별도 |
| 실제 Streamlit 기동/HTTP | 2 | 0 | 0 | localhost `/_stcore/health=ok`, `/=200` |

신규 테스트는 외부 API/운영 DB 없이 실행한다. AppTest로 결과 표시, DAG, 실제/Fixture 라벨, 입력 오류, 추적, UI 재렌더링 시 Graph 중복 실행 방지를 확인했다. 별도로 Streamlit을 `127.0.0.1:18501`에 기동해 HTTP 확인 후 종료했다. 브라우저를 통한 육안 UI 검사는 수행하지 않았다.

Backend 회귀는 실제 기존 테스트 파일을 수정하지 않고 실행했다. 테스트 전용 프로세스에 비실제 로컬 토큰 2개와 `APP_ENV=test`를 주입했다. 초기 실행은 Windows 샌드박스의 로컬 socketpair 초기화에서 정지하여 중단했고, 제한 밖에서 재실행해 19건 통과했다. 메모리 브로커 우회 시도도 같은 socketpair 단계에서 중단했으며 최종 통과 실행에는 적용하지 않았다. Docker 엔진은 중지 상태여서 Docker 회귀/별도 Redis·Celery E2E smoke는 실행하지 않았다.

회귀 재현 명령(이미 Backend 의존성이 설치된 환경):

```powershell
python -c "import os,sys,pytest; sys.path.insert(0,'.local/planning-deps'); os.environ.update(APP_ENV='test', DEMO_TOKEN_01='planning-local-test-one', DEMO_TOKEN_02='planning-local-test-two'); raise SystemExit(pytest.main(['-q','tests/test_contract.py']))"
```

테스트 작성 중 수집 오류와 3개 실패를 발견해 수정했으며, 위 표는 수정 후 실제 통과한 최종 실행 결과다. 실제 API 키는 사용하지 않았다.

## 10. 검증 범위와 남은 작업

실제 데이터로 검증한 것은 카탈로그 연결·제목 검색·ID 상세 조회·원본 참고 결과·LIMITED 제한이다. **인분 조정, 도구/안전 참조, 복수 DAG·Stage, 가전 확장 인터페이스, READY 조건은 합성 Fixture/메모리 저장소로만 검증했다.** 실제 조리 실행, 사용자 가전 사양 조회, 설정 변환, Cooking 연계는 검증하지 않았다.

설계 대비 보수적으로 제한한 사항은 다음과 같다.

- `allow_parallel_active=true`만으로 ACTIVE/MONITORED 병행을 허용하지 않는다. 검증된 감독량 모델이 없으므로 인간 자원 1개를 점유한다.
- 수량 템플릿 존재만으로 모든 원문 수량의 정합성을 확정하지 않는다. 적용 범위 검수 플래그가 필요하다.
- 데이터 미확보와 입력 부족은 구조화된 정상 결과지만, 현 C0로 반환할 수 없는 경우 운영 Adapter는 실패로 막는다. Backend가 업무 결과 상태를 표현할 때까지 남는 제약이다.
- 필수 세척은 해당 도구의 선언된 사용 단계보다 선행해야 한다. 복잡한 조리도구 오염 상태 추적은 하지 않는다. 사용 전/후 또는 교체 도구가 다르면 검수 데이터에서 참조를 분리해야 한다.

Backend 담당자에게 요청할 사항: 계획 상태/버전 계약 합의, READY 적용 조건, DAG 보존·ID 재매핑, 실제 DB/독립 레시피 허용 정책, 검증된 사용자 환경 전달, 카탈로그 상세 조회의 소유권 정리다. 팀에는 시연 레시피의 기준 인분·scale 규칙·템플릿 범위·도구/세척/안전 단계·출처/검수 근거 확보를 요청해야 한다.

2차 개발에는 가전 모델별 검증된 사양과 cooking mode, 단위·범위·용량, 원본 설정, 변환 규칙 ID·버전·출처, 최종 설정 검증 기준 및 승인/전송 분리가 필요하다. 1차에는 관련 Protocol과 결과 필드만 준비했으며 매핑·수치 변환·ThinQ 조회·Mock/실제 설정 전송은 구현하지 않았다. 3차 LLM 구조화/Tavily 검색도 수행하지 않았다.

## 11. 구현 참고 자료

[LangGraph 공식 Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)의 StateGraph, compile, 명시적 노드/조건부 Edge 방식과 설치된 LangGraph 1.2.11에서의 실제 실행을 기준으로 구현했다. 라이브러리 문서 확인 이외에 외부 조리법이나 제조사 검증 자료는 조회하지 않았다.

## 12. PR 제출 전 재검증 (2026-12-04)

최신 `origin/main`의 `4b731df`를 fast-forward로 반영했다. 체험자 토큰 PR #27 및 후속 PR #28/#29를 보존했다. Docker와 같은 Python 3.12.13으로 `backend/.venv`를 새로 만들고 운영·Agent·개발 requirements를 함께 설치했다. 기존 Anaconda 환경은 수정하지 않았다.

기존 Streamlit 1.51.0은 운영 `pillow==13.0.0`과 충돌하여 개발용 Streamlit만 1.68.0으로 변경했다. 운영 requirements는 변경하지 않았고, `uv pip check`에서 87개 패키지의 호환성을 확인했다. 재현 명령은 `uv venv .venv --python 3.12`, `uv pip install --python .venv/Scripts/python.exe -r requirements.txt -r requirements-dev.txt`이다.

새 가상환경에서 Agent 104건(AppTest 4건 포함), Backend 계약 19건, 체험자 토큰 1건을 재실행하여 **총 124건 통과, 실패/skip 0건**을 확인했다. 실행 결과는 `.local/planning-phase1-recheck.xml`에 남겼다. PR에는 이번 구현 경로만 추가하며 기존 미추적 `docs/agent/` 및 `docs/planning-db-analysis.md`는 제외했다.
