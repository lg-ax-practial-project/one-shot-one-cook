# Planning Graph 현황 진단 보고서 (Phase A)

- 작성: 2026-12-10 (KST 23시대), 진단 범위 Phase A — 정적 분석·읽기 전용 DB 조회·기존 테스트 실행
- 진단 기준: `origin/main` **`00583c307e9ae6fe0de4c0241fcd8dae120bd1e2`** (#144, 2026-12-10 19:32 KST) 를 detached worktree(`.worktrees/planning-diag`)에 고정
- 이번 작업에서 하지 않은 것: 실제 LLM·Tavily 호출 0회, 코드·프롬프트·스키마·설정 변경 0건, 공유 DB 쓰기 0건(READ ONLY 트랜잭션만), 커밋·PR 0건
- 표기: **[확인]** 코드·SQL·테스트로 직접 확인 / **[과거]** 기존 보고서의 과거 실측(이번에 재실행 안 함) / **[예상]** 코드상 예상 동작(실행 안 함) / **[추정]** 근거 부족한 판단
- 코드 경로는 `backend/` 기준

---

## 1. 핵심 요약

| 항목 | 결과 |
|---|---|
| 진단 기준 커밋 | `00583c3` (main, #144). 진단 중 main 변경 여부와 무관하게 고정 |
| Planning 관련 열린 PR | #130·#129 (Draft, #134로 통합 병합 완료 → 사실상 종료 대상), #90·#74 (Draft 문서). **Planning 코드를 바꾸는 진행 중 PR 없음** |
| 구현 완료 기능 | **0/12** |
| 부분 구현 기능 | **11/12** (P01~P05, P07~P12) |
| 미구현 기능 | **1/12** (P06 식재료 확인·대체) |
| 구현 오류 기능 | 0/12 (대표 상태 기준. 세부 기능 단위 오류는 4·14절) |
| 검증 필요 기능 | 0/12 (대표 상태 기준. 세부 기능 다수가 V0만 확인) |
| 범위 제외 기능 | 0/12 (조리 중 전체 재스케줄은 지시서상 필수 아님 → P10 세부에서만 범위 제외) |
| 기존 테스트 결과 | 네트워크 차단 Docker에서 전체 **959 passed / 1 skipped / 3 xfailed**(45초). Planning 관련 20개 파일 **498 passed**. 모두 Mock·Fixture 기반이며 실제 LLM 자동 생성 정확도를 증명하지 않음 |
| LLM 자동 생성 범위 | LLM 1회(+수정 1회)가 **작업 분해·도구명·완료 조건·AI 예상 시간·추가 재료 인용**을 제안. 분량·인분·안전 게이트·세척·DAG·정책은 Python이 생성·검증 |
| 메뉴별 사전 정의 의존성 | **자동 생성 경로는 메뉴별 코드·Fixture 의존 없음**[확인]. 단 별도 검수 경로(curated JSON·가전 변환 규칙)는 운영 데이터 0건이라 사용 불가, 가전 안내는 공식 가이드 2계열(인덕션 BEF3W*QT, 광파오븐 MLJ39*)에만 존재 |
| 범용 레시피 처리 가능성 | 구조상 신규 DB 레시피를 코드 수정 없이 처리 가능[확인]. 그러나 **공유 DB 1,677건 중 기준 인분 보유 3건(0.18%)** → 사용자 입력 없으면 거의 모두 LIMITED. 실제 생성 성공률은 대표 메뉴 외 **미측정(NOT_MEASURED)** |
| 카레라이스 LIMITED 원인 | 과거(12/7): ①데이터 부족(기준 인분 null) + ③자동 생성 경로 부재. PR-1 이후: ①기준 인분 null → `BASE_SERVINGS_UNKNOWN` + ④limitation 1건만 있어도 LIMITED. **현재**: 공유 DB의 MF-8-v1 기준 인분이 4로 채워져 ① 원인은 사라짐. 남은 위험은 ②LLM 출력 변동(가라아게 실측 LIMITED 1/4·1/5)과 ④**한 작업의 검증 실패가 계획 전체를 폐기하는 구조** |
| 기능별 독립 검증 가능성 | 계산·스케줄·검증 함수는 독립 실행 가능. 그러나 자동 생성 경로는 `autogen.generate()` **한 노드**에 구조화·조립·안전·도구·스케줄·정책·가전 안내가 묶여 있어 노드 단위 중간 결과 확인이 어려움 |
| Backend·Cooking 계약 상태 | DB 레시피 + READY → Backend 검증 → SQLite 세션 저장 → Agent Cooking 시작 경로 동작[과거 V5 실측]. 외부 레시피는 `executable=false` 미리보기 전용, 재계획(replan)에서 기준 인분 변경 불가 |
| 주요 구조적 문제 | (1) 자동 생성의 전부-아니면-전무 검증 (2) READY 판정이 limitation 1건으로도 실행 차단 (3) 안전 규칙이 단어 목록 기반(육류·어패류만, 달걀·비가열 조리 미포함) (4) 사용하지 않는 검수·구조화 경로가 그래프에 병존 (5) 사용자 보유 재료·도구·조건이 Planning 입력 계약에 없음 |
| 유지·보완·재설계 검토 | KEEP 7 / IMPROVE 6 / REDESIGN 6 / MERGE·REMOVE 3 (15절) |

---

## 2. 진단 환경 및 기준 커밋

| 항목 | 내용 |
|---|---|
| 기준 커밋 | `00583c3` docs: add teams failure notify workflow to readme (#144) |
| 최근 Planning 관련 병합 | #134(Planning→Cooking 통합), #135(맞춤 계획 결과·시작 흐름), #136(dev Agent Cooking), #137(가라아게 원본 근거 재시도), #139(검수 재료 수량 우선), #138·#142·#143(Recognition 웹 레시피·연동 계약서) |
| 작업 위치 | 별도 detached worktree. 원래 작업 브랜치(`claude/project-thread-jnss7l`)와 다른 worktree(final-integration, recognition-docs, web-fallback)는 건드리지 않음. Streamlit Playground 파일 미수정 |
| DB 조회 | 학원 공유 PostgreSQL(카탈로그 스키마 `oneshot`). `default_transaction_read_only=on` + `BEGIN TRANSACTION READ ONLY` + `transaction_read_only=on` 확인 후 SELECT만 실행, 종료 시 ROLLBACK. 접속 정보 임시 파일은 조회 직후 삭제 |
| 테스트 | `oneshot-test` Docker 이미지, `--network none`(외부 API·공유 DB 접근 물리 차단), 소스 읽기 전용 마운트 후 컨테이너 내부 복사본에서 실행 |
| 세션 저장소 | Backend 세션·계획은 **로컬 SQLite**(`app/repositories/db.py:19-22`)에 저장. 공유 PostgreSQL은 카탈로그 읽기 전용 → 테스트가 공유 DB에 쓸 경로 없음[확인] |

### 2.1 기존 자료 확인 결과

| 자료 | 저장소 존재 | 비고 |
|---|---|---|
| `docs/oneshot-onecook-plan.md` 통합 기획서 | **없음** | main·모든 브랜치 이력·로컬 `.local`에서도 발견 안 됨 → 기획 기준은 이번 지시서 2절을 사용 |
| Agent 기능 기획서(D5)·DB 설계서(D4) | **없음**(저장소 기준) | D4 테이블 구조는 실제 DB `information_schema`로 대체 확인 |
| Backend Planning 연동 명세 | 있음 | `docs/contracts/planning-backend-integration.md`, `generated-planning-cooking-draft.md`, `planning-contract.schema.json` |
| Planning 개발·진단 보고서 | 있음 | `docs/agent/planning-report.md`, `planning-autogen-diagnosis.md`(12/7), `final-performance-pr1~5-report.md`(12/8), `docs/evidence/integration/*.md`(12/10) |
| 평가셋 | **Planning 전용 평가셋 없음** | `eval/`·`recipes/`는 `.gitkeep`만. `docs/evidence/planning/*.json`은 사례 증거이며 정답 라벨 아님 |

### 2.2 문서 간 충돌

| 충돌 | 내용 | 현재 적용 |
|---|---|---|
| `run_plan_detailed` 설명 | docstring "C0 Worker에 연결 안 됨"(`agent/entrypoints.py:84`) ↔ 실제로 `app/workers/jobs.py:191`이 detailed 경로로 호출 | 코드가 우선. docstring은 낡음 |
| 기준 인분 데이터 | 12/10 E2E 문서 "로컬 사본 1,676건 중 1건" ↔ 현재 공유 DB **1,677건 중 3건**(MF-8-v1=4, MF-8-v2=4, maff-chicken-karaage-v1=1) | 공유 DB가 이후 변경됨. MF-8-v2는 2026-12-10 17:18 KST 생성, 재료 8개에 `amount_verified=true` |
| 카레 기준 인분 출처 | 통합 보고서 "base_servings=4는 원본 근거 없는 시험 입력" ↔ 현재 DB MF-8-v1.base_servings=4, `checked_on=null`, `verification=imported` | 코드는 DB 값이면 무조건 `origin=SOURCE`로 취급(`autogen.py:196,322`) → 출처 검증 없는 값이 원문 사실로 표시될 위험(14절 PL-20) |
| 12/7 진단의 "자동 생성만으로 READY 불가" | PR-1(#81) 이후 `auto_generate` 경로로 READY 가능 | 12/7 결론은 과거 기록. 현재 코드 기준 아님 |

---

## 3. 실제 Planning Graph 구조 및 흐름도

### 3.1 디렉터리와 주요 파일

| 파일 | 줄 | 역할 |
|---|---:|---|
| `agent/planning/graph.py` | 91 | LangGraph 노드·조건부 Edge, 1회 실행(`run_planning`) |
| `agent/planning/state.py` | 31 | `PlanningState` TypedDict |
| `agent/planning/nodes.py` | 284 | 검수 경로 노드(load_context, resolve_recipes, customize_recipes, prepare_tools, adapt_appliances, build_cooking_plan, limited, blocked, validate_plan) |
| `agent/planning/autogen.py` / `autogen_models.py` | 485 / 66 | **자동 생성 경로 전체**(LLM 제안·수정, 원문 대조, 조립, 위생·안전 게이트, 도구, 스케줄, Cooking 정책, 가전 안내) |
| `agent/planning/enrichment.py` | 138 | 분기(route_recipes), LLM 구조화 노드, 누락 정보(gaps), 가전 웹 근거 노드 |
| `agent/planning/llm/{provider,recipe_parser,prompts}.py` | 107/277/34 | OpenAI Structured Output, 구 구조화 경로 |
| `agent/planning/quantity.py` | 120 | Decimal 분량 파싱·환산·표시 |
| `agent/planning/scheduler.py` / `parallel.py` | 119 / 243 | DAG·자원 Stage 스케줄 / 다중 메뉴 병행 자원 모델 |
| `agent/planning/utensils.py` | 86 | 도구 정규화·세척 의존 검증 |
| `agent/planning/validator.py` | 106 | 최종 구조·계산 검증, READY/LIMITED/BLOCKED 분류 |
| `agent/planning/appliances.py`, `appliance/*` | 214 + 967 | 검수 변환 규칙 엔진(운영 규칙 0건), 공식 가이드 기반 안내(`guidance.py`) |
| `agent/planning/evidence/*` | 430 | Tavily 기반 가전 근거 수집(자동 생성 경로에서는 예산 0으로 비활성) |
| `agent/planning/runtime.py` | 115 | 요청 단위 호출 예산·시간 제한·캐시 |
| `agent/planning/safety_rules.json` | — | 식약처 기준 중심온도 규칙(육류 75℃/60초, 어패류 85℃/60초) |
| `app/services/detailed_planning.py` | 67 | Backend 어댑터(가전 소유 검증, 예산, 계약 검증, `start_allowed` 드라이런) |
| `app/services/agent_cooking.py` | 193 | READY 계획 → Agent Cooking 시작·이벤트 |
| `agent/recognition/{planning,menu_plan,app_planning}.py` | 215 | Recognition → Planning 진입(선택 레시피 고정, 메뉴명→DB/외부 레시피) |

### 3.2 실제 그래프 (코드 기준, `graph.py:76-109`)

```mermaid
flowchart TD
  S([START]) --> LC[load_context]
  LC -->|input_valid=false| BL[blocked]
  LC -->|input_valid=true| RR[resolve_recipes]
  RR -->|auto_generate & 원본 있음 & error/system 없음| GP[generate_plan<br/>autogen.generate]
  RR -->|curated_complete| CR[customize_recipes]
  RR -->|검수 없음 & LLM 있음 & 원본 있음| SR[structure_recipe<br/>구 LLM 구조화]
  RR -->|그 외| LM[limited]
  SR -->|extraction_usable| CR
  SR -->|실패| LM
  CR --> PT[prepare_tools] --> AA[adapt_appliances]
  AA -->|가전 사양 있음 & 미검증 설정 & web Provider| GE[gather_evidence]
  AA -->|그 외| BC[build_cooking_plan]
  GE --> BC
  BC --> VP[validate_plan]
  GP --> VP
  LM --> VP
  BL --> VP
  VP --> E([END])
  classDef live fill:#d8f5d8,stroke:#2a7;
  classDef dead fill:#eee,stroke:#999,stroke-dasharray:4 3;
  class LC,RR,GP,VP live;
  class CR,PT,AA,GE,BC,SR dead;
```

초록: 앱(Flutter)이 실제로 쓰는 경로. Flutter는 상세 계획 요청 시 항상 `auto_generate=true`를 보낸다(`frontend/lib/plan/cooking_plan_api.dart:64`). 회색 점선: 운영 데이터로는 도달하지 않거나 항상 LIMITED로 끝나는 경로[확인].

- 검수 경로(CR→BC): `agent/recipes/`에 검수 레시피 **0건**(README 명시), `agent/appliance_rules/` 검수 변환 규칙 **0건** → 운영에서 `curated_complete=true`가 될 수 없음.
- 구 구조화 경로(SR): 성공해도 `LLM_EXTRACTED_UNVERIFIED` limitation이 항상 추가(`enrichment.py:316`) → **구조상 READY 불가**. `auto_generate=false` 상세 요청이면 LLM 1회를 쓰고 LIMITED로 끝난다.
- 가전 웹 근거(GE): 자동 생성 경로는 `adapt_appliances`를 거치지 않으며 Backend 예산이 search/extract=0(`detailed_planning.py:37-40`).

### 3.3 기획 그래프와 실제의 차이

| 기획(지시서 2.3) | 실제 |
|---|---|
| 원본 분석 → 공통 작업 유형 → 사용자 조건 → 위생 규칙 → 가전 매칭 → 의존성·병행 → 검증의 단계형 노드 | 자동 생성 경로는 **`generate_plan` 단일 노드**가 전 과정을 함수 호출로 처리(`autogen.py:378-437`). 그래프 노드는 사실상 3개(load_context → resolve_recipes → generate_plan → validate_plan) |
| 사용자 보유 재료·도구 반영 노드 | 없음. 요청 계약에 필드 없음 |
| 가전 매칭 노드에서 설정 결정 | 자동 생성 경로의 `appliance_settings`는 항상 `[]`(`autogen.py:436`). 가전 정보는 `recipe_analysis[].appliance_guidance`의 안내 문구로만 존재 |
| 실패 시 부분 결과 반환 | 제안 검증 실패 시 작업 0개로 전체 폐기 |

### 3.4 노드별 표

| 노드 | 담당 기능 | 입력 | 출력 | 처리 주체 | 다음 분기 | 관련 코드 |
|---|---|---|---|---|---|---|
| load_context | 요청 검증(인분 1~4, 레시피 1~2개, 취향 spicy/salt, 가전 ≤8, 기준 인분>0) | request, capacities | request, user_context, input_valid | Python(Pydantic) | 유효→resolve_recipes / 무효→blocked | `nodes.py:19-33`, `schemas.py:121-134`, `app/schemas/contracts.py:36-55` |
| resolve_recipes | DB 원본 조회, ID·버전·출처 검증, 검수본 조회(자동 생성 시 생략) | recipe_ids | original_recipes, normalized_recipes, curated_complete, issues | Python + DB 읽기 | route_recipes 4갈래 | `nodes.py:36-95`, `repository.py:429-438`, `enrichment.py:296-305` |
| generate_plan | LLM 제안→원문 대조→수정 1회→조립→위생·안전→도구→스케줄→정책→가전 안내 | original_recipes, request | cooking_tasks, stages, ingredients, required_tools, recipe_analysis(autogenerated-plan/v1), issues | **LLM 1~2회 + Python** | validate_plan | `autogen.py:325-437` |
| customize_recipes | 검수 데이터 분량 환산, 취향 안내, 템플릿 렌더 | normalized_recipes | customized_recipes, ingredients, calculation_trace, cooking_tasks | Python | prepare_tools | `nodes.py:98-179` |
| prepare_tools | 도구 정규화·세척 선행 검증 | customized_recipes, tasks | required_tools, tasks | Python | adapt_appliances | `utensils.py:4-71` |
| adapt_appliances | 검수 변환 규칙으로 가전 설정 계산 | requirements, appliance_ids | appliance_specs, appliance_settings, capacities | Python + DB | gather_evidence / build_cooking_plan | `nodes.py:188-230`, `appliances.py` |
| gather_evidence | 공식 문서 Tavily 검색·추출·LLM 인용 검증(미검수 후보) | appliance_specs | evidence, spec_supplements | Tavily + LLM + Python | build_cooking_plan | `enrichment.py:381-422` |
| build_cooking_plan | DAG·자원 Stage 스케줄 | cooking_tasks, capacities | tasks, stages | Python | validate_plan | `nodes.py:233-236`, `scheduler.py` |
| structure_recipe | 구 LLM 구조화(1단계=1작업 강제) | original_recipes | normalized_recipes, recipe_analysis | LLM 1회 + Python | customize / limited | `enrichment.py:308-325`, `recipe_parser.py:218-266` |
| limited | 원문 재료를 참고값으로, 작업 0개 | original_recipes | ingredients(reference_only) | Python | validate_plan | `nodes.py:239-251` |
| blocked | 작업 0개 | — | 빈 tasks/stages | Python | validate_plan | `nodes.py:254-255` |
| validate_plan | 자동 생성 독립 검증 + 가전·DAG·Stage·계산 검증 + 상태 분류 | 전체 state | CookingPlan(result) | Python | END | `nodes.py:258-284`, `autogen.py:440-485`, `validator.py:74-82` |

### 3.5 State 주요 필드 (`state.py`)

`request`, `user_context`(preferences, appliance_ids만), `original_recipes`, `normalized_recipes`, `customized_recipes`, `cooking_tasks`, `stages`, `ingredients`, `required_tools`, `appliance_specs`, `appliance_settings`, `calculation_trace`, `validation_issues`, `recipe_analysis`(자동 생성 상세·정책), `capacities`, `missing_fields`, `trace`, `result`. 사용자 보유 재료·도구·알레르기·이력 필드는 **없음**.

### 3.6 LLM·Tool·DB 위치

| 구분 | 위치 | 목적 |
|---|---|---|
| LLM | `autogen.propose()` → `llm/provider.ask()` (`autogen.py:329, 361`) | 작업 분해 제안 1회, 검증 실패 시 수정 1회 |
| LLM(미사용 경로) | `recipe_parser.structure_recipes`, `evidence/extractor` | 구 구조화, 가전 문서 인용 추출 |
| Python Tool | quantity, scheduler, parallel, utensils, validator, appliance/guidance, autogen의 원문 대조·안전 게이트 | 계산·규칙·검증 전부 |
| DB 조회 | `LiveRecipeRepository.get_original`(`repository.py:429`), `ApplianceRepository.get_registered`(`repository.py:486`) | 레시피 원본, 사용자 등록 가전(소유자 범위) |
| DB 저장 | **Agent는 저장하지 않음**. Backend Worker가 `apply()`로 SQLite 세션에 저장(`app/workers/jobs.py`) | — |

### 3.7 오류 처리·재시도·추가 입력

| 상황 | 처리 | 근거 |
|---|---|---|
| 요청 스키마 오류 | `INVALID_INPUT`(error) → blocked → BLOCKED | `nodes.py:31-33` |
| DB 연결 실패 | `CATALOG_UNAVAILABLE`(system), Fixture 대체 금지 | `nodes.py:44-47`, `repository.py:400-411` |
| LLM 일시 오류 | 요청당 재시도 1회(transient만). 단 Backend 상세 예산은 `retries=0` | `runtime.py:236-238`, `detailed_planning.py:37-40` |
| LLM 응답 스키마 오류 | `LLM_SCHEMA_INVALID`, 재시도 없음 | `provider.py:100-106` |
| 제안 검증 실패 | 오류 코드별 수정 대상을 만들어 **수정 호출 1회**. 그래도 오류면 `AUTOGEN_SOURCE_VALIDATION` → 작업 0개 LIMITED | `autogen.py:337-388` |
| 60초 예산 초과 | `EXTERNAL_DEADLINE` | `runtime.py:194-227` |
| 기준 인분 미확인 | 원본량 유지 + `BASE_SERVINGS_UNKNOWN`(limitation) → LIMITED(작업은 생성) | `autogen.py:200-201` |
| 추가 입력 후 재생성 | 새 세션 생성 시에만 `base_servings` 전달 가능. **replan은 servings·preferences만 변경** | `app/schemas/contracts.py:203-205`, `sessions.py:106-135` |

---

## 4. 12개 기능별 구현 현황

### 4.1 대표 상태 (중복 없음)

| ID | 기능 | 대표 상태 | 최고 검증 수준(현재 재검증 / 과거) | 한 줄 근거 |
|---|---|---|---|---|
| P01 | 레시피 조회 | 부분 구현 | V1 / V5[과거] | DB 조회·버전 고정 동작. 외부 레시피는 실행 경로 없음 |
| P02 | 사용자 정보 반영 | 부분 구현 | V1 / V5[과거] | 인분·가전만 실제 반영. 보유 재료·도구·이력 입력 없음 |
| P03 | 레시피 구조화 | 부분 구현 | V1 / V4[과거] | LLM 제안+원문 대조. 대표 메뉴 외 성공률 미측정, 전부-아니면-전무 |
| P04 | 인분 조절 | 부분 구현 | V1 / V4[과거] | Decimal 선형 환산 정상. 유니코드 분수·"1과1/2" 등 파싱 불가, 기준 인분 데이터 0.18% |
| P05 | 취향 맞춤 | 부분 구현 | V1 | spicy/salt 두 축, 안내 문구만. 분량·단계 변경 0 |
| P06 | 식재료 확인·대체 | **미구현** | V0 | Planning 입력에 보유 재료 없음, 대체 로직 없음 |
| P07 | 사전 준비 | 부분 구현 | V1 / V5[과거] | 도구 준비·생고기/어패류 세척·분리 자동 생성. 그 외 재료 위생·계량·보유 확인 없음 |
| P08 | LG 가전 맞춤 | 부분 구현 | V1 / V4[과거] | 공식 가이드 2계열만 안내, 설정값 확정 0, 실제 전송은 Mock |
| P09 | 세부 조리 단계 | 부분 구현 | V1 / V5[과거] | 원문 단계 분해·완료 조건·시간 출처 구분. 범용 성공률 미측정 |
| P10 | 병행 조리 | 부분 구현 | V1 / V4[과거] | DAG·자원 스케줄 구현. 단일 메뉴는 원문 순서 직렬 강제 |
| P11 | Cooking 실행 정책 | 부분 구현 | V1 / V5[과거] | 생성 정책 v1이 Cooking에 수용됨. 안전 규칙은 육류·어패류 중심온도뿐 |
| P12 | 계획 검증·전달 | 부분 구현 | V1 / V5[과거] | READY만 시작 가능, Backend 재검증·저장 동작. limitation 1건이 실행 차단, 재계획 입력 제한 |

### 4.2 세부 기능

| 기능 ID | 세부 기능 | 구현 상태 | 현재 동작 | 관련 코드 | 검증 근거 | 설계 의도와 차이 |
|---|---|---|---|---|---|---|
| P01 | DB Recipe ID·버전 조회 | 완료 | `recipe_id`로 원본 조회, ID 불일치 error | `repository.py:429-438`, `nodes.py:40-56` | V1 test_repository_contract 9건, V5[과거] | — |
| P01 | Recognition 선택 버전 고정 | 완료 | 선택 시점 버전과 다르면 `RECIPE_VERSION_CHANGED` | `recognition/planning.py:24-39` | V1 test_app_planning | 앱 세션 경로(`POST /sessions`)는 버전을 받지 않고 ID만 보냄 |
| P01 | 외부 웹 레시피 | 부분 구현 | Tavily로 원문 확보 → 자동 생성 → **미리보기만**(`executable=false`) | `recognition/menu_plan.py`, `app_planning.py:92` | V1 test_external_recipe 16, [과거] READY 1/6·조리 0/6 | 실행 불가: 세션은 DB에서 다시 읽으므로 `ext-` ID 조회 실패 |
| P01 | 출처·검증 상태 | 부분 구현 | `verification`이 `imported`면 자동 생성 경로에서는 판정에 영향 없음, 외부는 `EXTERNAL_SOURCE_UNREVIEWED` 안내 | `autogen.py:204-206` | V0 | DB 값 자체의 출처(기준 인분 등) 검증 없음 |
| P02 | 목표 인분 | 완료 | 1~4 정수 | `contracts.py:38`, `schemas.py:277` | V1 | 5인분 이상 불가 |
| P02 | 원본 기준 인분 사용자 입력 | 부분 구현 | 새 세션 생성 시만, Flutter는 단일 메뉴만 | `contracts.py:62`, `prototype_flow.dart:1004` | V5[과거] | replan·다중 메뉴 미지원 |
| P02 | 취향 | 부분 구현 | spicy/salt ∈ low/normal/high | `contracts.py:28-32` | V1 | 식감·익힘 정도 없음 |
| P02 | 보유 재료 | 미구현 | 요청 필드 없음 | `CreateSession` | V0 | Recognition 재료 인식 결과가 Planning에 전달되지 않음 |
| P02 | 보유 가전 | 완료 | Backend가 소유자 범위로 등록 가전 조회 후 모델 코드로 변환 | `detailed_planning.py:21-35` | V1 test_contract | — |
| P02 | 보유 도구·수량 | 미구현 | `capacities` 인자는 있으나 Backend가 전달 안 함, 기본 1개 가정 | `detailed_planning.py:41-44`, `autogen.py:432-433` | V0 | 도구 보유 확인은 "도구 준비" 확인 작업 1개로 대체 |
| P02 | 조리 이력 | 미구현 | — | — | V0 | — |
| P03 | 작업 분해 제안 | 부분 구현 | LLM이 원문 단계별 PREP/COOK/WAIT/SERVE/OTHER 작업 제안 | `autogen_models.py:13-25,38-65` | V1 Fake LLM, V4[과거] 카레·가라아게·국·볶음 | 작업 유형 5종뿐, 공통 작업 유형 체계 없음 |
| P03 | 원문 대조 검증 | 완료 | 단계 커버리지, 재료 키 커버리지, 의존 참조, 가열·손질 동작 누락, 수치 자유문 금지, 안전 표현 금지, DAG | `autogen.py:127-171` | V1 26건 | 원문 근거 강제는 기획과 일치 |
| P03 | 누락 재료 보완 | 부분 구현 | 단계 문장에만 있는 12개 기본 재료(버터·물 등)를 코드가 인용 확인 후 추가 | `autogen.py:55-76` | V1 | 12개 고정 목록 밖의 재료는 LLM 인용에 의존 |
| P03 | 재료 필수·선택·역할 구분 | 미구현 | 없음 | — | V0 | Recognition의 재료 역할 데이터와 연결 안 됨 |
| P03 | 실패 시 부분 결과 | 구현 오류(설계) | 오류 1건이면 전체 작업 폐기 | `autogen.py:388-392` | V1, [과거] LIMITED 1/4·1/5 | 14절 PL-02 |
| P04 | 선형 환산 | 완료 | Decimal, factor=목표/기준 | `quantity.py:87-107` | V1 test_quantity 27 | — |
| P04 | 기준 인분 우선순위 | 완료 | 원본 > 사용자 확인 > 미확인 | `autogen.py:196-203` | V1 | 원본 값의 출처 검증 없음 |
| P04 | 분수·소수 | 부분 구현 | `1/2`, `0.5` 가능. `½`, `1과1/2`, `한 꼬집`, 범위 불가 → 원문 유지 | `quantity.py:8-29` | SQL: 단순 수치 16,321/18,174(89.8%) | 유니코드 분수·대분수 약 150건 파싱 실패(6절) |
| P04 | 단위 정규화 | 부분 구현 | g/kg/mL/L만 상호 변환, 큰술·컵은 그대로 | `quantity.py:45-52` | V1 | 계량 단위 체계 없음(환산은 단위 유지라 큰 문제 아님) |
| P04 | 양념·수분 비선형 | 부분 구현 | 비례량에 "참고값" 안내만 | `autogen.py:220-223` | V1 | 실제 비선형 규칙 없음 |
| P04 | 시간·화력 비례 금지 | 완료 | 시간은 인분으로 환산하지 않음 | `autogen.py:239-244`, PR1 보고 | V1 | — |
| P05 | 맵기·짠맛 | 부분 구현 | `PREFERENCE_GUIDANCE` 안내 문구 1줄 | `autogen.py:316-317` | V1 | **재료량·단계 실제 변경 0** |
| P05 | 식감·익힘·복수 취향 | 미구현 | — | — | V0 | — |
| P06 | 부족 재료 확인·대체 | 미구현 | — | — | V0 | 대체에 따른 분량·과정 변경 없음 |
| P07 | 도구 추출 | 부분 구현 | LLM 도구명 → 15개 별칭 사전 정규화, 나머지는 해시 ID | `autogen.py:38-39,189-192` | V1 | 같은 도구의 다른 표기 중복 가능 |
| P07 | 도구 준비 확인 | 완료 | 첫 작업으로 "도구 준비" 확인 작업 추가 | `autogen.py:399-402` | V5[과거] | 보유 여부 확인이 아니라 확인 요청 |
| P07 | 생고기·어패류 세척·분리 | 완료 | 칼·도마 사용 시 시작 위생 작업, 손질 후 세척 작업, 생고기/채소 손질 분리 | `autogen.py:84-107,280-300` | V1, V5[과거] | — |
| P07 | 일반 재료 세척·계량 작업 | 미구현 | 위험 재료 없는 레시피는 위생 작업 없음 | `autogen.py:281` | V0 | 채소 세척·계량 단계 자동 생성 없음 |
| P08 | 등록 가전·모델 사양 조회 | 완료 | `oneshot.user_appliances`·`appliance_specs` | `repository.py:463-496` | V1, SQL 76모델 | — |
| P08 | 가열 작업별 공식 범위 안내 | 부분 구현 | 공식 가이드 2계열만. 상태 AI_SUGGESTED/VALIDATED/MANUAL_GUIDANCE/BLOCKED | `appliance/guidance.py` | V1 test_appliance_guidance 12, [과거] 실계획 6건 | 카탈로그 76모델 중 가이드 보유 6모델 |
| P08 | 설정값 확정·검증 | 부분 구현 | 자동 생성 경로 `appliance_settings=[]`. 오븐 Mock 전송만 | `autogen.py:436`, PR3 보고 | V1 | 화력 표현→단계 공식 대응표 없음(근거 있는 보류) |
| P08 | 미보유·미지원 수동 안내 | 완료 | `MODEL_GUIDE_UNAVAILABLE`, `STOVETOP_APPLIANCE_NOT_SELECTED` 등 | `guidance.py` REASONS | V1 | — |
| P08 | 실제 ThinQ 제어 | 범위 제외(근거) | 미연결, Cooking은 `APPLIANCE_COMMAND_UNSUPPORTED` | 통합 보고서 4절 | — | 원칙상 Mock 분리 |
| P09 | 작업 안내 문구 | 완료 | LLM 문장 + Python 계량값 첨부, 재료 중복 계량 방지 | `autogen.py:245-248` | V1, V5[과거] | — |
| P09 | 예상 시간 | 부분 구현 | 원문 시간(SOURCE) 우선, 없으면 AI 추정(AI_ESTIMATED), 원문 대기 시간 분리 | `autogen.py:239-279` | V1 | 원문 시간 보유 레시피 31.5% → 대부분 추정 |
| P09 | 완료 조건 | 부분 구현 | 원문 인용 일치 시 SOURCE, 아니면 AI_SUGGESTED | `autogen.py:252-257` | V1 | 원문 완료 단서 보유 단계 5.4% |
| P09 | Cooking 호환 | 완료 | 정책 v1으로 Cooking 시작·진행 | `cooking/validator.py:49-91` | V1 15건, V5[과거] | — |
| P10 | DAG·순환 검증 | 완료 | topology, 순환·참조 오류 error | `scheduler.py:141-157` | V1 test_scheduler 20 | — |
| P10 | 단일 메뉴 병행 | 부분 구현 | 모든 작업을 직전 작업에 연결(원문 순서 직렬) + 원문 대기 시간만 PASSIVE 분리 | `autogen.py:237-238,267-279` | V1 | LLM이 독립 작업을 제안해도 무시됨 |
| P10 | 다중 메뉴 병행·자원 충돌 | 부분 구현 | 손1·주의2·화구·조리기구 점유·메뉴 간 칼/도마 세척 | `parallel.py` | V1 9건, V4[과거] 26작업 | Backend/Flutter 2메뉴 실사용 미검증 |
| P10 | 조리 중 재계산 | 범위 제외 | 없음 | `parallel.py:11` | — | 지시서상 필수 아님 |
| P11 | 확인 방식 정책 | 완료 | STEP_OBSERVED / HYGIENE_CONFIRMED / CORE_MEASUREMENT_REQUIRED | `autogen.py:412-418` | V1, V5[과거] | — |
| P11 | 중심온도 측정 게이트 | 부분 구현 | 육류 75℃·어패류 85℃, 60초 유지 측정 필수, 사진 대체 금지 | `autogen.py:280-314`, `safety_rules.json` | V1, V5[과거] | 단어 목록 기반 판정. 달걀·가금 외 위험·비가열 조리 미분류 |
| P11 | 사진 관찰 후보 | 부분 구현 | 작업별 `vision_observation`(CANDIDATE, 사람 미검수), 선택 사용 | `autogen.py:260-266` | V1 | 정상·보정·판단 불가 기준과 허용 보정 범위 없음 |
| P12 | 상태 판정 | 부분 구현 | error/system→BLOCKED, 작업0+limitation→LIMITED, issue 1건이라도→LIMITED | `validator.py:74-82` | V1 | 8절 |
| P12 | Backend 재검증·`start_allowed` | 완료 | 계약 검증 후 Agent Cooking 드라이런 결과로 결정 | `detailed_planning.py:45-67`, `agent_cooking.py:48-63` | V1 test_agent_cooking 6, V5[과거] | — |
| P12 | 저장·버전 | 부분 구현 | SQLite 세션 `planning_result`, plan_version 증가, 멱등키 | `sessions.py`, `jobs.py` | V5[과거] | 레시피 내용 해시·버전 스냅샷 저장은 Cooking 정책 해시에만 존재 |

---

## 5. 기존 기획과 현재 설계 의도의 차이

| 지시서 의도 | 현재 구현 | 판단 |
|---|---|---|
| 사용자는 기준 인분 외 정보를 입력하지 않는다 | 기준 인분 외 입력 없음 | 일치 |
| 기준 인분을 임의 추정하지 않는다 | 원본 → 사용자 확인 → 미확인(LIMITED). AI 추정 확정 없음 | 일치. 단 DB 값의 출처 검증 없음 |
| 공통 작업 유형·공통 규칙으로 범용 처리 | 작업 유형 5종 + 정규식 기반 가열/손질/대기 판정 + 육류·어패류 규칙 | 부분 일치. 공통 작업 유형 체계(예: 데치기·재우기·찌기 등)와 데이터 기반 규칙 없음 |
| LLM은 해석, 코드는 계산·안전 | 분량·인분·안전·DAG·정책은 코드. LLM 수치는 버림 | 일치 |
| 필수 정보 미확보 시 추가 확인·수동 안내·실행 제한 | 기준 인분은 LIMITED + 입력 유도. 그 외(도구·시간·완료 조건)는 AI 추정 또는 안내로 진행 | 대체로 일치 |
| Planning은 최초 계획, Cooking은 진행 관리 | 일치. 재스케줄 없음 | 일치 |
| 사진 확인은 선택적 | `optional_vision=true`(SAFETY 제외) | 일치 |
| 사용자 보유 식재료·가전·도구 반영 | 가전만 반영 | 불일치(P02·P06) |
| 메뉴 추천·의도 분석 반복 금지 | Planning은 추천·의도 분석 안 함 | 일치 |

---

## 6. 레시피 데이터 품질 및 정보 출처

### 6.1 전체 품질 (공유 DB `oneshot`, 2026-12-10 조회)

| 항목 | 분모 | 유효 | 누락 | 오류·판정 불가 | 유효 비율 |
|---|---:|---:|---:|---:|---:|
| 전체 레시피 | 1,677 레시피 | 1,677 | — | — | 100% |
| 기준 인분(`base_servings`>0) | 1,677 레시피 | 3 | 1,674 | 0 | **0.18%** |
| 재료 정보(배열 비어있지 않음) | 1,677 레시피 | 1,677 | 0 | 0 | 100% |
| 재료 분량 텍스트 | 18,174 재료 | 17,920 | 254(빈 값) | — | 98.6% |
| 재료 분량 단순 수치형(파서 통과 형태) | 18,174 재료 | 16,321 | 254 | 약 450(복합·유니코드 분수 등) | 89.8% |
| 재료 단위(g/kg/mL/L/큰술/작은술/개) | 18,174 재료 | 14,272 | — | — | 78.5% |
| 정성 분량(적당량·약간·조금·취향껏) | 18,174 재료 | 1,149 | — | — | 6.3%(수치화하지 않음) |
| 검수 수량(`amount_verified=true`) | 18,174 재료 | 8 | 18,166 | — | 0.04%(MF-8-v2만) |
| 조리 단계 | 1,677 레시피 / 9,496 단계 | 9,496 | 0 | 0 | 100% |
| 조리 시간(숫자+초·분·시간) | 9,496 단계 | 720 | — | — | 7.6% (레시피 기준 528/1,677=31.5%) |
| 조리 온도(℃·도) | 9,496 단계 | 178 | — | — | 1.9% (레시피 기준 171=10.2%) |
| 불 세기 표현 | 9,496 단계 | 109 | — | — | 1.1% |
| 조리도구 언급 | 9,496 단계 | 2,171 | — | — | 22.9%(정규식 추정) |
| 가전 언급(오븐·전자레인지·에어프라이 등) | 1,677 레시피 | 129 | — | — | 7.7% |
| 완료 조건 단서(때까지·되면·익으면 등) | 9,496 단계 | 517 | — | — | 5.4% |
| 대기 작업(재우기·불리기·식히기 등) | 9,496 단계 | 805 | — | — | 8.5% |
| 출처 | 1,677 레시피 | 1,677(COOKRCP01 1,138 / 농정원 538 / 팀 번역 1) | 0 | — | 100% |
| 검증 상태 | 1,677 레시피 | `imported` 1,677 | — | — | 사람 검수 0, `checked_on` 0, `content_hash` 0 |
| `adjust_rules` | 1,677 | 0 | 1,677 | — | 0% |

조회 방법: `jsonb_array_elements`로 재료·단계를 풀어 정규식으로 분류. 정규식 기반 수치는 **추정 분류**이며 사람 라벨이 아니다.

### 6.2 추가 조사

| 항목 | 결과 |
|---|---|
| 구조화/비정형 비율 | 1,677건 전부 재료 배열(key/name/group/amount_text) + 단계 배열(seq/step_key/instruction/depends_on) 구조. 단계 문장은 비정형 자연어 |
| 파싱 실패 분량 예시 | `½개` 33, `1과1/2큰술` 24, `½컵` 15, `¼개` 12, `1과1/2컵` 10, `한줌` 10, `⅓개` 9, `훈제연어, 120g` 4, `녹말가루 10g, 물 10g` 3, `2×1cm` 4 |
| 단위 상위 | g 11,143, 개 1,343, 큰술 1,269, 작은술 446, 컵 423, 장 262, Ts 169(=큰술 표기 변형), 마리 155, T 93, ts 34 |
| 중복 재료 키 | 0 레시피 |
| 위험 재료(육류·어패류, 가루·소스·젓갈 제외) | 786/1,677 (46.9%) |
| 위험 재료 있는데 가열 동사 미검출 | **80건**(예: 오징어순대, 연어샐러드, 참치김밥, 초계샐러드) → 코드상 `RAW_FOOD_WITHOUT_HEAT` error → BLOCKED [예상] |
| 달걀만 있고 육류·어패류 없음 | 145건 → 중심온도 게이트 없음 [예상] |
| 가공식품 단어(참치캔·햄·어묵·훈제 등) | 116건 → 위험 판정 오분류 가능 [추정] |
| 가전 사양 | 76모델(인덕션 33, 전자레인지 23, 오븐 13, 하이브리드 7). `verified_on` 0, `thinq_api_status=unverified` 76. 온도 범위 키(`oven_temp_c`) 4모델뿐 |
| 공식 가이드 파일 | 2계열(BEF3WWQT/BEF3WBQT, MLJ39KR/ER/PR/HW). 카탈로그에 BEF3WWQT 행은 없음 |
| 사용자 등록 가전 | 8건(BEF3WBQT 7, BEF3AMB4 1) → BEF3AMB4 사용자는 가이드 없음 |
| 외부 레시피 저장 | DB에 쓰지 않음. `ext-` 해시 ID, URL·본문 SHA-256만 보관 | 
| 메뉴별 사전 정의 데이터 | 검수 레시피 0, 검수 가전 규칙 0, `sessions.py:11` 데모 C0 메뉴 2개(`rcp_curry_v1`, `rcp_karaage_v1`, 구 C0 경로 전용) |
| 공통 규칙 데이터 | `safety_rules.json` 1개(식약처 6대 요령) |
| LLM 생성 결과 저장·재사용 | 요청 내 캐시만(`runtime.cache`). 동일 레시피 재요청 시 LLM 재호출. 생성 결과는 세션 SQLite에만 남고 재사용 안 함 |
| 동명 레시피 | `카레라이스`가 MF-8-v1, MF-8-v2 두 버전으로 존재(v2는 12/10 생성) → 어느 버전이 선택되는지 Recognition 정렬에 의존 [추정] |

### 6.3 정보 출처 추적 (자동 생성 경로)

| 계획 정보 | 원본 레시피 | 사용자 입력 | DB·제품 사양 | 공통 규칙 | LLM 생성·추정 | 출처 기록 |
|---|---|---|---|---|---|---|
| 기준 인분 | ● DB 값 | ● 미기재 시 | — | — | ✕ 금지 | `base_servings.origin` SOURCE/USER_CONFIRMED/UNKNOWN |
| 재료 분량 | ● amount_text | — | ● `amount_verified` 쌍 | — | ✕ 수치 폐기 | `calculation_trace` |
| 추가 재료 | ● 단계 인용 | — | — | — | ● 인용 제안 | `quote`, `source_step` |
| 조리 시간 | ● 원문 숫자 | — | — | — | ● AI 추정 | `time.origin` SOURCE/AI_ESTIMATED |
| 필요 도구 | △ 원문 언급 | — | — | — | ● 도구명 | **출처 구분 없음**(전부 LLM 제안) |
| 조리 순서 | ● source_step | — | — | — | ● 분해 | `source_step` |
| 가전 설정 | ● 원문 온도·시간·불 세기 | ● 등록 가전 | ● 공식 가이드 JSON | — | ✕ | `appliance_guidance` 상태·근거 코드 |
| 완료 조건 | ● 인용 일치 시 | — | — | — | ● 관찰 제안 | `completion_origin` SOURCE/AI_SUGGESTED |
| 안전 조건 | — | — | — | ● safety_rules.json | ✕ 금지 | `source_url`, `checked_on`, 규칙 버전 |

**검증된 데이터로 잘못 취급될 수 있는 구조**: (1) DB `base_servings`는 `checked_on=null`·`imported`여도 `SOURCE`로 표시(`autogen.py:322`). (2) 도구 목록은 원문 근거와 LLM 추론이 구분되지 않음. (3) `READY`는 정적 검증 통과일 뿐인데 앱에서 "조리 시작 가능"으로만 노출됨(Playground는 경고 문구 있음).

---

## 7. 범용 자동 생성 능력

| # | 질문 | 답 | 근거 |
|---|---|---|---|
| 1 | 신규 DB 레시피를 메뉴별 코드 없이 처리? | 예 | `autogen.py`에 메뉴명 분기 0건(grep: 카레·가라아게 하드코딩은 `repository.find_demo_recipes`, `sessions.RECIPES` 구 경로만) |
| 2 | 비정형 레시피를 실행 구조로 변환? | 조건부 예 | 단계 문장 → 작업. 단 원문 단계 전부·재료 전부를 커버해야 통과 |
| 3 | 재료·시간·도구·순서 자동 생성? | 예(시간 대부분 AI 추정) | 6.3 |
| 4 | 메뉴별 Fixture 없으면 실행 불가? | 아니오 | 자동 생성은 curated 조회 생략(`nodes.py:43`) |
| 5 | Cooking Policy 없는 메뉴 제한? | 아니오 | 생성 정책 v1을 Cooking이 재구성 검증(`cooking/validator.py:65-91`) |
| 6 | 공통 작업 유형·규칙 활용? | 부분 | 5종 액션 + 정규식, 육류·어패류 규칙 |
| 7 | 메뉴명 하드코딩? | 자동 생성 경로 없음 | 1번 |
| 8 | 새 조리법·가전 유형 추가 시 수정 모듈 | 가열 동사 정규식(`autogen.HEAT`, `guidance.CATEGORY_PATTERNS`), `safety_rules.json`, `parallel.COOKWARE/OVEN_WORD`, 가이드 JSON, `autogen_models` 액션 Literal | 정규식이 여러 파일에 분산(중복 정의: `autogen.HEAT` vs `guidance.GENERIC_HEAT`) |
| 9 | 외부 레시피 실행 조건 | 현재 없음(미리보기만) | `app_planning.py:92` |
| 10 | 자동 생성 vs 사전 검증 계획 실행 조건 | 자동 생성: READY + 생성 정책 재구성 통과. 검수: `cooking-policy/v1` 검수 번들 필요(현재 0건) | `cooking/validator.py:93-120` |

### 7.1 자동 생성·사전 정의 의존성

| 기능 | 현재 생성 방식 | 메뉴별 사전 정의 필요 | 공통 규칙 적용 | 신규 메뉴 확장 시 제한 |
|---|---|---|---|---|
| 작업 분해 | LLM + 원문 대조 | 불필요 | 가열·손질 정규식 | 정규식 밖 동사(쪄·데워 등) 누락 |
| 분량 | Python 파싱 | 불필요 | Decimal 환산 | 유니코드 분수·대분수 |
| 기준 인분 | DB/사용자 | **데이터 필요**(사전 정의라기보다 레시피 메타데이터) | — | 1,674건 누락 |
| 위생·안전 | Python 규칙 | 불필요 | 육류·어패류 단어 목록 | 달걀·비가열·가공식품 |
| 가전 안내 | 공식 가이드 | **모델별 가이드 필요** | 사용 범주 정규식 | 가이드 없는 70모델 |
| Cooking 정책 | 코드 생성 | 불필요 | 3종 확인 코드 | 관찰 판정 기준 부족 |

### 7.2 대표 레시피 경로 (코드상 예상 동작)

| 유형 | 예시 Recipe ID | 경로 | 예상 결과 |
|---|---|---|---|
| 사전 정의 대표 메뉴 | MF-8-v1(DB 기준 4인분) | resolve → generate → validate | LLM 제안 통과 시 READY, 실패 시 LIMITED(작업0) [과거: READY 다수] |
| 일반 DB 레시피 | MF-202-v1 쇠고기무국 | 동일 | 기준 인분 null → `BASE_SERVINGS_UNKNOWN` → **LIMITED(작업 생성)**. 사용자 기준 인분 입력 시 READY 가능 |
| 기준 인분 누락 | FS-571-v1 연어오븐구이 | 동일 | LIMITED, 원본량 유지 |
| 비정형(복합 분량) | FS-121-v1 등(`1과1/2` 포함) | 동일 | 해당 재료 `QUANTITY_NOT_NUMERIC` 안내(CONDITIONAL, issue 아님) → 그 재료만 원문량 유지, 판정 영향 없음 |
| 외부 웹 레시피 | `ext-…` | `/v1/menu-plans` → plan_menu → generate | 미리보기, `executable=false` |
| 비가열 | FS-1042-v1 시저 샐러드 등 | 동일 | 위험 재료 없으면 위생·온도 게이트 없이 READY 가능. 닭가슴살·연어 등 포함 + 가열 동사 없으면 **BLOCKED**(RAW_FOOD_WITHOUT_HEAT) |
| 가열 안전 필요 | MF-113-v1 낙지볶음 | 동일 | 어패류 85℃/60초 게이트 |
| 복합·병행 | MF-8-v1 + maff-chicken-karaage-v1 | 2메뉴 → `plan_parallel` | 메뉴당 LLM 1회, **수정 호출 여유 없음**(recipe_calls=2) → 한 메뉴만 실패해도 전체 LIMITED |

---

## 8. READY/LIMITED/BLOCKED 판정 구조

### 8.1 판정 규칙 (`validator.py:74-82`)

1. issue 중 `severity ∈ {error, system}`가 있거나 작업 0개 → (작업 0개이고 모든 issue가 limitation이면 **LIMITED**) 아니면 **BLOCKED**
2. `data_mode=fixture` 또는 issue가 1건이라도 있으면 → **LIMITED**
3. 그 외 → **READY** (`CookingPlan.readiness`가 READY면 issue 0건을 재강제, `schemas.py:299-306`)

### 8.2 주요 사유 코드

| 상태 | 대표 코드 | 발생 위치 |
|---|---|---|
| BLOCKED | INVALID_INPUT, RAW_FOOD_WITHOUT_HEAT, INVALID_DAG, RESOURCE_CAPACITY, CROSS_RECIPE_HYGIENE_UNRESOLVED, GENERATED_STEP_COVERAGE, ORIGINAL_QUANTITY_MISMATCH, SAFETY_MEASUREMENT_MISSING, CROSS_CONTAMINATION_*, CATALOG_UNAVAILABLE(system) | nodes, autogen.validate_generated, scheduler |
| LIMITED(작업 있음) | BASE_SERVINGS_UNKNOWN, TOOL_RESOURCE_ALIAS, 그 밖의 limitation 전부 | autogen.compose_recipe, utensils |
| LIMITED(작업 0) | AUTOGEN_SOURCE_VALIDATION, AUTOGEN_RECIPE_SET, LLM_*, API_BUDGET_EXHAUSTED, EXTERNAL_DEADLINE, AUTOGEN_UNAVAILABLE | autogen.generate |

### 8.3 `start_allowed` 결정 주체

Agent는 `plan_status`만 낸다. **Backend**가 `AGENT_COOKING_ENABLED` + READY일 때 Agent Cooking 시작을 드라이런해 수락되면 true(`agent_cooking.py:48-63`). Cooking 쪽 `validate_plan`은 READY·live·issue 0·DAG·Stage·가전·정책 재구성을 다시 검사(`cooking/validator.py:131-155`). Planning과 Backend 판정 차이: Backend는 READY 결과를 추가로 거르기만 하고 LIMITED를 승격하지 않는다.

### 8.4 정보별 누락 처리

| 누락 항목 | 현재 처리 | 자동 생성 시도 | 추가 입력 요청 | 실행 차단 | 차단 근거 | 분류(지시서 기준) |
|---|---|---|---|---|---|---|
| 기준 인분 | 원본량 유지, limitation | ✕ | ○(새 세션만) | ● LIMITED | `autogen.py:200-201` | 사용자 추가 입력 |
| 재료 분량 | 원문 유지 + CONDITIONAL 안내 | ✕ | ✕ | ✕ | 안내만 | 제한적 조리 가능 부가 정보 |
| 필요 도구 | LLM 제안. 빈 목록이면 TOOL_MISSING → 전체 폐기 | ● | ✕ | ● LIMITED(작업0) | `autogen.py:150` | 자동 생성 가능 — **과잉 차단** |
| 세척·위생 작업 | 위험 재료 시 코드 생성 | ● | ✕ | 누락 시 BLOCKED | `autogen.py:477-484` | 안전 필수 |
| 조리 시간 | 원문 → AI 추정 → 없음 | ● | ✕ | ✕ | — | 부가 정보 |
| 작업 의존성 | 원문 순서 직렬 강제 | ● | ✕ | 순환 시 BLOCKED | `scheduler.py` | 자동 생성 가능 |
| 가전 설정 | 안내 문구, 설정값 없음 | ● 안내만 | ✕ | ✕ | — | 근거 있는 공통 규칙으로 보완 |
| 완료 조건 | 원문 인용 또는 AI 관찰 제안(필수 필드) | ● | ✕ | 빈 값은 스키마 거부 → 전체 폐기 | `autogen_models.py:24` | 자동 생성 가능 |
| 사진 확인 기준 | 후보만, 필수 아님 | ● | ✕ | ✕ | — | 부가 정보 |
| 안전 조건 | 위험 재료 시 중심온도 게이트 | 코드 생성 | ✕ | 게이트 누락 시 BLOCKED | `autogen.py:464-471` | 안전 필수 |

### 8.5 필수 분석

**(1) 실제 조리가 가능한데 부가 정보 부족으로 차단되는 조건**

| 조건 | 결과 | 근거 |
|---|---|---|
| 작업 1개라도 도구 목록이 빈 경우 | 계획 전체 폐기(LIMITED, 작업 0) | `autogen.py:150,388` · [과거] 가라아게 1/4 |
| 원문 단계 표현이 정규식과 어긋남(예: "끓이다가"가 없는 단계에 LLM이 COOK을 둠 → 코드가 OTHER로 재분류 후 `COOKING_OPERATION_MISSING`) | 수정 1회 후에도 남으면 전체 폐기 | `autogen.py:82,156-166` |
| 기준 인분 미기재(DB 99.8%) | 작업이 만들어져도 LIMITED, 조리 시작 불가 | `validator.py:80` |
| limitation 성격의 코드 1건(TOOL_RESOURCE_ALIAS 등) | READY 불가 | `validator.py:80` |
| 위험 재료가 있지만 가열 동사가 정규식에 없음(쪄서·데워 등) 또는 원래 비가열 조리(연어샐러드·훈제) | BLOCKED | `autogen.py:21,302` · SQL 80건 |
| 두 메뉴 동시 계획 | 수정 호출 예산 0 → 1회 오류로 전체 폐기 | `autogen.py:44-48`, `detailed_planning.py:36` |
| 60초 예산 근접 | [과거] 20~49초, 지연 시 EXTERNAL_DEADLINE | 통합 보고서 4절 |

**(2) 필수 안전 조건이 누락되었는데도 허용될 가능성**

| 조건 | 결과 | 근거 |
|---|---|---|
| 달걀 단독 요리(145건)·두부·유제품 등 비육류 위험 | 중심온도 게이트 없이 READY 가능 | `safety_rules.json` 대상 단어 |
| 위험 재료명이 목록에 없음(예: 차돌·갈비·목살·안심 단독 표기·관자·꼬막·바지락·주꾸미 등) | 게이트 없이 READY 가능 [추정, 표본 확인 필요] | `safety_rules.json` terms, 부분 문자열 매칭 |
| 재료명이 "소스·가루·육수" 포함 단어로 제외 처리(예: "닭가슴살 육수용") | 위험 재료 누락 가능 [추정] | `autogen.py:183-184` |
| 생고기 손질 후 칼·도마가 아닌 도구(가위·집게·볼)로 교차 사용 | 세척 강제 대상 아님 | `autogen.py:282`(knife·board만) |
| 가열 시간·화력이 AI 추정값 | 조리 판단에 사용 가능하나 중심온도 게이트가 최종 방어 | 설계상 의도 |
| 알레르기 | Planning에 입력 없음 | P02 |

### 8.6 실패 전파

| 질문 | 답 |
|---|---|
| 해당 기능만 실패? | 아니오. 자동 생성 경로는 작업 하나의 검증 실패가 레시피 전체(다중 메뉴면 계획 전체) 실패 |
| 다른 정상 결과도 제거? | 예. `cooking_tasks=[]`, `ingredients=[]`, `stages=[]`(`autogen.py:390-392`). 재료 환산 결과조차 사라짐(limited 노드의 참고 재료도 생성되지 않음) |
| 계획 전체 폐기? | 예 |
| 부분 결과 반환? | `recipe_analysis.errors`에 오류 코드만 |
| 재시도·추가 입력? | 같은 요청 내 수정 1회. 사용자는 replan으로 같은 요청을 다시 보내야 함(LLM 결과 변동에 의존) |
| 원인 전달 | 코드(`AUTOGEN_SOURCE_VALIDATION`)와 일반 문구 "자동 생성 근거 검증을 통과하지 못했습니다"뿐 → 사용자가 무엇을 하면 되는지 알 수 없음 |

---

## 9. LLM과 코드의 역할 분리

### 9.1 기능별 처리 주체

| 기능 | 처리 주체 | 모델·함수 | 입력 | 출력 | 검증 방식 | 문제점 |
|---|---|---|---|---|---|---|
| 레시피 분석 | LLM | `PLANNING_LLM_MODEL`(현 운영값 gpt-6.1-terra[과거 문서]) / `propose` | 공개 레시피 JSON | `ProposalBatch` | Pydantic strict + `proposal_errors` | 하나의 호출이 모든 작업을 책임 |
| 재료·분량 추출 | 코드 | `resolve_catalog_quantity`, `parse_quantity` | DB 재료 | Decimal·단위 | 재계산 대조(`validate_generated`) | 파서 범위 |
| 인분 계산 | 코드 | `scale_ingredient` | 기준·목표 | 환산량 | `validate_calculations`(검수 경로만) | 자동 생성 경로는 원문 대조만 |
| 취향 반영 | 코드 | 안내 문구 | preferences | notice | — | 실질 변경 없음 |
| 재료 대체 | 없음 | — | — | — | — | 미구현 |
| 도구·준비 | LLM 도구명 + 코드 | `tool_identity`, `prepare_tools` | 제안 도구 | Tool, 준비 작업 | 빈 목록 금지 | 원문/추론 미구분 |
| 조리 단계 | LLM + 코드 | `compose_recipe` | 제안 | CookingTask | 원문 커버리지·동작 대조 | 전부-아니면-전무 |
| 가전 설정 | 코드 | `plan_appliance_guidance` | 작업 문장, 모델 | 안내 상태 | 공식 가이드 | 2계열만 |
| 타임라인 | 코드 | `schedule`, `plan_parallel` | DAG | Stage | `validate_structure` | 단일 메뉴 직렬 |
| 안전 판단 | 코드 | `risk_rule`, 게이트 | 재료명 | 위생·온도 작업 | `validate_generated` | 단어 목록 |
| 최종 검증 | 코드 | `validate_plan`, `classify` | 전체 | 상태 | Backend·Cooking 재검증 | limitation 과민 |

### 9.2 LLM 호출 구조

| 항목 | 결과 |
|---|---|
| 모델·환경 변수 | `PLANNING_LLM_MODEL`(없으면 `LLM_MODEL_NOT_CONFIGURED`), `OPENAI_API_KEY`. 문장 의도 분석(Recognition)도 같은 변수를 읽음[과거 문서] |
| 실제 프롬프트 | `autogen_models.PROMPT`(작업 제안·수정 공용). 구 경로 `RECIPE_PROMPT`, `EVIDENCE_PROMPT`는 앱 경로 미사용 |
| 계획당 호출 | 단일 메뉴 1~2회, 2메뉴 2회(수정 불가). Backend 예산 `llm_calls=2, retries=0, 60초` |
| 출력 상한 | `max_completion_tokens=8000`, 작업 최대 50개 |
| 구조화 출력 | OpenAI strict JSON Schema + Pydantic 재검증 |
| 재시도 | 스키마 오류는 재시도 없음, 의미 오류는 수정 호출 1회 |
| LLM OFF | 자동 생성 불가 → `AUTOGEN_UNAVAILABLE` LIMITED(작업 0) |
| 재사용 | 요청 내 캐시만. 레시피 지문(`autogen:<sha256>`)은 있으나 요청 간 캐시 없음 |
| 과부하 | 한 호출이 분해·도구·시간·완료 조건·의존·추가 재료를 모두 생성 → 한 필드 오류가 전체 재생성·폐기로 이어짐 |
| 중복 호출 | 동일 레시피 반복 요청 시 매번 신규 생성(결과 변동 원인) |

**구조 분류**: "LLM 분석과 코드 처리 혼합" 중 **단일 LLM 호출 중심**. 장점: 호출 수·지연 예측 가능, 코드가 수치·안전 소유. 문제: 기능별 품질 측정·부분 수정·부분 채택이 불가능하고 출력 변동이 그대로 READY 변동이 됨. 확장성: 작업 수가 많은 레시피·2메뉴에서 토큰·지연이 비례 증가.

**LLM에 위임된 판단**: 작업 액션 분류(COOK 여부는 코드가 재검사), 작업 간 의존(코드가 직렬로 덮어씀), 도구 필요성, AI 예상 시간(검증 없음), 완료 조건(원문 인용이 아니면 AI 관찰로 표시). 계산·안전 판단 위임은 없음[확인].

---

## 10. 기능별 상세 분석

### 10.1 인분 및 분량 조절
- 기준 있음: 선형 환산(분수 표시 `display_text`), 원문 "약" 유지. 기준 없음: 원문량 유지 + LIMITED. 정성량: 수치화 안 함. 시간·화력: 비례 계산 없음 [확인].
- 모든 메뉴 인분 선택 가능 여부: 목표 인분 1~4는 모든 메뉴 선택 가능. **기준 인분 미기재 메뉴는 사용자가 원본 인분을 골라야 READY 가능** → 원인 구분: 데이터(DB 99.8% 누락) > Backend(replan 미지원) > Frontend(단일 메뉴만 입력) > Agent(정상 동작).

### 10.2 취향 반영
- 기본 취향/이번 조리 취향 구분 없음. spicy/salt 3단계만. 재료량·단계·가전 설정 변경 0 — **안내 문구 변경만 존재**. 검수 경로의 `preference_rules`는 데이터 0건.

### 10.3 식재료 및 도구
- 보유 재료 전달·반영, 사진 미확인 재료, 대체: 미구현. 필요 도구와 보유 도구 구분 없음(capacity 기본 1, "실제 보유 확인을 대신하지 않습니다" 문구). 세척은 위험 재료 + 칼·도마에 한정.

### 10.4 LG 가전 맞춤
- 등록 가전 조회(소유자 범위) 정상. 매칭은 모델 코드 → 공식 가이드 파일. 설정값은 출처(원문 숫자)가 있을 때만 VALIDATED, 원문 불 세기 표현은 숫자로 바꾸지 않음(근거 있는 보수 정책). 설정 적용은 사용자 승인 + Mock만. 실제 ThinQ 미연결.

### 10.5 조리 단계 자동 생성
- 액션 5종(PREP/COOK/WAIT/SERVE/OTHER) + 코드 추가 작업(도구 준비, 위생, 세척, 중심온도). 원문 의미·순서 유지는 `source_step` 커버리지로 강제. 완료 조건·시간은 출처 표시.

### 10.6 병행 조리
- DAG·순환·선행 누락: 완료. ACTIVE/PASSIVE/MONITORED/CHECK 구분. 단일 메뉴는 원문 순서 직렬 + 대기 분리만, LLM의 독립 분기 제안은 `tasks[-1]` 강제 연결로 사라짐(`autogen.py:237-238`, 주석 "PR-4 may establish independent branches"는 미구현).
- 복수 메뉴: Agent는 2메뉴 병행 지원, Backend `CreateSession.recipe_ids ≤ 2`로 계약상 가능, 세션 저장도 레시피 목록 보존. **Flutter는 기준 인분 입력을 단일 메뉴(`recipes.single`)에서만 지원** → 2메뉴 실사용 경로 미검증.

### 10.7 Cooking 실행 정책
- Planning이 `generated-cooking-policy/v1` 생성, Cooking이 계획 기록과 대조해 재구성(플래그를 신뢰하지 않음). 사진은 선택, 안전 단계는 사진 불가. 정상·보정·판단 불가 판정 기준과 허용 보정 범위는 Planning에서 생성하지 않음(관찰 후보의 `allowed_extension=null`). 정책 미존재 메뉴도 생성 정책으로 실행 가능 → **사람이 메뉴별 정책을 쓰지 않아도 조리 가능**[확인].

---

## 11. 기능별 독립 검증 가능성

| 기능 | 독립 함수·모듈 | 독립 실행 | 테스트 | LLM 의존 | 입출력 확인 | 개선 영향 범위 |
|---|---|---|---|---|---|---|
| 분량 파싱·환산 | `quantity.py` | ● | 27 | 없음 | ● | 작음 |
| 원문 대조 검증 | `proposal_errors` | ● | 26(autogen) | 입력만 | ● | 중간 |
| 위생·안전 게이트 | `compose_recipe` 내부 | △(조립과 결합) | autogen 일부 | 제안 필요 | △ | 큼 |
| 도구 정규화 | `tool_identity`, `prepare_tools` | ● | 간접 | 없음 | ● | 작음 |
| 스케줄 | `scheduler.schedule` | ● | 20 | 없음 | ● | 중간 |
| 병행 | `parallel.plan_parallel` | ● | 9 | 없음 | ● | 중간 |
| 가전 안내 | `plan_appliance_guidance` | ● | 12+115+18 | 없음 | ● | 작음 |
| 최종 판정 | `validate_plan`, `classify` | ● | graph 44 | 없음 | ● | 큼(전 기능) |
| LLM 제안 품질 | `propose` | △ | Fake 응답만 | ● | 원 응답은 `runtime.cache`에만 | — |
| 전체 그래프 | `run_planning` | ● | graph·phase3 | Fake | trace(노드 3개) | — |

- 인분 계산만, 가전 매칭만, 스케줄만, 최종 검증만 반복 입력: **가능**.
- 취향 반영 단독 확인: 의미 있는 출력 없음.
- 조리 단계 생성 vs 타임라인 분리: 함수는 분리 가능하나 `generate()`가 한 번에 실행해 그래프 trace에 중간 결과가 남지 않음.
- LLM 오류 vs 코드 오류 구분: `recipe_analysis.errors`가 제안 오류 코드를 남기지만 원 제안은 결과에 포함되지 않음(성공 시에도 원 LLM 출력 미보존).
- Streamlit Playground(`playground/planning_result.py`): 최종 결과·작업 표·안내·trace 확인 가능. 중간 제안·수정 전후 비교는 불가.
- 향후 필요한 테스트 인터페이스: (1) 저장된 LLM 제안 재생(replay) 입력 (2) 노드 단위 중간 산출물 (3) 정답 라벨 평가셋 러너.

---

## 12. Backend 및 Cooking 계약 분석

흐름: Recognition 결과 → 앱 메뉴 선택 → `POST /v1/sessions`(recipe_ids, servings, preferences, appliance_ids, guide_mode=detailed, auto_generate, base_servings) → Celery `process` → `detailed_planning.run` → Agent → Backend 계약 검증·`start_allowed` → SQLite 세션 `ready` → `start` → Agent Cooking.

| 데이터 | 생성 주체 | Planning 출력 | Backend 처리 | Cooking 사용 | 불일치·누락 |
|---|---|---|---|---|---|
| recipe_id | 앱 | `plan.recipes[].recipe_id` | 요청 집합 일치 검증 | 정책 매핑 | 세션 생성 시 레시피 **버전 미전달**(ID만). DB가 v2를 추가해도 ID가 다르므로 현재는 안전 |
| 기준 인분 | DB/사용자 | `recipe_analysis.base_servings` | None 제거만 | 미사용 | replan에서 변경 불가 |
| plan_status | Agent | 필드 | READY만 재검증 | READY 필수 | — |
| cooking_tasks·dependencies·stages | Agent | 필드 | 레시피 소속 검증 | DAG·Stage 재검증 | — |
| 생성 정책 | Agent | `recipe_analysis[]`(자유 dict) | 저장만 | 재구성 검증 | **타입 없는 자유 dict에 안전 정책이 실림**(Pydantic 미정의) |
| 가전 안내 | Agent | `recipe_analysis.appliance_guidance` | 전달 | 표시용 | 설정 명령은 Cooking이 거부 |
| capacities | Agent(병행) | `parallel_cooking.capacities` | `context_for`로 전달 | 자원 검증 | 단일 메뉴는 빈 dict |
| 외부 레시피 | Agent | 미리보기 | `executable=false` | 사용 불가 | 실행 계약 없음 |
| 재계획 | 사용자 | — | servings·preferences만 | — | base_servings 누락 |
| 중복 저장 | — | — | 멱등키·활성 세션 1개 제한 | — | — |
| 비동기 상태 | — | — | job status/stage, 305초 실행 만료, 상세는 재시도 없음 | — | — |

실제 불일치(코드 확인): replan의 기준 인분 누락, 외부 레시피 실행 경로 부재, 세션 요청에 레시피 버전 없음. 실행 검증이 필요한 사항: 2메뉴 세션 E2E, BEF3AMB4 등 가이드 없는 가전 사용자 흐름.

---

## 13. 기존 테스트 결과 및 신뢰성

### 13.1 실행

- 명령: `docker run --rm --network none -e APP_ENV=test -e DEMO_TOKEN_01=… -e DEMO_TOKEN_02=… -v <worktree>/backend:/src:ro oneshot-test sh -c 'cp -r /src /app2 && cd /app2 && python -m pytest -q -p no:cacheprovider agent/tests tests'`
- 격리 근거: 네트워크 차단(외부 LLM·Tavily·공유 DB 접근 불가), DB 환경 변수 미주입, 소스 읽기 전용, `conftest.py`가 `.env` 로딩 차단, Backend 저장소는 SQLite.
- 결과: **전체 959 passed / 1 skipped / 3 xfailed (45.3초)**. 스킵 1건은 `test_recommendation_migration`(전용 로컬 PostgreSQL 미설정, Planning 무관).
- Planning 관련 20개 파일: **498 passed / 0 failed / 0 skipped (19.1초)**.

| 파일 | 수 | 유형 |
|---|---:|---|
| test_graph | 44 | 그래프·판정(Fixture) |
| test_phase3 | 70 | 가전 엔진·근거·Mock |
| test_appliance_engine / integration / guidance / playground | 115 / 18 / 12 / 5 | 가전 규칙·안내 |
| test_autogen | 26 | 자동 생성(Fake LLM, 합성 레시피) |
| test_scheduler / test_quantity / test_parallel_cooking | 20 / 27 / 9 | 계산·스케줄 |
| test_repository_contract | 9 | 카탈로그 연결 실패 처리 |
| test_external_recipe / test_menu_flow / test_app_planning | 16 / 17 / 2 | 외부 레시피·메뉴 흐름(Fake) |
| test_cooking_generated_policy / test_cooking_contract | 15 / 26 | Cooking 계약 |
| test_playground / test_phase3_playground | 4 / 4 | Playground |
| tests/test_agent_cooking / tests/test_contract | 6 / 53 | Backend 계약 |

### 13.2 신뢰성

| 관점 | 평가 |
|---|---|
| 정상 입력 의존 | 아니오. 누락 도구·순환·안전 삭제·수치 주입·잘못된 인용 등 공격적 입력 포함 |
| 사전 정의 계획 사용 | 그래프·가전 테스트는 Fixture 레시피(`fixture-prep-a/b` 등) 사용 |
| 실제 자동 생성 결과 검증 | **아니오**. Fake Provider가 고정 제안을 반환 → LLM 품질·변동성은 테스트 대상 아님 |
| 계산 정확성 | 예(Decimal 기대값 고정) |
| 의미적 정확성(작업이 원문 의미를 지키는가) | 아니오(정답 라벨 없음) |
| 안전 위반 차단 | 예(게이트 삭제·순서 위반) |
| 범용성 | 아니오. 실제 DB 레시피 표본 테스트 없음 |
| 특정 레시피 과의존 | 단위 테스트는 합성 레시피, 과거 실측은 카레·가라아게 중심 |

**결론: 498건 통과는 코드 불변식이 지켜진다는 근거이며 LLM 자동 생성 정확도·범용 성공률의 근거가 아니다.**

---

## 14. 주요 문제점 및 원인

재현 구분: **R**=직접 재현(이번 SQL·테스트) / **C**=코드상 확인 / **P**=과거 실측 / **L**=실행 검증 필요한 잠재 문제

| ID | 분류 | 관련 기능 | 문제 현상 | 근거 | 원인 | 영향 | 심각도 | 구분 | 개선 후보 |
|---|---|---|---|---|---|---|---|---|---|
| PL-01 | DATA | P04·P12 | 기준 인분 누락 1,674/1,677 | SQL Q3 | 공공 API 원본에 인분 없음 | 사용자 입력 없으면 거의 모든 계획 LIMITED | Critical | R | 원본 인분 확보 절차·검수 데이터, 앱 입력 UX 강화 |
| PL-02 | VALIDATION·ARCHITECTURE | P03·P09 | 작업 하나의 오류로 계획 전체 폐기 | `autogen.py:388-392` | 제안 단위가 레시피 전체 | READY 변동(가라아게 LIMITED 1/4, 1/5) | Critical | C·P | 오류 유형별 국소 수정·코드 보완(예: 도구 빈 목록 기본값), 작업 단위 재요청 |
| PL-03 | VALIDATION | P12 | limitation 1건이면 READY 불가 | `validator.py:80` | 차단·안내 심각도 미분리 | 조리 가능 계획의 불필요한 차단 | High | C | 심각도 3단(blocking/conditional/info)과 시작 조건 분리 |
| PL-04 | SAFETY | P07·P11 | 안전 대상이 육류·어패류 단어 목록뿐 | `safety_rules.json`, SQL Q4(달걀 단독 145) | 위험 분류 체계 부재 | 위험 요리 게이트 누락 가능 | High | C·R | 데이터 기반 위험 분류(가금·달걀·조개류 등), 근거 문서 확장 |
| PL-05 | SAFETY·VALIDATION | P03·P11 | 위험 재료 + 가열 동사 미검출 80건이 BLOCKED 예상 | SQL Q4, `autogen.py:21,302` | 가열 정규식 누락(쪄·데워 등)·비가열 요리 미분류 | 정상 요리 차단, 비가열 생식 요리 판정 불가 | High | R(예상) | 가열 동작 사전 공통화, 비가열 위험 요리 정책 별도 |
| PL-06 | SCHEMA | P02·P06 | 보유 재료·도구·알레르기·조건 입력 없음 | `contracts.py:36-55` | 계약 미정의 | 대체·맞춤 불가, Recognition 조건 단절 | High | C | 입력 계약 확장(협의 필요) |
| PL-07 | INTEGRATION | P01 | 외부 레시피 실행 불가 | `app_planning.py:92` | 세션이 DB 재조회, 스냅샷 저장 계약 없음 | 미등록 메뉴 조리 0/6 | High | C·P | 외부 스냅샷 세션 계약(정책 결정 필요) |
| PL-08 | ARCHITECTURE | 전체 | 앱 경로가 단일 노드, 미사용 경로 다수 병존 | 3.2절 | 기존 검수 경로 위에 자동 생성 추가 | 관측·유지보수·테스트 어려움 | High | C | 자동 생성 경로를 노드 단위로 분해, 미사용 경로 정리 |
| PL-09 | LOGIC | P04 | 유니코드 분수·대분수 파싱 실패 | SQL Q6, `quantity.py:8` | 정규식 범위 | 해당 재료 환산 안 됨 | Medium | R | 파서 확장 |
| PL-10 | UX·LOGIC | P05 | 취향이 안내 문구뿐 | `autogen.py:316-317` | 규칙 데이터 없음 | 기획 기능 미충족 | Medium | C | 양념 역할 기반 조절 규칙(안전 하한 유지) |
| PL-11 | SCHEDULER | P10 | 단일 메뉴 원문 순서 직렬 강제 | `autogen.py:237-238` | 안전한 독립성 근거 부재로 보류 | 대기 시간 활용 제한 | Medium | C | 독립성 근거(재료·도구 비공유) 기반 분기 허용 |
| PL-12 | GENERALIZATION·DATA | P08 | 가전 가이드 2계열, 카탈로그 76모델 | SQL Q10, guides | 수동 수집 | 대부분 모델은 수동 안내 | Medium | R | 매뉴얼 코드 단위 가이드 확충(카탈로그 manual_code 73모델 보유) |
| PL-13 | INTEGRATION | P02·P12 | 재계획 시 기준 인분 변경 불가, Flutter 단일 메뉴만 입력 | `contracts.py:203`, `prototype_flow.dart:1004` | 계약 누락 | LIMITED 해소 경로 제한 | Medium | C | Replan 계약 확장 |
| PL-14 | PERFORMANCE | P03 | 계획 20~49초, 예산 60초 | 통합 보고서 | 단일 대형 호출+수정 | 시간 초과·사용자 대기 | Medium | P | 호출 분할·캐시·병렬 |
| PL-15 | TESTABILITY | 전체 | 생성 품질 평가셋·정답 없음 | `eval/` 비어있음 | — | 개선 효과 측정 불가 | High | R | Phase B 평가셋 |
| PL-16 | DATA | P09 | 시간 보유 31.5%, 완료 단서 5.4% | SQL Q8·Q9 | 원본 특성 | AI 추정 의존 | Medium | R | 추정값 근거·범위 표시 기준 |
| PL-17 | SCHEMA | P11·P12 | 안전 정책이 자유 dict(`recipe_analysis`)에 실림 | `autogen.py:419-423`, `schemas.py:288` | 기존 계약 보존을 위해 확장 필드 사용 | 계약 변경 탐지 어려움 | Medium | C | 타입 계약화 |
| PL-18 | ARCHITECTURE | P03 | 가열·손질 정규식이 여러 파일에 중복 | `autogen.HEAT`, `guidance.GENERIC_HEAT`, `parallel.OVEN_WORD` | 점진 추가 | 규칙 불일치 | Low | C | 공통 동작 사전 |
| PL-19 | SCHEMA | P02 | 목표 인분 1~4 | `contracts.py:38` | MVP 제한 | 5인 이상 불가 | Low | C | 범위 재검토 |
| PL-20 | DATA·SAFETY | P04 | DB 기준 인분이 출처 검증 없이 SOURCE 표시 | `autogen.py:196,322`, SQL Q1(checked_on null) | 출처 필드 미사용 | 잘못된 값이 원문 사실로 표시 | Medium | R | 기준 인분 출처·검수 메타데이터 |
| PL-21 | DATA | P01 | 동명 레시피 v1·v2 공존(카레라이스) | SQL Q1·Q4 | 12/10 v2 추가 | 선택 버전 불확실 | Low | R | 버전 선택 규칙 명시 |
| PL-22 | DOCS | — | 통합 기획서·D4·D5 저장소 부재, docstring 낡음 | 2.1·2.2절 | 문서 관리 | 기준 혼선 | Low | R | 기획서 반입 |

---

## 15. 유지·보완·재설계·제거 대상

| 기능·모듈 | 분류 | 판단 근거 | 영향 범위 | 선행 작업 | 개선 방향 |
|---|---|---|---|---|---|
| `quantity.py` | IMPROVE | 계산은 정확, 파싱 범위 부족 | 작음 | 파싱 실패 표본 라벨 | 유니코드·대분수·복합 표기 |
| `scheduler.py` | KEEP | 결정적·테스트 충분 | — | — | — |
| `parallel.py` | KEEP | 다중 메뉴 자원 모델 타당 | — | 2메뉴 E2E | — |
| `utensils.py` | KEEP | 세척 의존 검증 | — | — | — |
| `runtime.py` | KEEP | 예산·캐시·데드라인 | — | — | 요청 간 캐시는 별도 결정 |
| `llm/provider.py` | KEEP | strict schema·오류 분류 | — | — | — |
| `autogen.generate()` 단일 노드 | REDESIGN | 관측·부분 채택 불가(PL-02·PL-08) | 큼 | Phase B baseline | 제안→검증→조립→안전→도구→스케줄→정책 노드화, 작업 단위 실패 격리 |
| `autogen.proposal_errors` | IMPROVE | 규칙은 타당, 과잉 차단 일부 | 중간 | 오류 유형 통계 | 차단·보완 가능 오류 분리 |
| `risk_rule` + `safety_rules.json` | REDESIGN | 단어 목록 기반(PL-04·05) | 큼 | 위험 분류 근거 문서 | 데이터 기반 위험 분류·비가열 정책 |
| `validator.classify` | REDESIGN | 심각도 이분법(PL-03) | 큼(Backend·Cooking 계약) | 계약 협의 | 차단/조건부/정보 3단 |
| `PlanningRequest`/`CreateSession` | REDESIGN | 사용자 환경 입력 부재(PL-06) | 큼 | Backend·Frontend 협의 | 보유 재료·도구·조건 |
| `recipe_analysis` 자유 dict 계약 | REDESIGN | 안전 정책 타입 부재(PL-17) | 중간 | Cooking 협의 | 타입 계약 |
| 외부 레시피 실행 계약 | REDESIGN | 실행 불가(PL-07) | 큼 | 총괄 정책 결정 | 스냅샷 세션 |
| `appliance/guidance.py` | IMPROVE | 근거 정책 타당, 커버리지 부족 | 작음 | 가이드 수집 | 모델 확대 |
| 검수 경로 노드(customize·adapt_appliances·build_cooking_plan)와 `appliances.py`·`appliance/{calculate,rules,validate}` | MERGE/REMOVE | 운영 데이터 0건, 앱 미사용 | 중간 | 사용처 확인(Playground·테스트) | 자동 생성 경로에 필요한 부분만 통합 |
| `structure_recipe` + `recipe_parser` | MERGE/REMOVE | 구조상 READY 불가, LLM 1회 낭비 가능 | 작음 | `auto_generate=false` 호출자 확인 | 제거 또는 개발 도구로 격리 |
| `gather_evidence` + `evidence/*` | MERGE/REMOVE | 앱 경로 예산 0 | 작음 | 가전 가이드 확충 방식 결정 | 개발 시점 수집 도구로 이동 |
| `utensils`·도구 정규화(`TOOL_NAMES`) | IMPROVE | 별칭 15개 | 작음 | 도구 표기 통계 | 공통 도구 사전 |
| 단일 메뉴 직렬화 | IMPROVE | PL-11 | 중간 | 독립성 근거 | 조건부 분기 |
| 취향 반영 | IMPROVE | PL-10 | 중간 | 양념 역할 데이터 | 조절 규칙 |
| `detailed_planning.py` 어댑터 | KEEP | 계약 검증 견고 | — | — | replan 확장만 IMPROVE |
| Playground | KEEP | 결과 확인 가능 | — | — | 중간 산출물 표시는 노드화 후 |

집계: KEEP 7(scheduler, parallel, utensils, runtime, provider, detailed_planning 어댑터, Playground) · IMPROVE 6(quantity, proposal_errors, guidance, 도구 사전, 직렬화, 취향) · REDESIGN 6(generate 노드, 안전 규칙, classify, 요청 계약, 정책 계약, 외부 실행 계약) · MERGE/REMOVE 3(검수 경로·가전 계산 엔진, 구 구조화, 웹 근거).

---

## 16. 개선 후보 및 기술적 의존성

| 순서 | 후보 | 의존 | 비고 |
|---|---|---|---|
| 1 | Phase B Baseline 측정(현 구조 그대로) | 승인 | 개선 전 수치가 없으면 개선 효과 판단 불가 |
| 2 | 판정 심각도 3단 + 시작 조건 분리 | Backend·Cooking 협의 | PL-03 |
| 3 | 자동 생성 노드 분해·작업 단위 실패 격리 | 1 | PL-02·PL-08 |
| 4 | 위험 분류·가열 동작 공통 사전 | 근거 문서 | PL-04·05·18 |
| 5 | 기준 인분 확보(데이터·replan·다중 메뉴 입력) | 공유 DB 승인 절차 | PL-01·13·20 |
| 6 | 사용자 환경 입력 계약(재료·도구·조건) | 3, 협의 | PL-06, P06 |
| 7 | 외부 레시피 실행 계약 | 총괄 결정 | PL-07 |
| 8 | 가전 가이드 확충·취향 규칙·파서 확장 | 독립 | PL-09·10·12 |

---

## 17. Phase B Baseline 평가 계획

별도 문서 `docs/planning/planning-baseline-test-plan.md` 참고.

## 18. 미검증 사항 및 제한

| 항목 | 상태 | 이유 |
|---|---|---|
| 실제 LLM 자동 생성 성공률·정확도 | NOT_MEASURED | Phase A LLM 호출 금지 |
| 현재 기준 커밋의 카레·가라아게 READY 재현 | NOT_MEASURED | 동일 |
| 응답 시간·토큰 | NOT_MEASURED(과거 20~49초 참고만) | 동일 |
| 80건 BLOCKED 예상 | 코드상 예상 | 실제 LLM 제안이 가열 동사 판정에 영향 가능 |
| 달걀·기타 위험 재료 게이트 누락 | 코드상 예상 | 실행 안 함 |
| 2메뉴 Backend·Flutter E2E | 미검증 | 실행 금지 범위 |
| BEF3AMB4 사용자 흐름 | 미검증 | 동일 |
| Celery Worker 격리 실행 | 미실행 | 테스트는 Worker 없이 단위 수준. 공유 DB 쓰기 경로는 코드상 없음 확인 |
| D4·D5·통합 기획서 대조 | 불가 | 저장소에 없음 |
| SQL 정규식 분류 | 추정 분류 | 사람 라벨 아님 |
