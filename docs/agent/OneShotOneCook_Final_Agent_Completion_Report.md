# One Shot One Cook — Agent 최종 완료 보고서 (v2 인수인계)

- 기준 시점: 2026-12-16 밤 (KST). 코드 기준 main: `3fbffbb` (PR #253 병합 후).
- 기능 동결: 12/18 18:00 KST. 리허설 12/19, 발표 12/22.
- 사진·영상 실검증(E03·E04·E06) 결과는 8장에 있습니다.
- 결과 구분: **REAL** = 실제 API·실제 DB, **OFFLINE** = 외부 호출 0회(가짜 LLM·스냅샷), **HUMAN** = 사람 직접 확인.

## 1. 결론

- 텍스트 입력 → DB/웹 레시피 → 메뉴 1개 선택 → 실제 Planning → Cooking(Mock 가전 승인·시작 확인·속익음 확인) → 완료까지 Streamlit에서 실제 호출로 끝까지 진행했습니다(REAL).
- 이번 작업으로 고친 결함은 13건입니다(PR 9개, 모두 병합). 실사진·영상 검증에서 찾은 5건 포함.
- 전체 회귀: `9795747` Docker 오프라인 1555 passed(0 failed), 이후 `3fbffbb`까지 로컬 오프라인 1562 passed, 18 skipped, 3 xfailed, 0 failed. 시작 기준 1516에서 새 테스트 46개 추가, 기존 실패 0.
- 아직 남은 것: E03 화면 조리 완료(RDS 터널 필요), 사람 직접 확인(U-30), 공식 평가셋이 필요한 추천 품질 실험.

## 2. 병합된 변경

| PR | ID | 내용 |
|---|---|---|
| [#244](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/244) | U-01·U-02·U-03 | 메뉴 탭 Cooking은 지금 선택한 메뉴의 계획만 사용(개발자 도구 계획 누수 차단, 메뉴 해제 시 계획 무효화). 메뉴 1개 선택. 웹 레시피 검색 기본 꺼짐 |
| [#245](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/245) | U-04 (REVIEW-R10) | 사용자가 확정한 재료만 `context.recognized_ingredients`로 Planning에 전달, 계획 화면에 보유/준비 필요 표시 |
| [#246](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/246) | U-05 (D-1)·U-06 (DEV-R02)·U-07 (REVIEW-R11) | "간장 만드는 법"은 간장 자체를 찾음(간장게장 제외), 메뉴명 오타는 "혹시 ○○?"로 먼저 확인(자동 전환·웹 검색 없음), 주식·축구 같은 단어가 있어도 음식 문장이면 차단하지 않음 |
| [#247](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/247) | 신규(실사용 검증 중 발견) | 재우기 30분이 두 번 들어가 60분이 되던 Planning 결함 수정 |
| [#249](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/249) | 실사진 검증 | 밥 없는 스튜를 카레라이스로 인식하던 음식 인식 프롬프트 수정 |
| [#250](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/250) | 영상 검증 | 공유 영상 요리를 일반 범주(치즈빵)로 바꾸지 않고 고유 이름 유지 |
| [#251](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/251) | E03 | 지지다·부치다를 가열로 인식(양파전 계획 BLOCKED 해결) |
| [#252](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/252) | E04 | 공유 영상 요리의 다른 한글 표기로 웹 레시피 재검색(카차푸리 → 하차푸리) |
| [#253](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/253) | E04 화면 | 계획 화면 "12~15분"이 "1215분"으로 보이던 표시 수정 |

## 3. Streamlit 실사용 검증 (REAL, http://localhost:18509, Vision gpt-4.1-mini)

| 항목 | 입력·조작 | 결과 | 판정 |
|---|---|---|---|
| U-03 | 첫 화면 | 웹 검색 체크박스 꺼짐 | PASS |
| U-06 | "김치찌게" | "혹시 김치찌개를 말씀하신 건가요?" → "네" 선택 시 DB 김치찌개, 웹 검색 0회 | PASS |
| U-05 | "간장 만드는 법" | DB 레시피 "간장"(메주콩·소금·물…) 1건, 간장게장 없음 | PASS |
| U-07 | "주식으로 먹을 닭고기 요리 추천해줘" | 차단 없이 닭강정·삼계탕·닭날개튀김 추천 | PASS |
| 전체 흐름 | 닭날개튀김 2인분 | 계획 READY → Cooking 입력이 "메뉴 인식 탭 계획"으로 자동 선택(U-01) → 15/15 완료 | PASS |
| 가전 | 인덕션 튀김 단계 | 설정 승인 전 진행 불가, Mock 전송 확인 후 시작, "기기 실제 시작 확인" 전 완료 불가, Mock 종료 상태 후 완료. 실제 기기 제어 없음 | PASS |
| 안전 | 닭 | 손 씻기·칼도마 세척 단계, 최종 속익음 직접 확인(사진만으로 판정 금지 문구) | PASS |
| E05 / U-16 | "시저 샐러드" 3인분 | DB 없음 → 웹 검색 허용 후 네이버 블로그 레시피 FOUND(출처·수집 시각 표시, DB 저장 안 함) → 계획 READY(ALLOWED_WITH_CONDITIONS), 기준 인분 미기재로 원문 분량 유지 안내 | PASS. 과거 not_ready 원인은 증거 폴더가 없어 미확정 |
| 결함 | 닭날개튀김 계획 | "그대로 두기 30분" + "닭고기 재우기 30분" 중복 | FAIL → #247 수정 |

관찰(수정하지 않음):
- 웹 레시피 계획 도구 목록에 "원문에 적힌 도구"가 보입니다. 모델이 도구를 못 정한 단계의 의도된 대체값(`recovery.FALLBACK_TOOL`, "제한된 단계"로 표시)입니다. 발표 화면에서 어색하면 발표 이후 문구 개선.
- 인덕션 튀김처럼 사용자가 "바삭해질 때까지" 판단하는 단계도 가전 종료 상태가 있어야 완료됩니다. 안전 쪽 설계이며 Mock에서는 종료 상태 버튼으로 진행됩니다.

## 4. 조건부 항목

| ID | 결과 |
|---|---|
| U-08 카레 후순위 | 원인 확인(REAL DB 읽기 전용): 원본이 카레라이스 주재료를 "카레·밥"으로 표기 → 감자·양파 입력은 주재료 미사용 후보로 맨 뒤(9~10위). 평가셋이 없어 변경 없음. `agent-handover-v2/U-08_U-10_recommendation_findings.md` |
| U-09 자연어 추천 | 대표 문장 1건 적절. "단백질 데이" 원문 없음 → NOT_RUN |
| U-10 생강·마늘 | 쌀국수 원본이 생강·팔각 등 9개를 주재료로 표기 → 생강 입력에 통과. 마늘/통마늘은 서로 다른 정규화 키. 변경 없음 |
| U-14 그릇 1개 | OFFLINE: 그릇 미확인·1개 = 순차 완료, 2개 = 충돌 없는 작업만 병행, 3개 = 질문 없음. 모두 READY, "조리 불가" 안내 없음 → PASS |
| U-15 내부 오류 화면 | NOT_RUN (시간 우선순위) |

## 5. 회귀

| 기준 | 환경 | 결과 |
|---|---|---|
| e9a5fb2 (시작 기준) | Docker, `--network none` | 1516 passed, 17 skipped, 3 xfailed |
| 9795747 (최종 main) | Docker, `--network none` | **1555 passed, 17 skipped, 3 xfailed, 0 failed** (ruff E9·F63·F7·F82 통과, 로컬) |
| 각 PR | Windows venv, 외부 호출 0 | #246 1548 / #247 1554 / #249 1555 / #250 1555 / #251 1558 / #252 1559 / #253 **1562 passed** (skip 18, xfail 3, 0 failed) |

skip은 모두 로컬 PostgreSQL 필요 테스트입니다. Required CI는 Agent 테스트를 돌리지 않습니다(STEP 6 §1.3).

## 6. BLOCKED / 사람 확인

| 항목 | 필요한 것 |
|---|---|
| E03 화면 조리 완료 | RDS 터널(25432) 재연결. 계획 READY까지는 완료 |
| S06·S08·S09·S18·S19 번호 매핑 | 인수인계 보고서 S01~S20 원문 |
| U-27 평가셋 18·20번, U-28·U-29 S01~S20 | 인수인계 보고서 원문·공식 평가셋 |
| U-30 사람 직접 확인 | 아래 체크리스트 |

### 사람 직접 확인 체크리스트 (약 40분)
1. `backend` 폴더에서 `.venv\Scripts\python.exe playground\launch.py --port 18509 --vision-model gpt-4.1-mini` 실행, RDS 터널 켜기.
2. "김치찌게" 입력 → 확인 질문이 뜨고 "네"를 누르면 김치찌개가 나오는지.
3. "간장 만드는 법" → 간장게장이 아닌 간장 레시피인지.
4. 식재료 사진 1장 → 인식된 재료 확인 → 추천 → 메뉴 1개 → 계획에 "보유/준비 필요"가 맞는지.
5. Cooking 탭 → 입력이 "메뉴 인식 탭 계획"인지, 끝까지 진행되는지(가전 승인 → 시작 확인 → 종료).
6. 조리 사진 1장 → 결과가 이해되는지, 재촬영 요청이 최대 2회인지.
7. 영상 링크 1개 → 메뉴·재료 인식 → 계획.
8. 각 항목을 PASS/FAIL과 한 줄 메모로 남기기.

## 7. 인계

- Backend·Flutter·배포 작업: `docs/agent/OneShotOneCook_STEP6_Integration_Handover.md`.

## 8. 실사진·영상 검증 (2026-12-16 밤, REAL)

자료와 출처: `agent-handover-v2/test-media/` (`SOURCES.md`, `mapping.tsv`). 사진은 모두 테스트 자료이며 저장소에 올리지 않았습니다. Vision 입력 파일 이름은 중립 이름(r01…, c01…)이고, 정답은 프롬프트에 넣지 않았습니다.

### 8.1 Recognition Vision (gpt-4.1-mini, 28장)

| 구분 | 결과 |
|---|---|
| 흐림 변형 7장 | 재료·완성 음식 모두 재촬영(BLUR) |
| 마늘 / 양파·마늘 / 채소 손질 | [마늘] / [양파, 마늘] (실행마다 샬롯·적양파가 추가로 나오기도 함, "추가 확인 필요"로 표시) / [단호박, 브로콜리, 병아리콩] |
| 카레라이스 2장 | 카레라이스 3/3 |
| 비프 스튜(밥 없음) | **결함**: 카레라이스 3/3 → [#249](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/249) 이후 스튜 3/3, 카레라이스 사진은 그대로 카레라이스 |
| 60% 가림 | 수정 전 재촬영(사유 코드 BLUR·GLARE로 부정확), 수정 후 2장은 보이는 부분으로 이름을 냄(카레라이스, 스튜). 다음 단계에서 DB 조회와 사용자 선택을 거침 |
| 잘림 | 비프 스튜 잘림 → 비프 스튜, 요시노야 잘림 → 불고기덮밥(밥 위 고기만 보임), 채소 손질 잘림 → 재료 아님 |

### 8.2 Cooking Vision E06 (gpt-4.1-mini, 가라아게 계획, OFFLINE 계획 + REAL Vision)

계획은 스냅샷 레시피와 스크립트 LLM으로 만든 가라아게 계획(t1–t11)입니다. 사진 확인은 `COOKING_GENERIC_PHOTO=1`(local·test 전용) 일반 사진 경로입니다. 결과: `test-media/e06_cooking_vision_results.json`, `e06b_cooking_vision_results.json`.

| 단계 | 사진 | 코드 판정 | 안내 |
|---|---|---|---|
| 달걀 풀기(t6) | 튀김옷 입힌 생닭 | RETAKE | "다른 음식으로 보입니다" |
| 튀김옷 입히기(t9) | 튀기기 전 | EXPECTED | 겉모습 비슷, 속익음·안전은 직접 확인 |
| 튀기기(t10) | 흐림 | RETAKE | 초점 맞춰 다시 |
| 튀기기 | 60% 가림 | EXPECTED | 보이는 부분 기준 |
| 튀기기 | 1차 튀김(중간 상태) | EXPECTED | 겉모습 참고만, 속익음 확정 안 함 |
| 튀기기 | 2차 튀김 | UNCERTAIN | 사진만으로 판단 어려움, 직접 비교 |
| 튀기기 | 완성 | EXPECTED | 속익음·안전 직접 확인 |
| 튀기기 | 튀기기 전 사진 | UNCERTAIN | NOT_YET이 아닌 판단 보류 |
| 튀기기 | 흐림 3회 연속 | RETAKE, RETAKE, 3회째 UNCERTAIN | "연속 3회 어려워 더 찍지 않아도 돼요" (첫 촬영 + 재촬영 2회) |

- 모든 안내에 "내부 익힘·온도·식품 안전은 직접 확인", "단계 완료도 사용자가 직접 확인" 문구가 붙습니다. 사진으로 단계를 완료하지 않습니다(사진 후 완료 요청은 CONFIRMATION_REQUIRED로 거절).
- SPEC-004: 사진 확인 8+5회 모두 다른 작업의 상태·revision·시작 시각이 바뀌지 않았습니다(`changed_tasks: []`). 재우기 타이머 t5가 도는 동안 t6에 사진을 보내도 t5의 started_at·revision이 그대로였습니다.
- 한계: 1차 튀김을 "중간 상태"로 구분하지 못하고 EXPECTED로 봅니다. 일반 사진 경로의 판정 값이 NOT_YET/EXPECTED/OVERCOOKING_SIGNS 세 가지라 "1차 완료, 2차 남음"을 표현할 항목이 없습니다. 안내는 참고용이고 완료는 사용자가 정하므로 안전 문제는 아니지만, 발표 시 설명이 필요합니다.
- Streamlit LIVE 계획(양파전, 하차푸리)에서는 단계에 `optional_vision`이 없어 "사진 확인 기준이 없습니다"로 표시됩니다. 화면에서 실사진을 보내는 시연은 가라아게처럼 사진 기준이 있는 계획에서만 됩니다.

### 8.3 영상 (YouTube API 길이 확인 → Gemini gemini-3.5-flash-lite)

| 영상 | 길이 | 결과 |
|---|---|---|
| 김장김치 | 40분 53초 | Gemini 호출 전 길이 차단(DURATION), 화면 안내 확인 |
| Anna Olson 하차푸리 | 20분 24초 | 장시간 분석 성공(약 30~40초). 메뉴명 카차푸리/하차푸리 |
| Helen Rennie 하차푸리 | 10분 42초 | 수정 전 "치즈빵" → [#250](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/250) 이후 "아자룰리 하차푸리" |
| Just One Cookbook 치킨 카레 | 9분 10초 | 일본식 치킨 카레/치킨 카레 |

- RDS 읽기 전용 확인: 하차푸리·카차푸리·하차뿌리·치즈빵·khachapuri가 recipes 제목, dishes 이름·별칭에 없음.

### 8.4 전체 흐름

| ID | 흐름 | 결과 |
|---|---|---|
| E04 | 20분 영상 → "카차푸리"(+다른 표기 "하차푸리") → DB 없음 → 웹 검색 허용 → "카차푸리" 결과 없음 → "하차푸리"로 네이버 블로그 레시피 FOUND(검증 통과, DB 저장 안 함) → 2인분 계획 READY(ALLOWED_WITH_CONDITIONS) → Cooking 17/17 finished | PASS (수정 [#252](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/252) 후) |
| E03 | 양파·마늘 사진 → 재료 확정 → 추천(마늘장아찌·양파전·양파쌈파이·골뱅이무침) → 양파전 → 계획 | 수정 전 BLOCKED(RAW_FOOD_WITHOUT_HEAT) → [#251](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/251) 이후 READY 3/3(재실행) + 화면 READY. Cooking 완료는 RDS 터널 재연결 후 진행 |
| E06 | 조리 사진 → Vision → 코드 판정 → 재촬영/보정 → 해당 작업만 → 계속 | 8.2 참고 |

### 8.5 이번에 고친 결함

| PR | 결함 |
|---|---|
| #249 | 밥 없는 비프 스튜를 카레라이스로 인식 |
| #250 | 하차푸리 영상을 "치즈빵"으로 일반화 |
| #251 | 지지다·부치다(전·지단·부침개)를 가열로 못 봐서 생고기 레시피 계획이 BLOCKED |
| #252 | 같은 요리의 다른 한글 표기(카차푸리/하차푸리) 때문에 웹 레시피를 못 찾음 |
| #253 | 계획 화면에서 "12~15분"이 "1215분"으로 보임(마크다운 취소선) |

관찰(수정하지 않음): 양파전 계획 단계 제목 "홍고추 옷 입히기"가 실제 내용(홍고추 썰기)과 다름. 하차푸리 계획에서 "손반죽"이 앞 단계를 기다리지 않는 의존 관계로 표시됨(Cooking에서는 순서대로 진행됨).

S06·S08·S09·S18·S19: 원문 정의(인수인계 보고서 S01~S20)가 이 PC에 없어 번호로 매핑하지 못했습니다. 위 E03·E04·E06 결과로 대신합니다.
