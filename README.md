# One Shot One Cook | 원샷원쿡

Vision AI · LangGraph 기반 맞춤형 조리 에이전트

LG AX School 실전 프로젝트 개발 저장소입니다.

## 1. 프로젝트 소개

사용자의 조리 환경과 상황을 파악하고, 레시피 분석부터 조리 계획 수립, 가전 설정, 조리 중 상태 확인 및 다음 행동 안내까지 지원하는 AI Agent 서비스입니다.

## 2. 기술 구성

| 구분 | 기술 |
|---|---|
| Frontend | Flutter |
| Backend | FastAPI |
| AI Agent | LangGraph |
| Task Queue | Celery |
| Message Broker | Redis |
| Vision AI | Vision LLM |
| Appliance | LG ThinQ API / Mock |
| Database | 추후 확정 |
| CI/CD | GitHub Actions 및 배포 환경 |

## 3. 프로젝트 구조

| 경로 | 역할 |
|---|---|
| backend/ | FastAPI, LangGraph, Celery |
| frontend/ | Flutter 애플리케이션 |
| recipes/ | 검증된 레시피 명세 |
| scripts/ | 데이터 검증 및 DB 적재 |
| eval/ | AI 성능 평가 및 개선 결과 |
| docs/ | API·이벤트 및 개발 규약 |
| infra/ | 인프라 및 배포 설정 |
| .github/ | 협업 규칙 및 자동화 |

### Backend 세부 구조

- api: API 엔드포인트
- schemas: 요청·응답 데이터 형식
- models: DB ORM 모델
- repositories: DB 접근
- services: 서비스 로직
- agents: LangGraph 실행 흐름
- domain: 조리 판단 및 계산
- integrations: 외부 API 연동
- workers: Celery 작업
- core: 공통 설정

## 4. 아키텍처 원칙

- LangGraph는 Planning과 Cooking 서브그래프로 구성한다.
- Vision AI는 관찰 정보를 추출하고 판단 및 계산은 코드에서 수행한다.
- agents의 노드와 Tool은 domain, integrations, repositories의 기능을 호출한다.
- FastAPI에서 세션 단위로 이벤트를 직렬화하고 LangGraph를 재개한다.
- Celery는 이미지 품질 확인 및 관찰 구조화 등 Vision 분석 작업을 담당한다.
- 실제 ThinQ 연동과 Mock 연동을 명확히 구분한다.
- 레시피의 원본은 recipes/에서 관리하며 검증 후 DB에 적재한다.

## 5. 개발 및 협업 규칙

### 브랜치

- main: 통합 및 보호 브랜치
- feat/*: 기능 개발
- fix/*: 오류 수정
- docs/*: 문서 작성 및 수정
- refactor/*: 코드 개선
- chore/*: 환경 설정 및 유지보수
- test/*: 테스트 작성

### 작업 흐름

main 최신화 → 작업 브랜치 생성 → 개발 및 테스트 → Commit → Push → PR 생성 → CI 검사 및 리뷰 → Squash Merge → 브랜치 자동 삭제

- main에 직접 Push하지 않는다.
- 작업 하나는 브랜치 하나, PR 하나를 원칙으로 한다.
- PR 병합에는 CI 통과(`ci-pass`)가 필요하다. 승인은 필수가 아니며, `.github/`·compose·Dockerfile 변경은 CODEOWNERS 지정자의 승인이 필요하다.
- API 및 State 변경 시 관련 명세와 테스트를 같은 PR에 포함한다.
- 병합된 작업 브랜치는 재사용하지 않는다.

### Commit Convention

| Prefix | 설명 |
|---|---|
| feat | 기능 추가 |
| fix | 버그 수정 |
| docs | 문서 변경 |
| refactor | 코드 리팩토링 |
| test | 테스트 추가 및 수정 |
| chore | 설정 및 유지보수 |
| ci | CI/CD 변경 |

## 6. 문서 및 데이터 관리

- 기획, 화면 설계, 회의록: Notion 및 Figma
- 개발 문서·Planning 연동 명세: [docs/README.md](docs/README.md)
- API·이벤트 계약: docs/api/
- 레시피 원본: recipes/
- DB 구조 변경 이력: backend/alembic/
- 기능 테스트: backend/tests/, frontend/test/
- AI 평가: eval/

동일한 정보를 여러 위치에서 독립적으로 관리하지 않는다.

## 7. 보안 원칙

- API Key, ThinQ Token, DB 접속 정보는 Git에 올리지 않는다.
- 환경변수는 .env로 관리하고 .env.example만 공유한다.
- 개인정보 및 실제 평가 이미지 원본은 외부 비공개 저장소에서 관리한다.
- 실제 가전 연동과 Mock 결과를 구분한다.

## 8. 개발 환경

세부 실행 및 설치 방법은 초기 개발 환경 확정 이후 추가한다.
<!-- merge queue test B -->
