<div align="center">

# One Shot One Cook | 원샷원쿡

**Vision AI · LangGraph 기반 맞춤형 조리 에이전트**

사진 한 장이나 영상 링크 하나로 메뉴를 고르고, 내 주방 가전에 맞춘 조리 계획을 세우고,
조리하는 동안 사진·음성으로 다음 행동을 안내합니다.

[![Flutter](https://img.shields.io/badge/Flutter-3.47.9-02569B?logo=flutter&logoColor=white)](.github/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](backend/Dockerfile)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?logo=fastapi&logoColor=white)](backend/requirements.txt)
[![LangGraph](https://img.shields.io/badge/LangGraph-1.2-1C3C3C?logo=langchain&logoColor=white)](backend/requirements-agent.txt)
[![Celery](https://img.shields.io/badge/Celery-5.7-37814A?logo=celery&logoColor=white)](backend/requirements.txt)
[![CI](https://github.com/lg-ax-practial-project/one-shot-one-cook/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/lg-ax-practial-project/one-shot-one-cook/actions/workflows/ci.yml)
[![Web Deploy](https://github.com/lg-ax-practial-project/one-shot-one-cook/actions/workflows/web-deploy.yml/badge.svg?branch=main)](https://github.com/lg-ax-practial-project/one-shot-one-cook/actions/workflows/web-deploy.yml)
[![Security](https://img.shields.io/badge/security-ruff_%C2%B7_pip--audit_%C2%B7_ECR_scan-2E7D32?logo=githubactions&logoColor=white)](.github/workflows/ci.yml)

LG AX School 실전 프로젝트 · 팀 오맡기세(5MAKASE) 개발 저장소

</div>

---

## 목차

1. [프로젝트 소개](#1-프로젝트-소개)
2. [기술 구성](#2-기술-구성)
3. [시스템 아키텍처](#3-시스템-아키텍처)
4. [프로젝트 구조](#4-프로젝트-구조)
5. [아키텍처 원칙](#5-아키텍처-원칙)
6. [API 개요](#6-api-개요)
7. [CI/CD와 배포](#7-cicd와-배포)
8. [개발 및 협업 규칙](#8-개발-및-협업-규칙)
9. [문서 및 데이터 관리](#9-문서-및-데이터-관리)
10. [보안 원칙](#10-보안-원칙)
11. [개발 환경](#11-개발-환경)

## 1. 프로젝트 소개

사용자의 조리 환경과 상황을 파악하고, 레시피 분석부터 조리 계획 수립, 가전 설정, 조리 중 상태 확인 및 다음 행동 안내까지 지원하는 AI Agent 서비스입니다.

| 단계 | 사용자가 하는 일 | 서비스가 하는 일 |
| --- | --- | --- |
| **메뉴 찾기** | 재료 사진·완성 음식 사진을 찍거나, 유튜브 링크를 공유하거나, 메뉴 이름을 검색 | 재료·음식 인식, 레시피 후보 추천, 문장 기반 벡터 검색 |
| **계획 세우기** | 메뉴·인분·보유 가전 선택 | 작업 순서·병렬 조리·가전 설정을 계산하고 공식 매뉴얼 근거를 붙임 (Planning Graph) |
| **조리하기** | 단계 진행, 사진 촬영, 음성·손동작으로 조작, 질문 | 진행 상태를 관리하고, 사진으로 단계를 확인하고, 재촬영·다음 행동을 안내 (Cooking Graph) |
| **참고 영상** | 메뉴별 참고 영상 보기 | YouTube 검색 결과 제공, 영상 구간 분석은 Agent 모듈로 개발 중 |

### 현재 연동 상태 (dev 서버 기준)

API·워커가 호출하는 Agent는 `AGENT_MODULE` 환경 변수로 정하며, 기본값은 연결 확인용 고정 응답(`app.services.fixture_agent`)입니다. 아래처럼 기능마다 연결 상태가 다릅니다.

| 기능 | 상태 | 근거 |
| --- | --- | --- |
| 재료·완성 음식 사진 인식 | **실제 연결** (OpenAI `gpt-6.1-terra`) | `RECOGNITION_VISION_PROVIDER` 설정 시 사용 ([`compose.ec2.yaml`](backend/compose.ec2.yaml)) |
| 기준 레시피 계획·조리 중 사진 확인 | **실제 연결** (DB 레시피 + OpenAI) | `guide_mode=reference` 경로 ([`jobs.py`](backend/app/workers/jobs.py)) |
| 메뉴 검색·벡터 검색 | **실제 연결** (PostgreSQL + pgvector) | [`catalog.py`](backend/app/repositories/catalog.py) |
| 참고 영상 | **실제 연결** (YouTube 검색, 제목·URL 최대 3개) | [`reference_video.py`](backend/app/services/reference_video.py) |
| 조리 음성(TTS) | **실제 연결** (Gemini) | [`cooking_speech.py`](backend/app/services/cooking_speech.py) |
| 조리 중 질문 | 규칙(키워드) 기반 응답 | [`sessions.py`](backend/app/services/sessions.py) |
| 공유 링크 분석, 일반 계획·사진 확인 | 고정 응답 (`fixture_agent`) | `AGENT_MODULE` 기본값 |
| Planning·Cooking LangGraph, 영상 구간 분석 | `backend/agent/`에 구현, Playground·테스트로 검증, 운영 연결은 통합 진행 중 | [`agent/entrypoints.py`](backend/agent/entrypoints.py), [docs/README.md](docs/README.md) |
| LG ThinQ | Mock | 실제 가전 연동과 Mock을 구분 |

## 2. 기술 구성

| 구분 | 기술 |
|---|---|
| Frontend | Flutter 3.47.9 (Android APK, Web PWA) |
| Backend | FastAPI, Python 3.12 |
| AI Agent | LangGraph (Planning · Cooking · Recognition 그래프) |
| Task Queue | Celery |
| Message Broker | Redis |
| Vision AI | Vision LLM (dev 서버: OpenAI `gpt-6.1-terra`) |
| LLM · 검색 | OpenAI (사진 판정, Planning Agent, 임베딩 `text-embedding-3-large`), Tavily (Planning 공식 근거 검색) |
| 음성 · 영상 | Gemini (TTS, 영상 분석 모듈), YouTube Data API, 웹 호출어·손동작 인식 |
| Appliance | LG ThinQ API / Mock |
| Database | PostgreSQL + pgvector (카탈로그·벡터 검색, 세션·작업·이력 기록, Alembic 마이그레이션). dev는 **AWS RDS PostgreSQL 16**(12/15 학원 PostgreSQL에서 전환), 로컬·CI 기본값은 SQLite (`RECORDS_BACKEND`) |
| CI/CD | GitHub Actions(CI·머지 큐·ECR push·웹 배포) + Jenkins(AWS SSM 배포·자동 롤백) |
| Infra | AWS (EC2, RDS, ECR, CloudFront, S3, SSM, CloudWatch) — [`cooking-ai-infra`](https://github.com/lg-ax-practial-project/cooking-ai-infra) |

## 3. 시스템 아키텍처

```mermaid
flowchart LR
    app["Flutter 앱<br/>(Android APK · Web PWA)"] --> cf["CloudFront (HTTPS)"]
    cf -- "/v1/*" --> api

    subgraph be["백엔드 EC2 · Docker Compose"]
        api["FastAPI<br/>(세션·이벤트 직렬화,<br/>발행 대기 기록 발행기)"] -- "작업 번호" --> redis[("Redis")]
        redis --> worker["Celery 워커"]
        worker --> agent["Agent<br/>(AGENT_MODULE: 고정 응답 / LangGraph)<br/>+ 사진 인식 · 기준 레시피 경로"]
    end

    agent --> llm["OpenAI<br/>(사진 판정 · Agent)"]
    api --> ext["Gemini TTS · YouTube Data API"]
    api --> pg[("PostgreSQL + pgvector<br/>(dev: AWS RDS, 12/15 전환)<br/>카탈로그·세션·작업·결과")]
    worker --> pg
```

**요청 흐름**: 앱이 요청하면 FastAPI가 작업 번호와 발행 대기 기록을 DB에 함께 저장하고, API 프로세스의 발행기가 Redis로 번호를 보냅니다. **별도 컨테이너의 Celery 워커**가 Agent를 실행하고, 서버는 Agent의 답을 검사해 세션과 작업 결과를 함께 기록합니다. 앱은 `GET /v1/jobs/{job_id}`로 진행 상태를 조회합니다.

## 4. 프로젝트 구조

| 경로 | 역할 |
|---|---|
| `backend/` | FastAPI, LangGraph, Celery |
| `frontend/` | Flutter 애플리케이션 |
| `recipes/` | 검증된 레시피 명세 |
| `scripts/` | 데이터 검증 및 DB 적재 |
| `eval/` | AI 성능 평가 및 개선 결과 |
| `docs/` | API·이벤트 및 개발 규약 |
| `infra/` | 인프라 및 배포 설정 (실제 AWS 인프라는 [`cooking-ai-infra`](https://github.com/lg-ax-practial-project/cooking-ai-infra)) |
| `.github/` | 협업 규칙 및 자동화 |

### Backend 세부 구조

```text
backend/
├── app/                    # FastAPI 서비스
│   ├── api/                #   API 엔드포인트
│   ├── schemas/            #   요청·응답 데이터 형식
│   ├── repositories/       #   DB 접근 (카탈로그, 세션 저장소)
│   ├── services/           #   서비스 로직 (세션, 사진, 메뉴, 음성, 참고 영상, 게스트)
│   ├── workers/            #   Celery 작업
│   └── core/               #   공통 설정
├── agent/                  # LangGraph Agent
│   ├── planning/           #   조리 계획 그래프 (가전 설정, 근거 검색, LLM)
│   ├── cooking/            #   조리 진행 그래프 (상태·이벤트·사진 확인)
│   ├── recognition/        #   재료·음식 인식 그래프
│   ├── reference_video/    #   참고 영상 검색·분석
│   ├── appliance_guides/   #   가전 매뉴얼 근거 데이터
│   ├── appliance_rules/    #   가전 설정 규칙
│   ├── recipes/, data/     #   레시피·샘플 데이터
│   └── tests/              #   Agent 테스트
├── migrations/             # Alembic (PostgreSQL `oneshot` 스키마)
├── playground/             # 개발용 Streamlit Playground
├── scripts/                # 카탈로그 임베딩 적재·계획 점검 스크립트
├── tests/                  # API·계약·스모크 테스트
├── compose.yaml            # 로컬 실행 (api · worker · redis)
└── compose.ec2.yaml        # dev 서버 덮어쓰기 설정
```

### Frontend 세부 구조

```text
frontend/
├── lib/
│   ├── auth/       # 게스트 토큰 발급·재사용
│   ├── menu/       # 재료 사진, 메뉴 추천, 식사 선호
│   ├── share/      # 공유 링크·완성 음식 인식
│   ├── plan/       # 조리 계획 API
│   ├── cooking/    # 조리 중 사진 확인
│   ├── voice/      # 음성 명령·TTS
│   ├── prototype/  # 조리 진행 화면·참고 영상
│   ├── config/     # API 주소 설정
│   └── theme/      # 디자인 테마
├── web/            # PWA manifest(share_target), 호출어·손동작 인식 스크립트
└── test/           # 위젯·API 테스트
```

## 5. 아키텍처 원칙

- LangGraph는 Planning과 Cooking 서브그래프로 구성한다.
- Vision AI는 관찰 정보를 추출하고 판단 및 계산은 코드에서 수행한다.
- agents의 노드와 Tool은 domain, integrations, repositories의 기능을 호출한다.
- FastAPI에서 세션 단위로 이벤트를 직렬화하고 LangGraph를 재개한다.
- Celery는 이미지 품질 확인 및 관찰 구조화 등 Vision 분석 작업을 담당한다.
- 실제 ThinQ 연동과 Mock 연동을 명확히 구분한다.
- 레시피의 원본은 recipes/에서 관리하며 검증 후 DB에 적재한다.

> 원칙의 agents·domain·integrations는 설계상 계층 이름입니다. 현재 코드에서는 `backend/agent/`(LangGraph 노드·Tool, 조리 판단·계산)와 `backend/app/services/`·`backend/app/repositories/`(외부 API·DB 접근)가 이 역할을 나눠 맡습니다.

## 6. API 개요

모든 업무 API는 `/v1` 아래에 있고, 게스트 토큰 발급(`POST /v1/guest-tokens`)을 빼면 `Authorization: Bearer <token>`이 필요합니다. 오래 걸리는 작업은 `202 Accepted`와 `job_id`를 돌려주고, 결과는 작업 조회로 받습니다. 전체 명세는 실행 중인 서버의 `/docs` 또는 [`backend/openapi.json`](backend/openapi.json)에서 확인합니다.

| 영역 | 엔드포인트 |
| --- | --- |
| 상태 확인 | `GET /health` (프로세스 생존) · `GET /ready` (Redis·저장소, 배포 판정 기준) |
| 인증·사용자 | `POST /v1/guest-tokens` · `GET /v1/me` · `POST /v1/me/consents` |
| 메뉴 찾기 | `POST /v1/menu-recognitions` · `POST /v1/recipe-recommendations` · `GET /v1/recipes` |
| 카탈로그 | `GET /v1/catalog/appliances/{model_code}` · `GET /v1/catalog/recipes` · `GET /v1/catalog/vector-search` |
| 조리 세션 | `POST·GET /v1/sessions` · `GET /v1/sessions/{id}` · `.../start` · `.../events` · `.../photos` · `.../questions` · `.../voice-intent` · `.../replan` · `.../cancel` · `.../finish` · `.../save` |
| 음성·영상 | `POST /v1/cooking-speech` (음성 WAV) · `GET /v1/reference-video` |
| 작업 | `GET /v1/jobs/{job_id}` |

## 7. CI/CD와 배포

```mermaid
flowchart LR
    pr["PR"] --> ci["CI<br/>repository-check · backend-lint · backend-test · frontend-test"]
    ci --> pass{"ci-pass"}
    pass --> mq["머지 큐<br/>(Squash)"]
    mq --> main["main"]
    main -- "backend 변경" --> ecr["ecr-push<br/>(OIDC → ECR)"]
    ecr --> jk["Jenkins: SSM 배포 → /ready → 실패 시 롤백"]
    jk --> status["커밋 상태 deploy/dev"]
    jk -- "배포 결과" --> teams["Teams 팀 채팅"]
    main -- "CI·web-deploy 실패, web-deploy 성공" --> teams
    main -- "frontend 변경" --> web["web-deploy<br/>(S3 + CloudFront) · APK 빌드"]
```

| 워크플로 | 하는 일 |
| --- | --- |
| [`ci.yml`](.github/workflows/ci.yml) | PR·머지 큐·main에서 저장소 검사, 백엔드 이미지 빌드·Compose 기동·`/ready`·스모크 테스트, Flutter 테스트. 결과를 `ci-pass` 하나로 모음. main push에서 `backend/`·`ci.yml`이 바뀌었거나 수동 실행이면 테스트한 바로 그 이미지를 ECR에 push |
| [`auto-merge.yml`](.github/workflows/auto-merge.yml) | 같은 저장소 브랜치에서 사용자가 연 PR(초안 제외)에 GitHub App으로 Squash 자동 병합을 예약 → CI 통과 시 머지 큐로 병합 |
| [`web-deploy.yml`](.github/workflows/web-deploy.yml) | main의 `frontend/`·`web-deploy.yml` 변경 또는 수동 실행 시 Flutter Web을 S3에 배포하고 CloudFront 캐시 무효화, Android APK 빌드 |
| [`notify-failure.yml`](.github/workflows/notify-failure.yml) | main의 `CI`·`web-deploy`가 실패하거나 `web-deploy`가 성공하면 Teams 팀 채팅에 한글 카드 전송(커밋 작성자 이름·GitHub 아이디 표시, `workflow_run`, Secret `TEAMS_WEBHOOK_URL`). PR·머지 큐·포크 PR은 보내지 않음 |

배포 이후(EC2 배포, 검증, 롤백, 알림)는 인프라 저장소 [`cooking-ai-infra`](https://github.com/lg-ax-practial-project/cooking-ai-infra)의 Jenkins 파이프라인이 맡습니다.

## 8. 개발 및 협업 규칙

### 브랜치

- main: 통합 및 보호 브랜치
- feat/*: 기능 개발
- fix/*: 오류 수정
- docs/*: 문서 작성 및 수정
- refactor/*: 코드 개선
- chore/*: 환경 설정 및 유지보수
- test/*: 테스트 작성

### 작업 흐름

```mermaid
flowchart LR
    a["main 최신화"] --> b["작업 브랜치 생성"] --> c["개발 및 테스트"] --> d["Commit → Push"] --> e["PR 생성"] --> f["CI 검사 및 리뷰"] --> g["Squash Merge<br/>(머지 큐)"] --> h["브랜치 자동 삭제"]
```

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

## 9. 문서 및 데이터 관리

- 기획, 화면 설계, 회의록: Notion 및 Figma
- 개발 문서·Planning 연동 명세: [docs/README.md](docs/README.md)
- API·이벤트 계약: docs/api/, [docs/contracts/](docs/contracts/) (JSON Schema 포함)
- Agent 개발·검증 보고: [docs/agent/](docs/agent/), 검증 원본: [docs/evidence/](docs/evidence/)
- 레시피 원본: recipes/
- DB 구조 변경 이력: [backend/migrations/](backend/migrations/) (Alembic)
- 기능 테스트: backend/tests/, backend/agent/tests/, frontend/test/
- AI 평가: eval/

동일한 정보를 여러 위치에서 독립적으로 관리하지 않는다.

## 10. 보안 원칙

- API Key, ThinQ Token, DB 접속 정보는 Git에 올리지 않는다.
- 환경변수는 .env로 관리하고 .env.example만 공유한다.
- 개인정보 및 실제 평가 이미지 원본은 외부 비공개 저장소에서 관리한다.
- 실제 가전 연동과 Mock 결과를 구분한다.
- dev 서버의 비밀값은 AWS SSM Parameter Store(SecureString)에서 배포 시점에 주입한다.
- 공개 시연은 게스트 토큰으로만 접근하고, 24시간 발급 상한(`GUEST_DAILY_LIMIT`)과 토큰 수명(`GUEST_TTL_SECONDS`)으로 제한한다. 상한이 0이면 발급이 닫힌다.
- 업로드 사진은 메타데이터를 제거하고 축소해 서버 볼륨에만 보관하며, 작업이 끝나면 정리한다.

## 11. 개발 환경

**필요한 것**: Docker Desktop. 별도 Python 설치나 AI 키 없이 로컬 서버를 띄울 수 있습니다.

```powershell
cd backend
.\run.cmd            # FastAPI · Redis · Celery 워커 기동 (http://127.0.0.1:8000/docs)
.\check.cmd inputs   # 사진·링크·검색 입력 흐름 확인
.\check.cmd          # 계획 → 조리 → 사진 → 완료까지 전체 흐름 확인
.\test.cmd           # 응답 형식·인증·소유권·실패 복구 테스트
```

Mac·Linux:

```bash
cd backend
cp .env.example .env      # DEMO_TOKEN_01·02를 서로 다른 임의 값으로 채움
docker compose -f compose.yaml up -d --build --wait
docker compose -f compose.yaml exec -T api python -m tests.smoke
```

Frontend:

```bash
cd frontend
flutter pub get
flutter test
flutter run --dart-define=API_BASE_URL=<백엔드 주소>
```

세부 실행·마이그레이션·벡터 검색·EC2 배포 방법은 [backend/README.md](backend/README.md), Agent Playground는 [backend/playground/README.md](backend/playground/README.md)를 참고합니다.

---

<div align="center">

LG AX School 실전 프로젝트 · 팀 오맡기세(5MAKASE)

</div>
<!-- merge queue test B -->
