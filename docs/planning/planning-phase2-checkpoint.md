# Planning Graph 2차 개선 체크포인트 (TASK-0)

- 작성: 2026-12-12 (Claude, 클라우드 세션. 개발 저장소는 공개 읽기 clone, 사용자 PC 저장소는 읽기 전용 확인)
- 지시서: "Planning Graph 인수인계 및 2차 개선 개발 지시서(최종)" 2026-12-12

## 1. 기준 브랜치·SHA

| 항목 | 값 |
|---|---|
| 기준 | `origin/main` **6551703** (#158 Agent·Cooking·Backend 최종 통합, squash) |
| 직전 main | c7ab52e (#145 TASK-0 Baseline) |
| 1차(#146~#152) 포함 | **포함**. `claude/planning-p1-task7-eval` 대비 main의 Planning 파일은 추가만 있고 빠진 것 없음(`git diff`로 확인) |
| v0.5(`claude/project-thread-7g93z5`) 포함 | **포함**. G2 카드 생산(`cards.py`), D-001·D-002 측정 요구 제거, 카드 계약 v1.1 |
| #153 기준 인분 복구 | 스크립트 `backend/scripts/restore_mf_servings.py`·Planning 근거 인식(`servings.py` `servings_evidence`) **main 포함** |
| #154 PostgreSQL 저장 계층 | `dev/min-postgres-records` **미병합**(Backend 영역, Planning 영향 없음) |
| 미병합 선행 작업 | Planning 쪽 없음 → 2차는 main에서 분기, stacked 없음 |
| 다른 팀원 브랜치 | `dev/buyong-cooking-doneness`·`dev/min-backend-integration`·`dev/min-catalog-servings-recovery`(모두 #158에 내용 포함), `feat/android-cooking-controls`(Flutter, 미병합). 수정하지 않음 |
| GitHub API | 이 세션에서 GitHub 계정 미연결 → PR 목록 API·push 불가. PR 상태는 커밋 메시지·결정표로 확인 |

## 2. 승인 명세 확인 (Audit `audit/decisions.md`, 5ff2119)

| 항목 | 결정 상태 | Planning 2차 처리 |
|---|---|---|
| G2 카드 | D-006·D-007 반영, 계약 v1.1(`docs/contracts/planning-step-card-contract.md`) | 필드 유지, 분량 일치만 보완 |
| G4 기준 인분 | 원본 우선 + 결측은 사용자 확인 + 출처 기록 | 유지. 근거 검증 강화 |
| G8·D-010 | PostgreSQL 단일화 결정, 실제 전환은 김민·한부용 진행 중 | Planning 영향 없음(읽기 전용 카탈로그) |
| D-001·D-002 | 측정 제거, 사용자 익힘 확인 | main에 반영됨 → 회귀만 |
| G9 | "전체 일정 재계산 삭제, 현재 작업 시간만 보정"(D-009). 초기 예상 시간 출력 제외는 **결정 없음** | 새 시계 기반 일정 추가 안 함, 기존 필드(`parallel_cooking`의 `serial_known_sec` 등) 보존 |
| G3 최소 시간 | 값·적용 작업·기산 이벤트 **미결정**, 구현 금지(D-004·D-009) | `min_elapsed_sec=0` 유지 |
| G12 조리 중 사진·안전 보류 | **미결정** | 범위 밖 |
| G16 조리 시작 | D-006: "미검수 자동 생성 계획은 미리보기". 코드는 자동 생성 계획도 READY면 시작 가능(Audit findings G16과 같은 지적) | 실행 범위 확대 안 함. 새 원문 기반 계획은 미리보기(LIMITED)로만. 불일치는 보고 |
| G10 가전 | S08 승인→Mock 12/14 연동 범위는 김민 담당(D-011) | 승인 화면·Mock 전송 미변경 |
| 영상 우선순위 | 별도 결정 없음, 지시서상 TASK-7 뒤로 이동 가능 | TASK-7 다음 진행 |

## 3. 코드 구조 (운영 경로 = `run_planning` → `autogen.generate`)

| 기능 | 위치 | 상태 |
|---|---|---|
| 레시피 조회 | `nodes.resolve_recipes`, `repository.LiveRecipeRepository`(읽기 전용 트랜잭션) | 운영 |
| 입력 Context·출처 | `context.py`(planning-context/v1) | 운영 |
| LLM 분석 | `autogen.propose` → `llm/provider.ask`. 제안 1회 + 수리 최대 1회(레시피당), 프롬프트 `planning-extraction-3.2` | 운영 |
| 원문 검증 | `autogen.proposal_errors`, `validate_generated` | 운영 |
| 부분 복구 | `recovery.py`(code_fix → 수리 → fallback → RESTRICTED closure) | 운영 |
| 인분 | `servings.py`(VERIFIED/USER_CONFIRMED/KEEP_ORIGINAL), `nodes` FIXED_SERVINGS(#153, 김민) | 운영 |
| 가전 설정 | `appliance/guidance.py`(공식 가이드 2모델: 인덕션 BEF3W-QT, 광파오븐 MLJ39), 화력 CSV는 `appliance_guides/csv-normalized.json`(참고 전용, runtime_use NONE) | 운영 |
| 작업 순서 | `scheduler.py`(DAG·Stage·자원), 단일 레시피는 원문 순서 직렬 체인 | 운영 |
| 다중 메뉴 병행 | `parallel.py`(parallel-cooking/v1, 메뉴 2개일 때만) | **존재** → 보존·회귀 |
| 안전 | `safety_rules.json`, `safety_check.py`(D-002 익힘 확인 게이트) | 운영 |
| 영상 | `video_link.py`(planning-video-link/v1, 비차단) | 운영 |
| 최종 출력 | `nodes.validate_plan`, `assessment.py`, G2 `cards.py` | 운영 |
| 구형 경로 | `customize_recipes`~`build_cooking_plan`(검수 레시피), `structure_recipe`(LLM 구조화, 자동 생성 아님) | 운영 경로 아님(검수 데이터 없음) |
| run_cook_spec3.py | 저장소·사용자 PC 로컬 저장소 모두에 **없음** | 미확인 |

## 4. Cooking 진행 방식 (읽기 전용, TASK-4 선행)

| 질문 | Agent Cooking 엔진(`agent/cooking/engine.py`) | 서비스(Backend `app/services/agent_cooking.py`, Flutter) |
|---|---|---|
| 동시 진행 | 가능. `task_started`는 선행 완료 + `compatible(active+[task])`(사람 1명, PASSIVE·parallel_safe는 사람 미점유) | **한 번에 하나**. `_start_next`는 진행 중 작업이 없을 때만 다음 작업 시작, Flutter는 `current_actions.first` |
| 다음 작업 조건 | 선행 작업 `done` + 자원 비어 있음. 완료는 사용자 확인(`task_completed.user_confirmed`) | 사용자 완료 → 목록 순서상 첫 시작 가능 작업 |
| 카드 순서·의존성 | `depends_on`과 `resource_assignments`로 판정 | 세션 `tasks` 순서(= Planning `cooking_tasks` 순서) |
| 원문 시간 | `duration_sec`(타이머 근거), `timer_elapsed` 이벤트는 완료 아님 | 경과 시간 표시 |
| 대기 작업 추적 | 작업별 `state`·`started_at`·`elapsed_sec` 추적(백그라운드 가능) | 직렬이라 대기 작업이 진행 중이면 다른 작업 시작 안 함 |
| 판정 | **A(동시 활성 작업 지원)** | **직렬(A 미연동)** → 서비스 연동은 계약 변경 요청 필요 |

## 5. 테스트·평가 자료

| 자료 | 상태 |
|---|---|
| 평가셋 | `backend/agent/planning/evaluation/data/`(레시피 스냅샷 15, cases 42, labels `human_reviewed=false`) |
| 응답 기록 | `recordings/baseline-20261211.jsonl`(25), `final-20261211.jsonl`(22), 거절 3 |
| `backend/.local/planning-eval/` | 클라우드 1차 세션 산출물. 저장소·사용자 PC(`backend/.local`, 루트 `.local`) 모두 **없음** |
| DB 조사 보고(db-schema-*.json, db-agent-impact.csv 등) | 저장소·사용자 PC 모두 **없음**. `docs/agent/planning-db-analysis.md`만 있음 |
| 화력 원본 CSV(burner_specs.csv, heat_level_guide.csv) | 원본 없음. 변환본 `csv-normalized.json`만 있음 |
| 공유 DB | 이 세션에서 접근 불가(.env 없음) → 실DB 검증 미완료, PR #153 형식 Fixture로 진행 |

## 6. 2차 Baseline (최신 main, 새 호출 없음)

- 전체 테스트: `pytest agent/tests tests` **1073 passed, 1 skipped, 3 xfailed**
- 재생 주의: 프롬프트 3.2(G2 title 추가)로 스키마 키가 바뀌어 기록 응답의 **정확 일치 재생은 42/42 실패**(REPLAY_MISS). 레시피·호출 종류 기준 loose 재생으로만 측정 가능 → 2차 비교는 loose 재생으로 고정하고 결과에 표시
- loose 재생(1차 최종 응답 22건): READY 42/42, 생성 COMPLETE 16 · RECOVERED 18 · SOURCE_FALLBACK 8, 가열 재현 89/93, 손질 61/61, 단계 전용 재료 73/75, 중심온도 게이트 누락 2/38(D07 달걀), 불필요 게이트 0/6
- loose 재생(Baseline 응답 25건): READY 37/42, FAILED 5(기록 자체 서버 오류·예산), 불필요 차단 3/34

## 7. 중복 대상과 실제 개발 대상

| TASK | 판정 | 실제 개발 |
|---|---|---|
| 1 인분 | 근거 인식·FIXED 규칙 구현됨 | 범위·근사 표현 거부, 근거 출처 유형, 인분 사례 구분, retired 제한, 작업별 분량(`ingredient_amounts`)과 카드·문장 불일치 수정 |
| 2 정제 | 부분 복구 구현됨 | 오류 회귀 고정, 첫 호출 실패 시 원문 기반 미리보기, 재시도 안내, 모델 ID 확인 |
| 3 가전 | 설정안·3구분·지문·STALE 구현됨 | 회귀 검증 중심 |
| 4 병행 | 다중 메뉴만 있음, 단일 레시피는 직렬 | 단일 레시피 내 대기 구간 이벤트 기반 병행, Cooking 연동 요청 |
| 5 영상 | 연결·신선도 구현됨 | 회귀 검증 |
| 6 취향 | 일반 안내 문구만 | 영향 재료·작업 특정 안내(수치 확정 없음) |
| 7 안전 | D-001·D-002 반영됨 | 회귀·지표, 미결 항목 보고 |
| 8 평가 | 러너 있음 | 2차 비교·보고 |
