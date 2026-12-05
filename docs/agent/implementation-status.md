# Agent 구현 상태와 기존 설계의 차이

기준: main `6ad8321`(2026-12-05). 담당: 안지성. 이 문서는 구현 사실과 후속 협의 지점을 기록하며 Cooking 설계를 확정하지 않는다.

## 설계 자료의 출처 한계

요청된 D5-AGENT-DESIGN.md와 D5-IMPL-DETAIL-v1.3.md는 레포 및 상위 Docs 자료에서 찾지 못했다. 원본을 새로 작성하거나 검토본을 원본으로 이름 바꾸지 않았다. 따라서 두 원문과의 완전한 조항별 대조는 미완료다.

기존 미추적 D5-AGENT-DESIGN-REVIEW.md/BACKEND-ANALYSIS.md는 2026-12-03 main b051d39와 당시 PR13을 기준으로 한 검토안이다. 원문 내용은 수정하지 않고 `backend/.local/docs-archive/`에 보존했다. 검토본 스스로 D5 v1.2/§0-1/D6 원본 미제공을 밝힌다. 아래 비교는 이 검토본과 실제 코드에 한정한다.

## 구현된 Planning

| 경계 | 현재 사실 / 소스 |
| --- | --- |
| Graph | [graph.py](../../backend/agent/planning/graph.py): load_context/resolve_recipes/customize_recipes/prepare_tools/adapt_appliances/build_cooking_plan/validate_plan, limited/blocked, 선택 structure_recipe/gather_evidence. 단일 stream 실행 |
| State | [state.py](../../backend/agent/planning/state.py) PlanningState TypedDict: 요청/원본/정규화/계산/도구/사양/설정/작업/Stage/이슈/추적, recipe_analysis/evidence/events/supplements/previews/missing_fields. 사용자 환경과 capacities 분리 |
| 내부 모델 | [schemas.py](../../backend/agent/planning/schemas.py): PlanningRequest, CookingPlan(plan_schema_version=1.0), DetailedPlanningOutput(contract_version=planning-3.0). 전체 자료형은 [계약 스키마](../contracts/planning-contract.schema.json) |
| 공통 실행 | run_planning(request, *, data_mode='live', repository=None, capacities=None, appliance_provider=None, runtime=None) → (CookingPlan, trace). runtime=None은 외부 호출 없음 |
| C0 Adapter | [entrypoints.py](../../backend/agent/entrypoints.py) run_plan(data:dict)→dict: AgentPlanInput 검증 후 계획 실행, to_backend_output에서 항상 PlanningContractNotSupported. READY도 평탄화하지 않음 |
| 상세 Adapter | run_plan_detailed(data:dict, *, data_mode='live', runtime=None, repository=None, appliance_provider=None, capacities=None)→dict. live는 runtime 생략 시 외부 Provider 생성, fixture는 생성하지 않음. task_drafts=[]이며 Worker 미연결 |
| 가전 | [appliance/](../../backend/agent/planning/appliance/): normalize/rules/calculate/validate, [appliances.py](../../backend/agent/planning/appliances.py)의 Provider/공통 엔진. 계산 후보와 final을 분리, 소유자 검증 등록 Provider 지원. 제어/전송 없음 |
| 외부 예산 | [runtime.py](../../backend/agent/planning/runtime.py): 단일 호출 LLM≤3/recipe batch≤1/evidence batch≤1/일시 복구≤1/Search≤2/Extract≤2/URL≤3/60초. SDK 재시도0, 요청 내부 캐시. Job 전체 예산 없음 |
| 데이터 | backend/agent/recipes의 실제 검수 0, appliance 규칙 운영 검수 0, tests/fixtures는 합성 전용. fixture는 READY/final 불가. 실제 DB 76개 부분 사양을 검수로 간주하지 않음 |

## 현재 Backend 및 다른 Agent

Worker는 설정 모듈의 run_plan을 직접 호출하고 C0 PlanOutput을 검증한다. 기본 app.services.fixture_agent와 Docker(app/tests만 COPY)는 그대로다. C0에는 상태/DAG/출처·자원·빈 초안이 없어 상세 계약과 호환되지 않는다. 실제 연결 조건은 [최종 명세](../contracts/planning-backend-integration.md)를 따른다.

Menu Recognition은 Backend에 별도 공유 YouTube 링크 분석 경로가 있으나 backend/agent의 실제 Menu Recognition Graph는 구현되지 않았다. agent.entrypoints.run_menu_recognition은 기존 Fixture 재사용이다. 이를 모든 메뉴 인식이 없다는 주장이나 이미지 인식 완료로 해석하면 안 된다.

Cooking Graph는 구현되지 않았다. run_photo_check/resume_photo_check는 Fixture 재사용이며 실제 이미지 관찰·판단 규칙·interrupt/resume·영속 checkpointer·품질/안전 평가·조리 중 일정 보정은 없다. Playground 탭은 구현 완료 증거가 아니다.

## 이전 검토안에서 현재 사실로 쓰면 안 되는 부분

- “Agent 패키지/SDK/LangGraph가 없다”는 과거 진단은 Planning에 적용되지 않는다. agent/planning 및 OpenAI/Tavily/SDK 의존성은 구현됐다.
- 계획과 조리가 공통 cooking_core 패키지를 이미 공유한다는 구조는 목표다. 현재 계산 엔진은 agent/planning 내부에 있고 Cooking과의 공유 분리는 하지 않았다.
- “Planning은 LLM을 전혀 쓰지 않는다”는 경계는 변경됐다. 검수 데이터 계산은 Python, 원문 구조화·웹 문서 추출은 미검증 LLM이다. LLM은 설정 확정/검수 승격을 하지 않는다.
- snapshot_ref/C1 입력·DB 쓰기·체크포인터·영상/이미지 Provider·안전 rule evaluator·Backend 세대별 proposal 적용은 합의/후속 구현 사항이다. 실제 Planning 입력은 C0 형태와 서버 kwargs다.
- 검토본의 모델 후보, 임베딩 후보·차원, 계획 시간표·사진 TTL·재시도 목표치는 현재 운영 설정이 아니다. DB 실측 벡터는 1536차원이며 모델 표시값과 실제 생성 파라미터도 구분한다.

## Cooking 착수 전 필요한 인터페이스 협의

검증된 상세 plan/version, task ID와 task_revision 매핑, 모든 DAG/도구·세척·안전/설정·물리 자원 참조, 사용자 소유 환경과 immutable 레시피/규칙 스냅샷을 보존해야 한다. 사진 image_ref 접근·보존/동의, 관찰 출력과 최종 판단 분리, 질문/재촬영·동일 Job 재개·delivery 세대 fencing, timeout/재시도/Job 비용 예산, Backend만 업무 DB를 갱신하는 경계를 합의해야 한다.

구체적인 Cooking State/노드/판단 모델과 checkpoint 구현은 별도 개발 지시에서 정한다. 운영 READY 레시피·공식 가전 규칙·실조리 검증 데이터, 상세 Backend 계약 및 Agent 배포가 현재 남은 선행 과제다.
