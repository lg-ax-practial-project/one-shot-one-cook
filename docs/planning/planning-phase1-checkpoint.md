# Planning Graph 1차 보완 개발 체크포인트 (TASK-0~7, 실제 LLM 평가 중단 시점)

> 2026-12-11 재개 후 1차 개발과 성능 검증을 마쳤다. 최종 결과는 `docs/planning/planning-phase1-final-report.md`를 본다. 이 문서는 중단 시점 기록으로 보존한다.

- 작성일: 2026-12-11
- 범위: Planning Graph만 수정(`backend/agent/planning/`, Planning 테스트·평가 도구·계약 문서). Recognition, Cooking, cooking_core, Backend API·Worker, Celery, Redis, Flutter, DB 스키마, 기존 영상 분석, CI/CD는 읽기만 했다.
- 공유 DB: 읽기 전용 트랜잭션으로 레시피 스냅샷 15건만 조회(Baseline 때). 쓰기 0건.
- 최종 코드: `claude/planning-p1-task7-eval`(PR #145~#152 스택의 끝)
- 모델: 실행 환경변수 `PLANNING_LLM_MODEL`, 프롬프트 `planning-extraction-3.1`(변경 없음), 안전 규칙 `cooking-safety/2026-12-11`

## 0. 중단 체크포인트 (2026-12-11 요청 10개 항목)

작업은 중단 상태다. 새 기능 구현, 실제 LLM 호출, PR 병합은 하지 않는다. 미완성 코드는 main에 병합하지 않았다.

### 0-1. TASK-0~6 구현·테스트 결과

| TASK | 내용 | 테스트(전체 backend, Docker·네트워크 없음) |
|---|---|---|
| 0 | 평가 도구·스냅샷 15·라벨 초안·케이스 37, 실제 호출 25회 Baseline | 평가 도구 단위 6건, 전체 통과 |
| 1 | Planning 입력 Context(출처·버전·재료·도구 가용성) | 신규 9건, 전체 974 passed |
| 2 | 실행 판정 분리·부분 복구 | 신규·수정 테스트, 전체 978 passed |
| 3 | 인분 3모드·분량 단일화·분석 재사용 | 신규 파일, 전체 986 passed |
| 4 | 온도계 보유/미보유/미확인, 공식 대체 절차 | 신규 10건, 전체 996 passed, 1 skipped, 3 xfailed |
| 5 | 가전 설정 구분·연결·재검증·전송 조건 | 신규 4건, 전체 1000 passed |
| 6 | 영상 구간 연결(연결만) | 신규 5건, 전체 1005 passed |
| 7(진행분) | 재생 평가 오류 수정 | 신규 3건, 전체 1008 passed, 1 skipped, 3 xfailed |

회귀 통과 수는 정확도가 아니다. 상세는 §2·§5.

### 0-2. PR·브랜치·커밋·선행 관계

PR마다 앞 TASK 브랜치를 base로 쌓았다. 병합은 #146부터 순서대로만 가능하다.

| PR | 상태 | 브랜치 | 최신 커밋 | base(선행) |
|---|---|---|---|---|
| #145 | **MERGED**(main `c7ab52e`) | `claude/planning-p1-task0-baseline` | 8c7336a | main |
| #146 | OPEN | `claude/planning-p1-task1-context` | 51c7b64 | main |
| #147 | OPEN | `claude/planning-p1-task2-assessment` | 3bbe116 | #146 |
| #148 | OPEN | `claude/planning-p1-task3-servings` | c9c03cd | #147 |
| #149 | OPEN | `claude/planning-p1-task4-thermometer` | be0ea89 | #148 |
| #150 | OPEN | `claude/planning-p1-task5-appliance` | c391a38 | #149 |
| #151 | OPEN | `claude/planning-p1-task6-video` | 9d50c8d | #150 |
| #152 | OPEN | `claude/planning-p1-task7-eval` | 이 문서 커밋 | #151 |

모두 MERGEABLE, 담당자 j-wonee 지정과 리뷰 요청을 마쳤다. #152는 중단 요청 직후에 열었다. 새 기능은 없고, 이미 커밋한 TASK-7 수정과 이 문서를 보존하기 위한 PR이다.

### 0-3. TASK-7 진행 상태

| 단계 | 상태 |
|---|---|
| 최종 코드 재생 평가(42건, 유료 0) | 완료 |
| 재생으로 찾은 오류 수정(D08 순환, 어패류 이름, 찌기·데치기, 완료형) | 완료·커밋(69852cf) |
| 새 실제 LLM 평가(라이브 15건) | **1건(D01) 후 중단** |
| 전후 비교 | 재생 기준만 완료(§1). 실제 호출 기준은 NOT_MEASURED |
| 최종 보고 | 이 체크포인트로 대체. 실제 평가 재개 후 갱신 |

### 0-4. 수정 완료 파일 / 미완료

- 완료(모두 커밋·푸시):
  - `backend/agent/planning/`: context.py, recovery.py, assessment.py, servings.py, safety_check.py, safety_alternatives.json, safety_rules.json, video_link.py, appliance/guidance.py, autogen.py, nodes.py, schemas.py, evaluation/*
  - 테스트: test_planning_context/servings/thermometer/appliance_binding/video_link/phase1_fixes/evaluation.py. 기존 test_autogen·test_cooking_generated_policy·test_external_recipe는 의도한 동작 변경에 맞춰 수정
  - 문서: `docs/planning/contracts/` 5건, baseline·dev-task·이 문서
- 미완료(코드 없음): 실제 LLM 평가 결과 반영, Playground 전용 표시(2차 후보), 다른 영역 연동(§6 요청)

### 0-5. 커밋되지 않은 변경

없음. 8개 worktree 모두 `git status` 깨끗함(2026-12-11 확인). 단, Git에서 제외되는 로컬 평가 결과 파일은 0-10의 `.local` 경로에만 있다.

### 0-6. 실행 중인 테스트·프로세스

없음. 실제 LLM 평가 프로세스와 Docker 컨테이너는 종료했다(`docker ps` 결과 없음). 실행용 임시 키 파일(scratchpad `llm.env`)은 삭제했다.

### 0-7. 실제 LLM 호출 횟수·남은 예산

| 구간 | 상한 | 사용 |
|---|---|---|
| TASK-0 Baseline | 30 | 25(성공 18, 실패 7) |
| TASK-7 평가 | 60 | 기록 1 + 미기록 최대 1(중단 때 끊긴 호출, 과금 여부 불명) |
| 영상 등 기타 유료 | - | 0 |
| **TASK-7 남은 예산** | | **58회 이상 59회 이하** |

### 0-8. 확인된 문제·계약 변경 요청

- 문제: §7(모델 응답 시간 vs Backend 45초 제한, 첫 호출 실패 시 계획 없음, 두 메뉴 예산, 달걀 규칙 범위, 라벨 미검토, 안전 규칙 버전 갱신 영향)
- 계약 요청: §6과 `docs/planning/contracts/` 5건(context, assessment, servings, appliance-binding, video-link). 다른 영역 코드는 수정하지 않았다.

### 0-9. 재개 시 가장 먼저 할 일

1. `git fetch` 후 #146~#152 상태 확인. main이 바뀌었으면 #146부터 순서대로 최신 main을 반영하고 전체 테스트를 실행한다.
2. 사용자 승인을 받은 뒤 실제 LLM 평가를 재개한다(§4-1 명령, D01 기록 재사용, 남은 예산 내).
3. 결과로 §1·§4를 채워 최종 보고서로 바꾼다.
4. 병합은 사용자 승인 후 #146부터 순서대로 한다.

### 0-10. 재개에 필요한 파일 경로

저장소 루트는 `C:/Users/admin/Documents/AJS/LG_AX_School/LGAX5팀_오맡기세/one-shot-one-cook`다. TASK별 worktree는 `.worktrees/planning-p1`(task0), `-t1`~`-t7`이다.

| 종류 | 경로 |
|---|---|
| 재구성 지시서 | `docs/planning/planning-phase1-dev-task.md`(main과 모든 TASK 브랜치에 커밋돼 보존). 요청에 적힌 `claude/planning-phase1-dev-task.md`라는 파일은 없으며, 이 파일을 가리키는 것으로 보았다 |
| Phase A 보고서 | `docs/planning/planning-current-status-report.md`, `docs/planning/planning-baseline-test-plan.md` |
| Baseline 보고 | `docs/planning/planning-phase1-baseline.md` |
| 계약 문서 | `docs/planning/contracts/planning-{context,assessment,servings,appliance-binding,video-link}-v1.md` |
| 평가 데이터 | `backend/agent/planning/evaluation/data/`(recipes/ 15건, labels.json, cases.json 42건) |
| LLM 응답 기록 | `.../data/recordings/baseline-20261211.jsonl`(25회), `.../final-20261211.jsonl`(1회) |
| 평가 결과(로컬, Git 제외) | `.worktrees/planning-p1/backend/.local/planning-eval/baseline-*.json·csv`, `.worktrees/planning-p1-t7/backend/.local/planning-eval/final-replay.json·csv` |
| 평가 실행기 | `backend/agent/planning/evaluation/runner.py`(`--mode live|replay`) |

## 1. 핵심 요약

| 항목 | Baseline | 1차 개발 후 | 근거 |
|---|---|---|---|
| Cooking 시작 가능(같은 응답 재생 37건) | 16/37 (43.2%) | **32/37 (86.5%)** | 재생 평가, 남은 5건은 기록된 모델 호출 실패·예산 초과 |
| 불필요 차단(라벨상 조리 가능) | 16/29 (55.2%) | **3/29 (10.3%)** | 같은 재생 |
| BLOCKED | 3 | **0** | D08 순환 수정 |
| 작업 생성 성공 | 26/37 | 32/37 | 같은 재생 |
| 가열 단계 재현율 | 53/55 | 63/65 | 생성 건이 늘어 분모 증가 |
| 중심온도 게이트 누락(생성 건) | 2/23 | 2/27 | 남은 2건은 달걀 요리(규칙 범위 밖) |
| 새 실제 LLM 호출 결과 | 25회(성공 18) | 1회 후 중단(§4) | 실제 호출 |

라벨은 Claude 초안(`human_reviewed=false`)이라 라벨 기반 값은 참고값이다. 회귀 테스트 통과 수는 정확도로 쓰지 않았다.

## 2. TASK별 결과

| TASK | 구현 | 계약 문서 | PR | Agent | Backend 연동 | 서비스 통합 |
|---|---|---|---|---|---|---|
| 0 Baseline | 평가 도구, 스냅샷 15, 라벨 초안, 케이스 37, 실제 호출 25회 기록 | `planning-phase1-baseline.md` | #145 (main 병합) | 완료 | 해당 없음 | 해당 없음 |
| 1 입력 Context | 출처·버전·재료·도구 가용성, 버전 불일치 시 LLM 호출 전 차단 | `planning-context-v1.md` | #146 | 완료 | 미완료 | 미완료 |
| 2 실행 판정 분리·부분 복구 | 생성 완성도·시작 허용·작업별 제약 분리, 코드 우선 수정→부분 수리→원문 대체, 실패 작업과 그 뒤 작업만 제한 | `planning-assessment-v1.md` | #147 | 완료 | 미완료(READY만 허용하는 Backend 관문) | 미완료 |
| 3 인분·분량 | 확인됨/사용자 확인/원문 유지 3모드, LLM 기준 인분 추정 금지, 인분 변경 시 분석 재사용, 가열 재검토·나눠 조리 안내, 분량 값 단일화 | `planning-servings-v1.md` | #148 | 완료 | 미완료 | 미완료 |
| 4 온도계·안전 | 보유: 측정·비교·재가열·재확인 / 미보유: 공식 대체 절차(FSA), 확인과 수행 구분, 대체 절차 없으면 게이트와 뒤 작업 제한 | (TASK-2 문서에 포함) | #149 | 완료 | 미완료 | 미완료 |
| 5 가전 설정 | 설정 가능·설정 검증·자동 제어 구분, 근거 있는 값만 최종값, task·plan 지문 연결과 재검증, Cooking 승인+Backend 검증 후에만 MOCK | `planning-appliance-binding-v1.md` | #150 | 완료 | 미완료 | 미완료 |
| 6 영상 연결 | 기존 분석 결과를 task에 연결만, 시작 버전 기록·완료 시 신선도 검증·중복 제거·옛 결과 무시, 비차단 | `planning-video-link-v1.md` | #151 | 완료 | 미완료 | 미완료 |
| 7 평가·수정 | 재생 평가, 발견 오류 수정(§3). 실제 호출 평가는 1회 후 중단 | 이 문서 | #152 | 부분 완료(실제 호출 평가 미완료) | 해당 없음 | 해당 없음 |

## 3. TASK-7에서 찾아 고친 문제

| 문제 | 원인 | 수정 | 결과 |
|---|---|---|---|
| D08 BLOCKED(`DEPENDENCY_CYCLE` 외 다수) | "접시에 볶은 채소를 담는다"(SERVE) 뒤에 연어 굽기가 있는데, 모든 SERVE를 안전 확인 뒤로 보내 순환 발생 | 뒤에 가열이 남은 담기 단계는 중간 담기(`OTHER`)로 보고 `INTERMEDIATE_PLATING` 안내 | D08·D08-b2·D08-oven READY |
| D09 중심온도 게이트 누락 | 어패류 이름 목록에 "도미" 없음 | 생선·조개·갑각류 이름 21개 추가(기준 온도·시간 변경 없음, 규칙 버전 갱신) | 게이트 생성 |
| D07·D11 가열 단계 누락 | "쪄", "데친" 활용형 미인식 | 가열 동사 활용형 추가 | 가열 재현율 개선 |
| 완료형 표현 오인 | "볶은 양파를 담는다", "구운 연어를 올린다"에 새 가열 작업 추가 | 원문 대체가 새 가열 작업을 만들 때만 완료형 제외(근거 확인은 기존 그대로) | 단위 테스트 |

## 4. 새 실제 LLM 호출 평가 (중단)

요청에 따라 실제 LLM 평가를 중단했다. 실행 중이던 평가 프로세스와 컨테이너를 종료했고, 실행용 임시 키 파일도 삭제했다.

| 항목 | 값 |
|---|---|
| TASK-7 실제 호출 상한 | 60회 |
| 기록된 유료 호출 | **1회**(D01 제안 호출 성공, 85.3초, 입력 1,706, 출력 1,843 토큰) |
| 결과 | D01 READY, Cooking 시작 dry-run 수락 |
| 중단 시 진행 중이던 호출 | D02 제안 호출 1회가 응답 전에 끊겼을 수 있다. 기록되지 않았고 과금 여부는 확인 불가 |
| 기록 파일 | `backend/agent/planning/evaluation/data/recordings/final-20261211.jsonl`(키·비밀값 없음 확인) |
| 영상 등 기타 유료 호출 | 0회 |

따라서 **1차 개발 후 실제 호출 기준 정확도·지연은 NOT_MEASURED**다. §1의 개선 수치는 모두 Baseline 때 기록한 같은 모델 응답을 재생한 결과(코드 동작 비교)이며, 새 모델 응답의 품질을 뜻하지 않는다.

재생에서 응답이 없어 측정하지 못한 요청(새 실제 호출이 필요한 것): D10(FS-216)·H02(FS-3171) 제안 호출(Baseline 때 서버 오류), MF-113·FS-3094·FS-1042·FS-121 수리 호출(새 코드가 코드로 먼저 고친 뒤 남은 오류만 수리하므로 요청 내용이 달라짐). 이 케이스들은 재생에서 원문 대체 경로로 계속 진행됐다.

## 4-1. 재개 방법

1. 사용자 승인 후 실행 환경에 모델 ID·API 키를 환경변수로만 다시 넣는다(파일·Git에 남기지 않음).
2. `backend/`에서 같은 명령으로 실행한다. 이미 기록된 D01은 `--recordings final-20261211.jsonl`로 재사용해 다시 과금하지 않는다.
   `python -m agent.planning.evaluation.runner --mode live --select live --record agent/planning/evaluation/data/recordings/final-20261211.jsonl --max-calls 39 --provider-timeout 150 --request-seconds 400 --stop-after-failures 3 --out .local/planning-eval/final-live.json --run-label final-live`
3. 남은 예산: 60 − 1(기록) − 최대 1(미기록) = 58회 이내. 라이브 15건은 Baseline 기준 약 20~25회 예상.
4. 결과를 이 문서 §1·§4에 채우고 Baseline(§2 of baseline 문서)과 같은 표로 비교한다.

## 4-2. Streamlit Playground 확인

Planning 결과 화면(`backend/playground/planning_result.py`)은 수정하지 않았다. 기존 Playground 테스트(`test_playground.py` 등, Streamlit AppTest)가 새 코드에서 전체 스위트와 함께 통과했다. 새 필드(`execution_assessment`, `appliance_guidance.control`·`binding`, `video_link_request`)는 Playground의 "LLM 추출·추론 및 원문 근거" JSON 영역에 그대로 보이며, 전용 표 표시는 하지 않았다(2차 후보).

## 4-3. 테스트

| 종류 | 결과 |
|---|---|
| 전체 backend 회귀(Docker, 네트워크 없음) | 1008 passed, 1 skipped, 3 xfailed (task7 브랜치) |
| 같은 응답 재생 | 42건(기존 37 + 온도계·원문 분량·영상 변형 5), 유료 호출 0 |
| 새 실제 LLM 호출 | 1회 후 중단 |
| Backend·Cooking 통합 | Cooking 시작 dry-run만. 실제 Backend 요청은 NOT_MEASURED |

## 5. 기능별 확인

| 항목 | 확인 내용 | 결과 |
|---|---|---|
| 부분 실패 복구 | D04(도구 누락)·D06·D07·D09·D11: 예전에는 계획 전체 폐기, 지금은 해당 작업만 원문 문장으로 조건부 안내 | 재생 10건 `RECOVERED_WITH_SOURCE_FALLBACK`, 모두 시작 가능 |
| 시작 허용 상태 | `execution_assessment.start.agent`(ALLOWED / ALLOWED_WITH_CONDITIONS / NOT_ALLOWED)와 Cooking 계약 허용 여부, `integration_gap` 분리 | 온도계 없음 2건만 `integration_gap=true`(Cooking이 대체 절차를 기록할 수 없음) |
| 인분 동기화 | 재료 목록·작업 문장·`ingredient_amounts`가 같은 값, 원문 유지 모드는 "원문 분량, 인분 환산 안 함" 표시 | 단위 테스트, D01-keep READY |
| 온도계 없음 | 가라아게(D02-nothermo): FSA 닭고기 대체 절차(육즙 맑음·분홍색 없음·속까지 김), 측정으로 기록 안 함, 메뉴 예외 없음 | LIMITED(`CORE_TEMPERATURE_ALTERNATIVE_NEEDS_COOKING_SUPPORT`), 보유 시(D02-thermo) READY |
| LG 가전 | BEF3W*QT 인덕션 수동 안내, MLJ39* 오븐 200℃ 검증·시간 미확인 → 최종값은 온도·모드만, MOCK은 승인·검증·최신 연결 필요 | 단위 테스트, 실제 ThinQ 전송 없음 |
| 영상 연결 | 계획 결과·작업이 영상 유무와 동일, 연결 스냅샷만 추가 | D01-video READY, 실제 영상 호출 0회(품질 NOT_MEASURED) |

## 6. 다른 담당자에게 필요한 계약 변경 (승인 필요)

| 담당 | 필요한 변경 | 이유 | 문서 |
|---|---|---|---|
| Backend | 시작 판정을 `plan_status==READY`에서 `execution_assessment.start`로 확장(조건부 작업 표시 포함) | 지금은 부분 복구·원문 유지·온도계 대체 계획이 Agent는 시작 가능인데 Backend가 막음 | assessment-v1 |
| Backend | 상세 계획 예산(호출 45초·요청 60초) 재검토 또는 비동기 처리 | 실제 모델 응답 중앙값 68초, Baseline 성공 호출 17/18이 45초 초과 | baseline |
| Backend | `PlanningRequest.context`(출처·버전·온도계·인분 기준·공유 영상) 전달, 레시피 버전 저장 | Planning이 사용자 선택과 버전을 알아야 함 | context-v1, servings-v1 |
| Backend | `binding.plan_version` 채우기, 가전 전송 API에서 `send_guarded` 사용 | 계획 변경 후 옛 설정 전송 방지 | appliance-binding-v1 |
| Backend·Worker | 영상 분석 비동기 작업에 `start_job` 스냅샷, 결과 수신 시 `link_result`·`merge_links` | 옛 계획 결과 덮어쓰기 방지 | video-link-v1 |
| Cooking | 조건부 작업(원문 대체) 실행, 온도계 없는 대체 확인 절차 기록(측정과 분리), 가전 설정 승인 이벤트 | 지금 Cooking 계약은 READY·이슈 없음만 허용 | assessment-v1, appliance-binding-v1 |
| Flutter | 조건부 작업·원문 분량 표시, 온도계 보유 입력, 설정 최종값과 제안 구분, 작업별 영상 구간 | 사용자 확인이 필요한 정보 | 각 계약 |

## 7. 남은 문제와 2차 후보

| 문제 | 영향 | 2차 후보 |
|---|---|---|
| 모델 응답 시간 | Backend 예산 안에서 자동 계획이 대부분 시간 초과 | 비동기 계획 생성, 더 빠른 모델·짧은 프롬프트 비교 |
| 첫 제안 호출 실패 시 계획 없음(D10·H02 서버 오류) | 생성 실패 | 원문만으로 만드는 최소 조건부 계획(LLM 없이) 검토 |
| 두 메뉴 요청 예산(M02) | 메뉴마다 수리 시 요청당 2회 초과 | 메뉴별 예산 배분 |
| 달걀 요리 중심온도 | 안전 규칙(육류·어패류) 범위 밖 | 공식 기준 확인 후 규칙 추가 여부 결정 |
| 라벨 사람 검토 | 정확도 값이 참고값 | 팀 라벨 검토 |
| safety_rules 버전 갱신 | 갱신 전 저장된 자동 계획은 Cooking이 `GENERATED_POLICY_RULES_CHANGED`로 거절(기존 설계) | 배포 시 진행 중 세션 재계획 안내 |

2차 개발은 자동으로 시작하지 않았다. 실제 LLM 평가 재개도 승인 후에만 진행한다.
