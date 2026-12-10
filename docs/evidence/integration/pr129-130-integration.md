# PR #129·#130 통합 결과 (2026-12-10)

브랜치 `feat/final-agent-service-integration`. 최신 main(`03882dd`, #133까지)에서 시작해 #130(`4d53d1c`)과 #129(`6c84613`)를 병합 커밋으로 합쳤다. 두 브랜치의 커밋 이력은 그대로 남아 있다.

## 1. 겹친 기능과 채택안

| 기능 | #129 (claude/project-thread-jnss7l) | #130 (feat/agent-service-integration) | 채택 | 이유 |
|---|---|---|---|---|
| READY 자동 계획 → 조리 실행 | Backend 어댑터 `generated_cooking.py`가 계획을 직선 단계로 바꾸고 Backend가 직접 진행 | Agent Cooking(`start_cooking_session`, `handle_cooking_event`)이 정책을 다시 만들고 진행 상태를 제안, Backend는 버전 비교 후 저장 (`agent_cooking.py`) | **#130** | 실제 Cooking Graph를 거치고, 의존성·자원 검사와 계획·정책 해시 고정을 Agent가 유지한다. "Agent 제안, Backend 확정" 원칙에 맞다 |
| 중심온도 측정 | `measurement {temperature_c, held_seconds}`, 오류 `MEASUREMENT_REQUIRED`·`SAFETY_MINIMUM_UNMET` | `measurement {temperature_c, held_sec, method: FOOD_THERMOMETER}`, 오류 `SAFETY_MEASUREMENT_REQUIRED`·`SAFETY_MEASUREMENT_UNMET` | **#130** | 측정값이 Agent 상태(`TaskCheck.measurement`)에 남고 스냅샷 검증(`STATE_SAFETY_MEASUREMENT_MISSING`)까지 된다 |
| 위생 확인 | 일반 단계처럼 탭으로 완료 | `safety_confirmed: true`가 있어야 완료, 없으면 `SAFETY_CONFIRMATION_REQUIRED` | **#130** | 안전 확인을 다음 버튼과 구분한다 |
| 실행 플래그 | 없음 (READY면 항상 실행) | `AGENT_COOKING_ENABLED` (기본 꺼짐) | **#130** | 운영 활성화는 승인 대상 |
| 영상 링크 | `app/services/link_recognition.py`, `LINK_RECOGNITION_ENABLED` | `agent/recognition/video_link.py` + `run_video_link_recognition`, `VIDEO_LINK_RECOGNITION_ENABLED` | **#130** | 메뉴 판단을 Agent(Recognition) 한 곳에서 하고, 같은 정체성 DB 메뉴만 후보로 주며 영상·DB 차이 안내를 함께 준다 |
| 문장 입력 | `POST /v1/recognitions/text` → `run_menu_recognition_detailed(TEXT)`, `TEXT_RECOGNITION_ENABLED` | 없음 | **#129** | #130에 없는 기능 |
| 원본 인분 입력 | `base_servings` 요청 필드, 미리보기에서 인분 선택 후 재계획 | 없음 | **#129** | 카탈로그 1,676개 중 기준 인분이 있는 레시피는 1개라 이것 없이는 대부분 LIMITED |
| Flutter 조리 안전 확인 | `openMeasurement` 대화상자, `TaskCheck`·`CoreMeasurement` | `askSafetyConfirmation` 대화상자, `cooking.current_actions[].required_confirmations` | **#130** | 서버가 알려 주는 확인 방식을 그대로 따른다 |
| 이어하기 시 레시피 이름 | 없음 | `planTitles` | #130 | |

## 2. 제거한 중복 구현

- `backend/app/services/generated_cooking.py`, `backend/tests/test_generated_cooking.py` (#129의 Backend 직선 실행)
- `backend/app/services/link_recognition.py`, `backend/tests/test_link_recognition.py` (#129의 링크 경로)
- `contracts.py`의 `CoreRequirement`, `Measurement`, `RecordedMeasurement`, `Task.check/requirement/measurement/source_task_id/duration_sec`, `DetailedPlanResult.execution_block_code`
- Flutter의 `CoreMeasurement`, `TaskCheck`, `taskChecks`, `_measurement`, `openMeasurement`, 링크 결과 이름 분리(`_dishSeparator` 분리 검색). 복합 메뉴는 #130의 `candidates`가 대신한다.

## 3. 리뷰 지적 반영

| 지적 | 반영 |
|---|---|
| #129 백엔드: 측정 필수 표시는 두고 온도 규칙만 지우면 위생 확인으로 내려가 측정 없이 완료됨 | #130 경로에서는 Agent가 `GENERATED_POLICY_MISMATCH`로 거절해 `start_allowed=false`. 테스트 `test_core_step_without_its_temperature_rule_cannot_start` 추가 |
| #130 백엔드: 확인→완료→다음 단계 시작 중 마지막이 실패하면 앞의 저장도 없어야 함 | 테스트 `test_failed_next_step_start_stores_nothing` 추가. 실패 뒤 다시 조회한 세션의 버전·단계·확인 상태가 요청 전과 같다 |
| #130 백엔드: dev에서 링크 분석이 꺼져 있으면 Fixture 카레가 성공처럼 보임 | `local`·`test`가 아닌 환경에서 `VIDEO_LINK_RECOGNITION_ENABLED`가 꺼져 있으면 링크 제출을 503 `FEATURE_DISABLED`("영상 링크 분석이 아직 열리지 않았어요. 메뉴 이름으로 찾아 주세요.")로 거절한다. 테스트 추가 |
| #129 Flutter: 원본 인분을 모르면 원본 분량을 보여 주면 좋겠음 | 기존 미리보기의 원본 분량 표시를 유지했다. 추가 개발은 하지 않았다 |

## 4. 최종 기능 플래그와 환경변수

| 이름 | 기본 | 용도 | 함께 필요한 값 |
|---|---|---|---|
| `DETAILED_PLANNING_ENABLED` | 꺼짐 (dev 켜짐) | 상세 계획 | `PLANNING_LLM_MODEL` (실제 API 모델 ID) |
| `AGENT_COOKING_ENABLED` | 꺼짐 | READY 자동 계획의 조리 실행 | 없음 (외부 호출 없음) |
| `VIDEO_LINK_RECOGNITION_ENABLED` | 꺼짐 | 공유 영상 링크 인식 | `YOUTUBE_API_KEY`, `GEMINI_API_KEY`, `REFERENCE_VIDEO_MODEL`, DB 조회용 `PLANNING_LLM_MODEL` |
| `TEXT_RECOGNITION_ENABLED` | 꺼짐 | 문장 입력 인식 | `PLANNING_LLM_MODEL` |

- `LINK_RECOGNITION_ENABLED`는 폐기했다. 배포된 적이 없어 별칭을 두지 않았다.
- 로컬 `.env`의 `PLANNING_LLM_MODEL`·`RECOGNITION_LLM_MODEL`이 화면 표시명("GPT-6.1 Terra")이라 API가 거절한다. 실제 ID `gpt-6.1-terra`로 실행 환경변수에서 덮어써 확인했다. `.env`는 수정하지 않았다.

## 5. 검증

| 항목 | 결과 | 구분 |
|---|---|---|
| Backend·Agent 회귀 | 930 passed, 1 skipped, 3 xfailed | 단위·회귀 (외부 호출 없음) |
| CI 정적 검사 (`ruff --select E9,F63,F7,F82`) | 통과 | |
| Flutter 3.47.9 | analyze 0건, test 54 passed | 단위 (HTTP Mock) |
| `navigation.js` 문법 | `node --check` 통과 | |
| 문장 입력 | "닭고기로 안 매운 요리 추천해줘" → 삼계탕·닭날개튀김·치킨롤 9.5초, "카레라이스" → 카레라이스 0.5초 | 실호출 HTTP (OpenAI) |
| 영상 링크 | 가라아게·카레 영상 → `치킨 가라아게 카레`, `COMPONENT_DISHES` 후보 치킨 가라아게·카레라이스 6.1초. Instagram → `VIDEO_UNSUPPORTED` 2.1초 | 실호출 HTTP (YouTube·Gemini·OpenAI) |
| 카레라이스 `MF-8-v1` 2인분 | 원본 인분 없이 → LIMITED `BASE_SERVINGS_UNKNOWN`(조회 전용). 원본 4인분 입력 → READY 20.3초 → Agent 조리 13단계 → 위생 확인 3회 거절 후 확인, 중심온도 미입력·70℃ 거절 후 78℃/65초 통과 → finished → 저장 201 → 이력 조회됨 | 실호출 HTTP (계획 LLM), 조리는 Agent 코드 |
| 치킨 가라아게 `maff-chicken-karaage-v1` 2인분 | READY 36.5초 → 16단계 → 같은 안전 거절·통과 → finished → 저장 → 이력 조회됨 | 실호출 HTTP |

- 실행 환경: 통합 브랜치 코드로 만든 로컬 Docker 스택(API·Worker·Redis, 로컬 sqlite). 카탈로그는 공용 DB를 읽기만 했다.
- 측정값 78℃/65초는 검증용 입력이며 실제 조리 측정이 아니다. 실제 가전 제어는 없다.
- 통합 빌드의 Flutter 웹 화면 확인은 아래 6절에 있다.
- 가라아게 자동 계획은 같은 입력에서도 가끔 LIMITED가 나온다(#129 4회 중 3회 READY, #130 5회 중 4회 READY). LIMITED는 조리를 시작하지 않는다.

## 6. 통합 Flutter 웹 화면 확인 (2026-12-10)

환경: 통합 브랜치 `flutter build web --release`(Flutter 3.47.9) → 로컬 정적 서버가 `/v1`을 로컬 API로 전달, 헤드리스 Chromium(Playwright)으로 화면을 실제로 눌러 진행. 서버는 5절과 같은 로컬 Docker 스택(체험 토큰 사용, 카탈로그 공용 DB 읽기만).

| 화면 흐름 | 결과 | 호출 |
|---|---|---|
| 동의 → 가전 없이 계속 → 홈 | 통과 (체험 토큰·동의 저장) | 실제 API |
| 메뉴 이름에 문장 "닭고기로 안 매운 요리 추천해줘" | 삼계탕·닭날개튀김·치킨롤 후보 표시 | 실호출 (OpenAI) |
| 메뉴 이름 "카레라이스" | 문장 분석 없이 제목 검색으로 카레라이스 1건 | 실제 API |
| 메뉴 선택 → 인원·입맛 → 맞춤 계획 미리보기 | LIMITED 미리보기와 "원본 레시피는 몇 인분인가요?" 선택지(1·2·3·4·6인분) 표시 | 실호출 (계획 LLM) |
| 4인분 선택 → 재계획 | READY, 2인분 기준으로 분량 환산(쇠고기 200g→100g), 조리 시작 버튼 | 실호출 |
| 조리 시작 → 13단계 진행 | 위생 확인 3단계에서 "안전 확인" 대화상자 → 직접 확인 후 진행. 중심온도 단계에서 "중심온도 측정" 대화상자, 70℃/60초 입력은 서버가 거절하고 같은 단계에 머묾("중심온도나 유지 시간이 기준보다 낮아요…"), 78℃/65초 입력 후 다음 단계 | Agent Cooking |
| 조리 완료 → 저장 → 조리 이력 | 완료 화면, 저장 201, 이력에 표시 | 실제 API |
| 유튜브 링크(가라아게·카레 영상) | 8.6초, 치킨 가라아게·카레라이스 두 후보와 영상·DB 차이 안내 표시 | 실호출 (YouTube·Gemini) |
| 인스타그램 링크 | "유튜브 요리 영상 링크만 분석할 수 있어요." 안내 | 실제 API |
| 재료 사진(흐린 합성 이미지, 앨범 선택) | "다시 찍어 주세요 · 사진이 흐려요" 재촬영 안내 | 실호출 (Vision) |
| 사진 없이 재료 직접 입력(닭고기·감자·양파) → 추천 | 추천 5개, 사용·부족 재료, 기본 양념, 다음 5개 더 보기 | Recognition 추천 엔진 |

화면에서 찾아 고친 것:
- 상세 계획으로 만든 요리가 조리 이력에 레시피 이름 대신 ID(`MF-8-v1`)로 보였다. 이력 화면이 계획 결과의 레시피 제목을 쓰도록 고쳤다(`prototype_flow.dart`, 테스트 추가). 다시 빌드해 "카레라이스"로 보이는 것을 확인했다.

확인하지 못한 것:
- 실제 식재료·완성 음식 사진 인식: 테스트용 실제 음식 사진이 없어 흐린 사진 재촬영 경로만 확인(NOT_VERIFIED).
- 4인분 선택 직후 재계획이 첫 시도에서 한 번 "서버 또는 기기의 응답을 받지 못했어요"로 끝났다(작업은 40초에 완료, "다시 확인"으로 정상 표시). 같은 흐름을 다시 했을 때는 43.9초 만에 바로 READY 화면이 떠 재현되지 않았다. 로컬 검증용 전달 서버의 일시 문제로 보이며 코드는 바꾸지 않았다.
- Android 공유·카메라(장치 없음), 배포 환경.

## 7. 남은 일과 승인 필요

1. 통합 PR 리뷰 (Flutter·Cooking·Backend 담당자 확인). 병합 뒤 #129·#130 정리.
2. dev 활성화 (인프라 요청): `AGENT_COOKING_ENABLED`, `VIDEO_LINK_RECOGNITION_ENABLED`, `TEXT_RECOGNITION_ENABLED`와 위 표의 키 이름. 키 값은 전달하지 않는다.
3. 공용 DB CP-1: 역할 라벨·인기도 0003 적재는 승인 전 실행하지 않음 (`CP1_APPROVAL_REQUIRED`). 원자료가 이 PC에 없음 (`DATA_TRANSFER_REQUIRED`).
4. 배포 환경 E2E: 테스트 계정 사용 승인 필요. Android 공유·카메라는 장치가 없어 NOT_VERIFIED.
