# Agent 인수인계 현황 (2026-12-10)

기준: origin/main `db6795f`(#128) + 작업 브랜치 `claude/project-thread-jnss7l`. 확인된 사실은 코드·실행 결과로, 추정은 "추정"으로 표시한다.

## 1. 전체 구조

| 영역 | 위치 | 책임 |
|---|---|---|
| Flutter | `frontend/lib/prototype/prototype_flow.dart`(+ `assets/prototype_v7` HTML 화면), `plan/`, `share/`, `menu/` | 입력 수집, API 호출, 상태 표시 |
| FastAPI | `backend/app/api/main.py` | 인증(데모·게스트 토큰), 멱등 키, 세션 상태 전이, 작업 접수 |
| Worker | `backend/app/workers/jobs.py` (Celery + Redis) | plan / menu_recognition / menu_plan / photo_check 작업 실행 |
| 저장 | `app/repositories/db.py` SQLite(`DATA_DIR`) — 세션·작업·영수증 / `catalog.py` PostgreSQL `oneshot` 스키마 — 레시피·가전(읽기) | Backend만 기록 |
| Agent | `backend/agent/{recognition,recommendation,planning,cooking}`, 진입점 `agent/entrypoints.py` | 분석·판단·제안 (DB 쓰기 없음) |

## 2. 실제 실행 흐름

사진·링크 → `POST /v1/menu-recognitions` → Worker. 식재료·완성 음식 사진은 `RECOGNITION_VISION_PROVIDER` 설정 시 실제 Recognition, 그 외(링크 포함)는 `AGENT_MODULE`(기본 `fixture_agent`) → **링크 분석은 기본 설정에서 Fixture 응답**.
재료 → `POST /v1/recommendations` → `run_menu_recognition_detailed`(Recognition 공통 엔진, 단일 진입점) → 추천 5개·더 보기.
메뉴 선택 → `POST /v1/sessions`: `reference`(DB 원문 단계 그대로) / C0(Fixture 계획) / `detailed`+`auto_generate`(실제 Planning).
조리 → `start` → `events(task_completed)` → `photos`(관찰 안내) → `finish` → `save` → `GET /v1/sessions`(이력).

## 3. 기능별 상태

| 기능 | Agent | Backend | Flutter | 실제 통합 검증 |
|---|---|---|---|---|
| 재료·완성 음식 사진 인식, 재촬영 | 완료 | 연결(설정 필요) | 화면 있음 | 이번 인수인계에서 미검증 |
| 추천(조건·알레르기·더 보기) | 완료 | `/v1/recommendations` | 연결 | 이번 인수인계에서 미검증 |
| 자연어 텍스트 의도 분석 | 완료(Agent) | 추천 요청은 구조화 필드만 받음 | 메뉴 입력은 카탈로그 검색 위주(추정, TASK-3에서 확인) | 미검증 |
| 유튜브·레시피 링크 | 영상 식별 구현 | 링크 작업이 Fixture로 감 | 입력 UI 있음 | **미연결** |
| Planning 자동 생성 | READY/LIMITED/BLOCKED | `detailed_planning` | 미리보기 표시 | 실제 호출 확인 |
| Planning → Cooking 실행 | — | **#129에서 연결**(어댑터·측정 게이트) | 측정값 입력·원본 인분 입력 UI 없음 | API E2E 통과(카레·가라아게) |
| Cooking 엔진(`agent/cooking`) | 검수 정책 전용, 생성 정책 거부 | 서비스에 미연결 | — | 해당 없음 |
| 가전 | 안내·MOCK 명령 후보 | 등록·조회 | 등록 화면 | 실제 제어 없음(의도) |

## 4. 계약·연동 문제 (확인됨)

1. READY 상세 계획도 `PLAN_NOT_EXECUTABLE`로 시작 불가 → #129에서 Backend 검증 통과 시만 시작 가능하게 수정.
2. 카레라이스 MF-8-v1은 DB `base_servings`가 없어 LIMITED(`BASE_SERVINGS_UNKNOWN`) → 사용자 확인 `base_servings` 입력 추가(#129). Flutter 입력 UI 필요.
3. 중심온도 단계는 측정값이 필요하지만 Flutter는 `task_completed`만 보냄 → 앱에서 해당 단계 422. Flutter 수정 필요.
4. `.env`의 `*_LLM_MODEL=GPT-6.1 Terra`는 표시명이라 API에서 `model_not_found`. 실제 ID는 `gpt-6.1-terra`(모델 목록 API로 확인). `.env`는 수정하지 않았고 실행 시 환경변수로 덮어씀.
5. `.env`에 `DATABASE_URL`이 비어 있고 `DB_HOST` 등 분리 변수만 있음 → 코드는 `DATABASE_URL`만 읽음. 로컬 실행 시 조합 필요.
6. 공용 DB revision `0002_d4_catalog` — 역할 라벨·인기도 migration(0003) 미적용(CP-1 승인 대기).
7. 계획 생성 20~49초 측정(실제 호출 6회) — Backend 계획 예산 60초에 근접.
8. 기획서 `docs/oneshot-onecook-plan.md`, 로컬 원자료(`backend/.local/recommendation-v5-data/`), 이전 진행 기록이 이 PC·저장소에 없음 → DATA_TRANSFER_REQUIRED.

## 5. 남은 작업과 완료 조건

| 작업 | 완료 조건 |
|---|---|
| Flutter 측정값·원본 인분 입력 | 앱에서 카레·가라아게 계획→시작→측정→완료→저장 |
| 링크 분석 실제 경로 연결 | 유튜브 URL이 Fixture가 아닌 실제 분석 결과 반환 |
| 텍스트 자연어 추천 연결 | 자연어 입력이 Recognition 의도 분석을 거쳐 추천 |
| 로컬 E2E 8개 시나리오 | 실제 호출/Mock 구분해 기대·실제 결과 기록 |
| 공용 DB 적용 준비 | 절차·검증 쿼리·롤백 문서, 실제 변경은 CP-1 승인 후 |
| 배포 검증 | 실행 이미지 SHA와 main 일치, 배포 흐름 확인 |
