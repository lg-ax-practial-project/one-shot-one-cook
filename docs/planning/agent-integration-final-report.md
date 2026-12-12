# 원샷원쿡 Agent 최종 통합 보고서 (TASK 0~7)

작성 2026-12-12 22:40 KST, 안지성(Agent 총괄)·Claude. 확인된 사실과 판단을 구분했다. 이번에 실행하지 않은 값은 NOT_MEASURED, 지난 보고서의 값은 "기존"으로 표시한다.

## 1. 전체 개발 현황 요약

| 항목 | 결과 |
|---|---|
| 통합 브랜치 | `claude/project-thread-l171q8` (push 완료, PR 미생성) — HEAD `2a958f9(코드 기준) + 문서 커밋` |
| 통합 방식 | C안: 김민 `dev/min-backend-integration`(`d09c731`)을 기반으로 최신 main(`c7ab52e`)과 PR #153을 병합, Agent 범위 수정 3건 추가 |
| 포함된 성과 | #145 기반(평가 도구) + Planning 스택 #146~#152 + Agent 보완(`claude/project-thread-7g93z5`) + Cooking #155 + Backend #156 + #153 |
| 제외(별도 PR 유지) | #154 PostgreSQL 전환 경로 — Draft이고 dev DB 전환 일정이 미정. 통합본 위에 병합해 충돌 0·테스트 통과만 확인(로컬 `verify/l171q8-with-154`) |
| 충돌 | 4개 파일(평가 도구 3, 인분 테스트 1) — 모두 양쪽 성과 보존 |
| 최종 테스트 | `agent/tests tests` **1,073 passed · 0 failed · 1 skipped · 3 xfailed** (실패 0) |
| 실제 API·공유 DB | 실제 LLM·유료 API 호출 0건, 공유 DB 쓰기 0건 |
| PR 생성 가능 여부 | 가능(사용자 승인 대기). 권장: main 대상 단일 통합 PR |
| Auto-merge | **아직 불가** — 코드 오너 리뷰, 최신 main CI, 사용자·팀 승인, Frontend 별도 진행이 남음(18절) |

## 2. 최신 main 및 대상 브랜치

| 대상 | SHA | 상태 | 통합본 포함 |
|---|---|---|---|
| origin/main | `c7ab52e` (#145 squash) | — | 포함(병합) |
| Planning 스택 끝 #152 | `77cf1ec` | OPEN, Ready | 포함(조상) |
| Agent 보완 `claude/project-thread-7g93z5` | `502ba92` | push, PR 없음 | 포함(조상) |
| Cooking #155 `dev/buyong-cooking-doneness` | `31d3be9` | OPEN, **Draft**, base=7g93z5 | 포함(조상) |
| Backend #156 `dev/min-backend-integration` | `d09c731` | OPEN, Ready, base=#155 브랜치 | 포함(기반) |
| #153 `dev/min-catalog-servings-recovery` | `81254ab` | OPEN, Ready, base=main, CI 통과 | 포함(병합) |
| #154 `dev/min-postgres-records` | `de41bb8` | OPEN, Draft, base=main, CI 통과 | **미포함**(호환만 확인) |

- 사실: `8c7336a`(#145 원 브랜치)와 `c7ab52e`(main의 squash)는 트리가 같다. squash로 커밋 ID만 다르다.
- 사실: 김민 브랜치는 #146~#152 7개 커밋, Agent 보완 5개 커밋, #155 커밋을 모두 조상으로 가진다(`git merge-base --is-ancestor`로 확인).
- 사실: main 규칙(ruleset `protect-main`)은 squash 병합만 허용, `ci-pass` 필수, 코드 오너 리뷰 필수, merge queue 사용. auto-merge 워크플로(`auto-merge.yml`)는 **main 대상이고 Draft가 아닌 PR이 열리거나 Ready로 바뀌면 자동으로 squash auto-merge를 켠다** → 통합 PR은 반드시 Draft로 연다.

## 3. 팀원별 회신 및 실제 반영 상태

| 담당 | 회신 | 코드에서 확인한 것 | 판정 |
|---|---|---|---|
| 김민(Backend) | G2 동의, title·ingredients 전달, label 유지, 예전 세션 null·[], allow_external 기본 False, OpenAPI, 1,046 통과, PR 미생성 | `Task`·`StepIngredient`(title 1~30자, ingredients ≤30, amount_text 키 필수), `prepare()`가 같은 task_id로 전달, `MenuPlanRequest.allow_external = Field(default=False, strict=True)`, `openapi.json` 갱신, 익힘 확인 흐름 테스트. **PR은 #156으로 생성돼 있음**(회신 이후 생성, base=#155 브랜치) | 반영 확인. 회신의 "PR 미생성"은 현재 사실과 다름 |
| 김민 | #153·#154와 평가 파일·인분 테스트 충돌 | main 병합 시 평가 도구 3파일 add/add, #153 병합 시 `test_autogen.py` 1건. #154는 충돌 없음 | 해결(11절) |
| 한부용(Cooking) | D-002 완료, #155 Draft, Agent 브랜치 main PR 요청, 해산물 공통 최저치 결함 | `GENERATED_CODES`에 `DONENESS_CONFIRMED`, 사용자 확인 필수·측정 없음·참고 기준 ≥ 공통 최저치 검사, 측정·확인 혼합 거부, 기존 `CORE_TEMPERATURE` 계획 호환 | 반영 확인. 해산물 결함은 8절 |
| 김아현(Frontend) | G2 동의, 표시 규칙 6개, 예시 요청, 브랜치·PR 없음 | 원격 브랜치·PR 없음(12/12 확인) | 표시 규칙 v1.1 반영, 실제 응답 예시 전달. 화면 구현 대기 |

## 4. Recognition Graph 구현 현황

| 항목 | 상태 | 근거 |
|---|---|---|
| allow_external 기본 False | 완료(Agent·Backend 모두) | Agent `run_menu_request`·`resolve_menu_source` 기본 False(`d1dbc4e`), Backend `MenuPlanRequest` strict False(#156) |
| 명시적 True만 외부 검색 | 완료 | `test_identified_dish_photo_without_db_menu_falls_back_to_web` 등 |
| DB 우선 검색 | 유지 | `test_db_identical_menu_never_searches_the_web` |
| 알레르기·제외 조건 | 유지 | 제외 조건이 DB 후보를 지운 경우 웹 자동 조회 안 함(`menu_flow.py`) |
| 최초 촬영 1회 + 재촬영 2회 | 유지(코드 변경 없음) | `retake_limit()=3`은 시도 횟수. Audit `0b359d3`에서 "변경 불필요"로 정정됨 |
| 후보별 레시피 버전 | **이번에 수정** | `resolve_menu_source.db_candidates`에 version이 없어 Backend가 첫 후보 버전을 다른 후보에 붙일 수 있었음(한부용 리뷰). `575b153` |
| 글·사진 인식 결과의 메뉴 판정 | Backend 연동 완료(#156) | `TextRecognitionResult`·`MenuResult`에 `decision`·`menu`·`decision_reason` |

## 5. Planning Graph 구현 현황 (기존 성과 보존)

| 기능 | 출처 | 보존 확인 |
|---|---|---|
| 입력 Context·출처 관리 | #146 | 테스트 통과 |
| 계획 실행 판정·부분 복구 | #147 | 테스트 통과. READY/LIMITED/BLOCKED 정책 변경 없음 |
| 인분·분량 계산 | #148 + #153 | 통과. #153 고정 분량 규칙(FIXED_SERVINGS)과 KEEP_ORIGINAL 규칙 모두 유지 |
| 온도계 → 사용자 익힘 확인 | #149 → D-001·D-002(`63d215b`) | 측정 요구 제거, 참고 기준만 유지 |
| 가전 설정안 | #150 | 통과 |
| 참고 영상 | #151 | 통과 |
| 재생 평가·단계 전용 위험 재료 | #152 | 통과 |
| G2 카드 생산 | `485b753` + `0fa39cc` | 통과 |
| 기존 세션 호환(plan_hash) | `485b753` | 키 없는 예전 계획 지문 불변 테스트 통과 |

이번 통합에서 Planning 수정 2건:
1. `5737684` #153 복구 레시피의 원본 인분 근거 인식 — DB 조사 P1. 복구 스크립트가 "4인분"을 `source.servings_evidence.servings_text`(중첩)에 두는데 `servings._texts`는 최상위 문자열만 읽어 복구 레시피도 KEEP_ORIGINAL이 됐다. `servings_source='원본'`일 때 그 값만 추가로 읽는다.
2. `0fa39cc` 분할 투입 표시 충돌(아래 7절).

## 6. Cooking Graph 구현 현황

| 항목 | 상태 |
|---|---|
| DONENESS_CONFIRMED 수용(#155) | 완료, 테스트 통과 |
| SAFETY_REQUIRED 유지 | 확인 — 실제 세션에서 안전 단계는 `SAFETY_CONFIRMATION` 요구, 확인 없으면 422 `SAFETY_CONFIRMATION_REQUIRED` |
| 안전 요구가 지워진 변조 계획 | 거부(`plan_failed`, `start_allowed=false`) |
| 측정 기반 예전 세션 | 계속 측정 요구(`test_older_measured_plan_still_requires_the_measurement`) |
| 신규 필드 수신 | 같은 `CookingTask` 모델, 음성·진행은 instruction·task_type·depends_on 그대로 |

## 7. G2 최종 계약 및 실제 세션 응답

- 계약: `docs/contracts/planning-step-card-contract.md` **v1.1**. 필드 스키마는 v1과 같다(필드 계약 변경 아님) → 데이터 안의 `card.contract` 표식은 `planning-step-card/v1` 그대로.
- v1.1 변경: ① 화면 표시 규칙(김아현 회신) ② 분할 투입 첫 단계 `amount_text=null`(Planning 동작 보정) ③ 세션 응답 위치를 김민 구현 기준으로 확정 ④ "담기 단계는 []" 문구를 실제 동작(코드 추가 작업만 [])에 맞춤.
- 실제 응답: `docs/contracts/examples/g2-session-response-examples.json`(예시 5종 + 조리 완료·이력), `g2-session-full-actual.json`. Backend 테스트 경로로 **실제 실행해 저장**했다. 값은 테스트 레시피라 품질 예시가 아니다.

| 검증 항목 | 결과 |
|---|---|
| 검수 레시피 경로 | `test_curated_cards_follow_quantity_templates` 통과 |
| 자동 생성 경로·제목 검증 | 통과(제목 실패 시 null, 판정 불변) |
| 인분 환산 | 통과(`2개 × 2/4 → 1개`) |
| 분량 누락 | null, "원문량 미기재" 값 금지 |
| 분할 투입 | 원문 단계 분량 우선. **충돌 발견·수정**: 원문 인용 없는 첫 단계에 전체 분량을 표시하면 뒤 단계 분할 분량과 합계가 원문보다 커졌다 → 그런 재료는 첫 단계 null(`SPLIT_IN_SOURCE`) |
| 동일 재료 재사용 | null |
| 기존 세션·plan_hash | 키 없는 예전 계획 → 세션 title null·ingredients [] , 지문 불변 |
| Backend 전달·OpenAPI | 통과, `openapi.json` 갱신(#156) |
| 음성·Cooking 진행 | label(=instruction) 불변, 실제 진행 9단계 완료 |

## 8. D-001·D-002 연동 결과

| 검증 | 결과 | 근거 |
|---|---|---|
| 필수 중심온도 측정 제거 | 확인 | 실제 진행에서 `MEASUREMENT` 요구 0건 |
| 사용자 익힘 확인 유지 | 확인 | 안전 단계 `code=DONENESS_CONFIRMED`, `requires=SAFETY_CONFIRMATION` |
| 확인 없이 완료 불가 | 확인 | 422 `SAFETY_CONFIRMATION_REQUIRED` |
| 변조 계획 거부 | 확인 | `test_core_step_without_its_doneness_rule_cannot_start` |
| 측정 기반 예전 세션 | 확인 | 측정 계속 요구 |
| 사진·외관·시간만으로 확정 금지 | 유지 | 안내 문구 "사진이나 겉색만으로 익었다고 판단하지 마세요", 사진 이벤트는 Agent 세션에서 거부 |
| G3 최소 시간 | **구현 안 함**(미확정) | — |

### 식재료별 참고 기준 검사(한부용 보고) — 위험도 평가

- 사실: Cooking `generated_policy`는 참고 기준을 고기 75℃·해산물 85℃ 중 **공통 최저치 75℃**로만 검사한다(main에도 있던 기존 동작). 임시 검사로 해산물 안전 단계의 참고 기준이 75℃여도 Cooking이 통과시키고, 70℃는 거부함을 확인했다(테스트 파일은 커밋하지 않음).
- 사실: Planning은 재료별 규칙(`risk_rule`)으로 해산물 85℃를 넣고, 85℃ 미만이면 `SAFETY_CONFIRMATION_MISSING`으로 계획을 거부한다(`test_step_only_seafood_gets_the_core_temperature_gate`).
- 영향 범위: Planning 출력이 생성 뒤에 변조·손상된 경우에만 해당하는 **2차 방어선의 공백**이다. 정상 경로의 해산물 계획은 85℃ 참고 기준과 사용자 확인을 그대로 가진다. D-002에서 참고 기준은 측정 요구가 아니라 안내용이며, 사용자 익힘 확인은 어느 경우에도 생략되지 않는다.
- 판단: 위험도 낮음, 해산물 계획의 실행 허용을 막을 사유는 아님 → 병합 보류 대상 아님. **담당자 협의 사항**: 한부용이 Cooking 검사에 재료별 기준(`risk_rule`)을 쓰도록 보강(별도 PR 권장). 안전 검증은 완화하지 않았다.

## 9. 남은 쟁점 (G3·G5·G12·G16 등)

| 번호 | 상태 | 담당 |
|---|---|---|
| G3 최소 시간 값 | 미확정, 구현 안 함 | 팀장 확정 → 안지성 |
| G5 외부 검색 기본값 | 완료(Agent·Backend False) | — |
| G8 PostgreSQL 단일화(D-010) | #154 별도 PR, dev 전환 일정 미정 | 김민·한부용 |
| G12 | 신규 구현 금지(지시) | — |
| G15 재촬영 | 변경 불필요로 정리 | — |
| G16 검수 시연 계획 | 실행 허용 확대 안 함 | 안지성 |
| G2 "사용량: …" 화면 중복 | 김아현 확인 대기 | 김아현 |
| 사진 인식 여러 후보 버전 | Agent 쪽 수정(`575b153`), Backend 여러 후보 실제 검증은 김민 예정 | 김민 |

## 10. 기존 Planning PR 스택 처리

| PR | 목적 | 현재 상태 | 통합 포함 | 남은 변경 | 권장 처리 | 이유 |
|---|---|---|---|---|---|---|
| #145 | Baseline 평가 도구 | MERGED(`c7ab52e`) | 포함 | 없음 | — | squash 트리 동일 |
| #146 | 입력 Context | OPEN | 포함 | 없음 | 통합 병합 후 종료 권장 | 내용 전부 통합 PR에 포함, 개별 병합 시 squash 중복 |
| #147 | 실행 판정·부분 복구 | OPEN(base #146) | 포함 | 없음 | 통합 병합 후 종료 권장 | 같음 |
| #148 | 기준 인분·분량 | OPEN(base #147) | 포함 | 없음 | 통합 병합 후 종료 권장 | 같음 |
| #149 | 온도계 확인 | OPEN(base #148) | 포함(D-002로 대체됨) | 없음 | 통합 병합 후 종료 권장 | 측정 방식은 D-001로 폐기, 통합본은 사용자 확인으로 대체 |
| #150 | 가전 설정안 | OPEN(base #149) | 포함 | 없음 | 통합 병합 후 종료 권장 | 같음 |
| #151 | 참고 영상 | OPEN(base #150) | 포함 | 없음 | 통합 병합 후 종료 권장 | 같음 |
| #152 | 재생 평가 수정·1차 보고 | OPEN(base #151) | 포함 | 없음 | 통합 병합 후 종료 권장 | 같음 |
| #153 | 인분 복구·카레 중복 정리 | OPEN, CI 통과 | 포함 | 없음 | 선행 병합 가능 또는 통합 PR에 포함(중복 반영 방지 필요) | 단독 병합돼도 통합 PR은 같은 변경이라 충돌 없이 줄어듦. 코드 오너 리뷰 필요 |
| #154 | PostgreSQL 전환 경로 | OPEN, Draft, CI 통과 | 미포함 | 전체 | 기존 PR 유지(담당자 확인 필요) | Draft, 기본값 sqlite라 동작 영향 없음, 통합본 위 병합 시 충돌 0·테스트 통과. dev 전환 일정 결정 후 |
| #155 | Cooking 익힘 확인 | OPEN, Draft(base 7g93z5) | 포함 | 없음 | 통합 병합 후 종료 권장(담당자 동의) | 통합 PR이 main 대상 Agent PR 역할을 함(한부용 요청 충족) |
| #156 | Backend 익힘·카드·메뉴 판정 | OPEN(base #155 브랜치), auto-merge 없음 | 포함(기반) | 없음 | 통합 병합 후 종료 권장(담당자 동의) | 같음. auto-merge 워크플로는 main 대상 PR에만 동작 |

## 11. 충돌 해결 결과

| 충돌 파일 | 관련 PR | 충돌 원인 | 반영한 내용 | 보존한 기능 | 테스트 결과 |
|---|---|---|---|---|---|
| `backend/agent/planning/evaluation/runner.py` | #145(main squash) ↔ #152 | 같은 파일을 양쪽에서 add(add/add). main본 = `8c7336a`본과 동일 | 통합 브랜치(후속 수정본) 유지 | #145 기반 전부 + #152 평가 지표 확장 | 통과 |
| `…/evaluation/recorder.py` | 같음 | 같음 | 같음 | 같음 | 통과 |
| `…/evaluation/data/cases.json` | 같음 | 같음 | 같음 | 같음 | 통과 |
| `backend/agent/tests/test_autogen.py` | #153 ↔ #148 | 같은 자리에 #153은 고정 분량 테스트 추가·기존 테스트 이름 변경, #148은 KEEP_ORIGINAL 테스트로 교체 | #153 `test_fixed_recipe_cannot_be_scaled_by_overriding_its_servings` 추가 + #148 `test_unknown_servings_keeps_original_quantities_without_claiming_scaling` 유지 | 고정 분량 규칙 + 기준 인분 KEEP_ORIGINAL | 통과 |
| (충돌 아님) #153 복구 레시피 인분 근거 | #153 ↔ #148 | 중첩 근거를 읽지 못함(DB 조사 P1) | `5737684` | 복구 레시피 VERIFIED 인정 | 통과 |

- 다른 담당자 영역에서 의미·정책이 바뀌는 충돌은 없었다.

## 12. 전체 테스트 결과 (이번 실행, Docker `oneshot-test`, `--network none`)

| 범위 | 명령 대상 | 결과 |
|---|---|---|
| 전체 Agent·Backend 회귀 | `agent/tests tests` (코드 기준 최종 HEAD `2a958f9`) | **1,073 passed · 0 failed · 1 skipped · 3 xfailed** |
| Planning | `agent/tests -k planning·autogen·quantity·servings·…` | 388 passed |
| Recognition | `agent/tests -k recognition·menu·retake·dish·…` | 357 passed, 1 skipped |
| Cooking | `agent/tests -k cooking` | 259 passed, 3 xfailed(기존 의도된 xfail) |
| Backend | `tests` | 97 passed |
| G2 카드 계약 | `test_planning_step_cards.py` + 세션 카드 테스트 | 26 passed |
| D-001·D-002 안전 확인 | thermometer·cooking_generated_policy·agent_cooking | 42 passed |
| 인분·분량 | servings·quantity·restore_mf_servings·autogen | 87 passed |
| 기존 세션 호환 | 카드 테스트의 plan_hash·예전 세션 + 실제 응답 추출 | 통과 |
| CI 계약 단계 | `tests/test_contract.py` | 53 passed |
| CI 정적 검사 | `ruff check --select E9,F63,F7,F82` | All checks passed |
| #154 포함 검증본 | `verify/l171q8-with-154` `2c55c77` 전체 | 1,075 passed · 0 failed · 3 skipped(PostgreSQL 실DB 테스트 2건은 DB URL 없어 건너뜀) · 3 xfailed |
| 해산물 기준 확인(임시, 미커밋) | 8절 | 1 passed |

- 영역별 행은 키워드로 고른 부분집합이라 서로 겹친다. 합계는 전체 행 기준.
- Flutter 테스트: 이번 미실행. #153의 Flutter 변경은 #153 PR CI `frontend-test` 통과(기존). 통합본에 그 밖의 Frontend 변경은 없다.

비교 기준(기존 보고): Agent 보완 1,031 passed·8 failed, 김민 1,046 passed, 한부용 1,044 passed·1 failed. 테스트 통과 수는 AI 정확도가 아니다. 실제 LLM 제목·분량 품질: NOT_MEASURED.

## 13. 기존 개발 성과 보존 여부

- 스택 #146~#152 커밋 12개, Agent 보완 5개, #155·#156, #153 2개 커밋이 모두 통합 브랜치의 조상이다. rebase·강제 push·브랜치 삭제 없음.
- 충돌 해결에서 한쪽 파일을 통째로 버린 곳: 평가 도구 3파일의 main본 — main본은 통합 브랜치가 이미 가진 `8c7336a`와 같은 내용이라 잃은 것이 없다.

## 14. 실제 서비스 연동 상태

| 흐름 | 상태 |
|---|---|
| 메뉴 인식(글·사진) → 판정 | Backend 테스트 경로(가짜 provider) 통과. 실제 OpenAI 확인은 김민 보고(이번 미실행) |
| Planning → 세션 생성 → 조리 카드 반환 | 실제 실행(TestClient, 가짜 LLM) — 통과 |
| Cooking 시작 → 단계 진행 → 안전 확인 → 완료 → 저장 → 이력 | 실제 실행 — 9단계 완료, 저장 201, 이력 1건 |
| Flutter 화면 | **미완료**(Frontend 미구현) |
| dev 서버 | 미확인. Audit 기준 dev는 `fixture_agent`이고 TEXT·VIDEO·MENU_PLANNING 플래그가 꺼져 있음 |

## 15. 병행 조리 기능

- 기존 기반(`parallel_safe`, 자원 용량, 스케줄러) 테스트(`test_scheduler.py`, `test_phase3.py`)는 통과. 새 병행 알고리즘은 만들지 않았다.
- 실제 세션에서 두 작업을 동시에 진행하는 통합 검증은 하지 않았다 → **병행 조리 완성으로 표현하지 않는다.**

## 16. DB 변경 조사에 따른 추가 수정

| DB 조사 항목 | 조치 |
|---|---|
| P0 | 0건 |
| P1 카레라이스 v1·v2 중복 활성 | #153 `retire_duplicate_curry`(공유 DB 미적용, 실행은 담당자 승인 필요) |
| P1 0003 미적용(역할 라벨 없음) | 코드 수정 불필요, 적재는 승인 대기 |
| P1 #153 적용 시 servings_evidence 미인식 | **수정 완료**(`5737684`) |
| P1 #153 고정 분량 규칙과 인분 판정 정합 | 확인 — 고정 레시피는 인분이 다르면 LIMITED(FIXED_SERVINGS), 같으면 기존 판정. 두 테스트 모두 통과 |
| 서비스 스키마 변경 | 없음. G2 v1 변경 불필요 판단과 일치 |

## 17. 남은 개발 작업과 담당자

| 담당 | 할 일 |
|---|---|
| 김아현 | G2 v1.1 화면 구현(제목·본문·재료·중복), "사용량: …" 본문 숨김 결정, 온도 입력 UI 제거 |
| 김민 | 통합 PR 리뷰(Backend 범위), 여러 후보 버전 실제 검증, #154 전환 일정, `AGENT_MODULE`·플래그 |
| 한부용 | 통합 PR 리뷰(Cooking 범위), 재료별 참고 기준 검사 보강(별도 PR), #155 종료 동의 |
| 안지성 | 통합 PR 생성·리뷰 요청, G3 값 확정 후 반영, Audit agent.md v1.1 커밋, 실제 LLM 제목 품질 평가(승인 필요) |
| 팀장 | 병합 순서·스택 PR 종료 승인 |

## 18. 최종 PR 및 Auto-merge 준비 상태

| 조건 | 상태 |
|---|---|
| Planning·Cooking·Backend 필수 계약 동일 | 충족(같은 `CookingTask`·세션 `Task`, 테스트 통과) |
| G2 반영·소비자 호환 | Backend 충족, Frontend 미구현(하위 호환이라 병합 차단 아님) |
| D-001·D-002 충돌 없음 | 충족 |
| 기존 성과 누락 없음 | 충족(13절) |
| #153·#154 충돌 해결 | 충족(#154는 별도 유지, 호환 확인) |
| 필수 테스트 실패 0 | 충족 |
| 미해결 안전 문제 | 해산물 2차 검사 공백(낮음, 8절) — 병합 차단 아님, 담당자 협의 |
| 최신 main 충돌 없음 | 충족(현재 main `c7ab52e` 기준). #153이 먼저 병합되면 재확인 필요 |
| 필수 CI(`ci-pass`) | **미실행**(PR 미생성) |
| 코드 오너 리뷰 | **미충족** |
| 사용자·팀 병합 승인 | **미충족** |

→ **PR 생성 가능, Auto-merge 불가(현재).** Agent·Backend 병합 조건과 서비스 출시 조건(Flutter 화면 반영)은 분리한다.
