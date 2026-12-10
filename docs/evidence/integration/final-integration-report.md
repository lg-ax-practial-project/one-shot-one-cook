> 2026-12-10 갱신: PR #129와 #130을 하나로 합쳤다. 기능별 채택안과 통합 후 검증은 [pr129-130-integration.md](pr129-130-integration.md)를 따른다. 아래 표의 #129 단독 구현 중 Backend 실행 어댑터와 링크 경로는 #130 구현으로 대체됐다.

# 최종 통합 보고서 (인수인계 이후, 2026-12-10)

기존 Recognition 성능 보고서(`docs/evidence/recognition/final/`)는 그대로 두고, 이번 인수인계 이후 **실제로 수정한 기능과 신규 통합 검증**만 정리한다.
표기: **실호출** = 실제 OpenAI·Gemini·YouTube·공용 카탈로그 DB(읽기 전용) 호출, **단위** = Mock/가짜 공급자 테스트, **NOT_VERIFIED** = 실행하지 않음.

- 작업 브랜치: `claude/project-thread-jnss7l` / PR: [#129](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/129) (Draft)
- 검증 환경: 사용자 PC Docker. 로컬 compose 프로젝트 `oneshot-e2e`(API·Celery Worker·Redis) + 공용 카탈로그 DB 읽기 전용. `.env`는 수정하지 않고 모델 ID·기능 플래그를 실행 환경변수로 덮어씀.
- 실행 모델: Planning·문장 분석 `gpt-6.1-terra`, 사진 `openai`(RECOGNITION_VISION_PROVIDER), 영상 `gemini-3.5-flash-lite`.

## 1. 핵심 작업 결과

| 작업 | 기존 상태 | 수정 내용 | 실제 검증 | 최종 상태 |
|---|---|---|---|---|
| Planning → Cooking | READY여도 `PLAN_NOT_EXECUTABLE`로 시작 불가 | Agent Cooking 실행(#130 채택, `AGENT_COOKING_ENABLED`), 중심온도 측정 게이트, `base_servings` 입력(#129) | 실호출 HTTP E2E 카레·가라아게: 계획→시작→측정 게이트→완료→저장→이력 | DONE (PR 병합 대기) |
| Flutter 조리 화면 | 중심온도 단계에서 측정값을 못 보내 422 | 온도계 측정값 입력, 원본 인분 선택 후 재계획 | Flutter analyze 0, test 52 passed (단위) / 화면 클릭 NOT_VERIFIED | DONE (담당자 확인 필요) |
| Flutter 사진 | 실제 Recognition 연결됨(설정 시) | 변경 없음 | 실호출: 흐린 식재료 사진 → RETAKE_REQUIRED(6.2초), 흐린 음식 사진 → retake(4.2초). 실제 음식 사진은 로컬 테스트 이미지 없음 → NOT_VERIFIED | 연결 확인 |
| Flutter 텍스트 | 메뉴 입력은 카탈로그 제목 검색만 | `POST /v1/recognitions/text` + 앱에서 문장·조건이면 문장 분석, 메뉴 이름이면 기존 제목 검색 | 실호출 HTTP 6건(아래 3절) | DONE, 기본 꺼짐 (`TEXT_RECOGNITION_ENABLED`) |
| Flutter 링크 | 링크 분석이 Fixture(항상 카레)로 감 | YouTube 상세 확인 + Gemini 영상 식별, 복합 메뉴는 구성 요리로 제안 | 실호출 HTTP: 가라아게·카레 영상 → `치킨 가라아게 / 카레` 5.1초, Instagram → 이름 검색 안내 | DONE, 기본 꺼짐 (`VIDEO_LINK_RECOGNITION_ENABLED`, #130 구현 채택) |
| Android 공유·카메라 | 매니페스트에 `text/plain` 공유 수신 있음 | 변경 없음 | 기기·에뮬레이터·adb 없음 | NOT_VERIFIED |
| 공용 DB 적용 준비 | CP-1 자료(`docs/agent/recognition-cp1-package.md`) 존재, 공용 DB revision `0002_d4_catalog` | 변경 없음(승인 전 금지) | 공용 DB 읽기 전용으로 revision 확인 | CP1_APPROVAL_REQUIRED, 원자료 DATA_TRANSFER_REQUIRED |
| 로컬 E2E | 미실행 | 위 경로로 8개 시나리오 | 아래 2절 | 7/8 실행 (실제 음식 사진 제외) |
| 실제 배포 E2E | — | 없음 | 배포 API `/v1/*`가 인증 없이 401 응답(서버 응답 확인만). EC2 실행 이미지·버전 확인 권한 없음 | NOT_VERIFIED (테스트 계정 사용 승인 필요) |

## 2. 로컬 E2E 시나리오 (TASK-4)

| 사례 | 흐름 | 결과 | 구분 |
|---|---|---|---|
| 식재료 사진 | 인식 → 확인 → 추천 → 선택 | 로컬 테스트 이미지 없음. 기존 평가 근거만 있음(`recognition-final-report.md`) | NOT_VERIFIED |
| 흐린 사진 | RETAKE → 재제출 | 흐린 사진 2종 모두 재촬영 요청(UNIDENTIFIABLE, LOW_LIGHT). 재제출 후 정상 처리는 실제 사진이 없어 미확인 | 실호출 (일부) |
| 완성 음식 사진 | 요리명 → 레시피 검색 | 실제 음식 사진 없음 | NOT_VERIFIED |
| 자연어 입력 | 의도·조건 → 추천 | "닭고기로 안 매운 요리 추천해줘" → 삼계탕·닭날개튀김·치킨롤 (9.2초) | 실호출 |
| 유튜브 URL | 영상 분석 → 복합 메뉴 후보 | `치킨 가라아게 / 카레` → 앱이 구성 요리별 카탈로그 검색 | 실호출 |
| 미등록 메뉴 | NO_MATCH → 외부 검색 안내 | "마라샹궈 만들고 싶어" → NO_MATCH(2.3초). 메뉴 이름만 입력하면 기존 외부 레시피 미리보기 제안 유지 | 실호출 |
| 카레라이스 | Planning → Cooking → 완료 | 4절 | 실호출 |
| 치킨 가라아게 | Planning → Cooking → 완료 | 4절 | 실호출 |

같은 Idempotency-Key 재전송 시 동일 응답이 오고 세션이 중복 생성되지 않음을 두 메뉴 모두에서 확인했다.

## 3. 문장 입력 실호출 결과 (`POST /v1/recognitions/text`)

| 입력 | 응답 | 소요 |
|---|---|---|
| 닭고기로 안 매운 요리 추천해줘 | CANDIDATES: 삼계탕, 닭날개튀김, 치킨롤 | 9.2초 |
| 냉장고에 두부랑 애호박 있어 뭐 해먹지 | CANDIDATES: 두부청국장죽, 된장찌개, 두부곤약조림 | 5.4초 |
| 땅콩 알레르기 있는데 새우 빼고 뭐 먹지 | LIMITED: 재료나 메뉴를 함께 적어 달라는 안내 | 2.4초 |
| 카레라이스 | CANDIDATES: 카레라이스 (LLM 호출 없이 제목 일치) | 0.6초 |
| 오늘 날씨 어때 | LIMITED: 요리 관련 요청 안내 (LLM 호출 없음) | 0.0초 |
| 마라샹궈 만들고 싶어 | NO_MATCH | 2.3초 |

6건은 기능 확인용이며 정확도 수치가 아니다. 개발셋·독립셋 정확도는 기존 보고서 값을 따르고, 이번에 새로 측정하지 않았다.

## 4. Planning → Cooking 실호출 결과

| 메뉴 | 계획 | 소요 | 작업 수 | 시작 | 중심온도 게이트 | 완료·저장·이력 |
|---|---|---|---|---|---|---|
| 치킨 가라아게 (maff-chicken-karaage-v1) | READY | 40.6초 | 15 | 200 | 미입력 422 → 70℃ 422 → 78℃·65초 200 | 200 · 201 · 조회됨 |
| 카레라이스 (MF-8-v1, base_servings=4) | READY | 26.4초 | 14 | 200 | 동일 | 200 · 201 · 조회됨 |
| 카레라이스 재실행 (main #133 병합 뒤) | READY | 26.4초 | 15 | 200 | 동일 | 200 · 201 · 조회됨 |
| 치킨 가라아게 재실행 (main #133 병합 뒤) | **LIMITED** | 42.6초 | 0 | 시작 불가(PLAN_NOT_READY) | — | — |

- 가라아게는 실호출 4회 중 **READY 3회, LIMITED 1회**였다. LIMITED는 자동 생성 결과가 원문의 조리 도구를 빠뜨린 경우(`AUTOGEN_SOURCE_VALIDATION` / `TOOL_MISSING`)로, 검증이 의도대로 실행을 막은 것이다. 모델 출력이 매번 같지 않으므로 시연에서는 계획이 LIMITED로 나올 수 있다. 지시서가 허용한 대로 검증된 계획을 시연용으로 미리 생성해 두는 방법이 있으나 이번에는 적용하지 않았다(적용 시 실시간 생성 성공으로 보고하지 않는다).

- 카레 `base_servings=4`는 원본 근거가 없는 **시험 입력**이다. 원본 인분이 없으면 LIMITED(`BASE_SERVINGS_UNKNOWN`)이며, 앱은 사용자가 고른 값만 보낸다.
- 직접 Planning 호출 시간 20.3 / 45.0 / 49.1 / 42.2초. Backend 예산 60초에 근접하므로 시연 전 재측정이 필요하다. 계획 캐시는 적용하지 않았다.
- 조리 중 사진은 관찰 안내만 하고 완료·식품 안전을 판정하지 않는다. 가전 설정이 들어간 계획은 실행하지 않는다(`APPLIANCE_COMMAND_UNSUPPORTED`).

## 5. 테스트 결과

| 항목 | 결과 |
|---|---|
| Backend·Agent 전체 (Docker python:3.12) | 928 passed, 1 skipped, 3 xfailed / ruff(E9,F63,F7,F82) 통과 |
| 신규 Backend 테스트 | 생성 계획 실행 16 · 링크 식별 10 · 문장 입력 11 |
| Flutter 3.47.9 (Docker) | analyze 문제 없음, test 52 passed (신규 4) |
| PR #129 CI | repository-check, backend-lint, backend-test, frontend-test, ci-pass 통과 (merge c3c7afb 기준) |
| 실제 화면 통합(브라우저·기기 클릭) | NOT_VERIFIED |

## 6. 발견·수정한 문제

1. `base_servings=None`이 Agent 요청에 들어가 가라아게 계획이 `AGENT_CONTRACT_ERROR` → 제거하고 회귀 테스트 추가.
2. `.env`의 `PLANNING_LLM_MODEL`·`RECOGNITION_LLM_MODEL`이 표시명(`GPT-6.1 Terra`)이라 API 거부. **문장 의도 분석도 `PLANNING_LLM_MODEL`을 읽는다**(Recognition 전용 변수 아님). 실제 ID `gpt-6.1-terra`를 실행 환경에 넣어야 한다.
3. `.env`에 `DATABASE_URL`이 비어 있음(분리 변수만 있음). 카탈로그 조회는 `DATABASE_URL`만 읽는다.
4. PR이 main과 충돌하면 GitHub CI가 돌지 않았다 → main 병합 후 재실행해 통과.

## 7. 승인 대기·남은 문제

| 항목 | 상태 | 필요한 것 |
|---|---|---|
| PR #129 Ready 전환(자동 병합) | 대기 | 주원 확인. Backend·Cooking·Flutter 담당자 확인 필요 사항은 PR 본문에 표시 |
| 운영에서 문장·링크 기능 켜기 | 승인 필요 | `TEXT_RECOGNITION_ENABLED=1`, `VIDEO_LINK_RECOGNITION_ENABLED=1`, `AGENT_COOKING_ENABLED=1`, `REFERENCE_VIDEO_MODEL`, 올바른 `PLANNING_LLM_MODEL` |
| 공용 DB 0003 적용·역할 라벨·인기도 적재 | CP1_APPROVAL_REQUIRED | CP-1 승인 + 원자료 전달(DATA_TRANSFER_REQUIRED: `backend/.local/recommendation-v5-data/`가 이 PC에 없음) |
| 배포 E2E | NOT_VERIFIED | 배포 서버 테스트 계정 사용 승인, EC2 실행 이미지 확인 권한 |
| Android 공유·카메라 | NOT_VERIFIED | 실기기 또는 에뮬레이터 |
| 실제 음식·식재료 사진 E2E | NOT_VERIFIED | 테스트 이미지 전달 |
| Planning 응답 시간·안정성 | 확인 필요 | 20~49초(예산 60초 근접), 가라아게 READY 3/4 |
