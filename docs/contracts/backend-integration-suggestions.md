# backend/backend-integration.md 수정 제안

담당 김민님께 전달할 제안. 기준 main 6ad8321. [기존 문서](../../backend/backend-integration.md) 자체는 변경하지 않았다.

“안지성의 코드를 꽂는 곳”의 위치·모듈 설정 안내는 다음 문장으로 교체하는 것을 제안한다.

> 실제 Planning 구현 위치는 backend/agent/이며 모듈 경로는 agent.entrypoints다. 현재 Worker는 AGENT_MODULE의 run_plan(dict)을 직접 호출해 C0 PlanOutput으로 검증한다. 기본 모듈 app.services.fixture_agent는 기존 시연 경로다. Agent의 run_plan은 C0에서 상세 상태와 DAG가 손실되는 것을 막기 위해 PlanningContractNotSupported로 차단한다. 따라서 지금 AGENT_MODULE을 agent.entrypoints로 바꾸면 실제 연동이 완료되지 않는다.

> 새 내부 함수는 run_plan_detailed(data: dict, *, data_mode='live', runtime=None, repository=None, appliance_provider=None, capacities=None) -> dict다. 입력은 PlanningRequest, 출력은 contract_version=planning-3.0인 DetailedPlanningOutput이며 task_drafts=[], plan, plan_status, execution_trace를 반환한다. 입력·출력 JSON Schema와 실제/합성 예시는 [최종 연동 명세](planning-backend-integration.md)를 따른다.

> Backend 확장 계약/Job result Union, 상세 저장·조회, READY/LIMITED/BLOCKED 처리, ID/DAG·자원·소유권 검증, Worker Job 전체 예산을 먼저 연결한다. 운영 Docker는 현재 app/tests만 COPY하므로 Agent 소스·규칙과 SDK 의존성을 API·Worker 이미지에 포함하고 통합 검증한 뒤 모듈을 전환한다. LIMITED/BLOCKED와 Fixture를 completed Job이라는 이유로 조리 가능 상태로 만들지 않는다.

기존 사진/메뉴 함수 표에는 다음 보충 문장을 제안한다.

> agent.entrypoints의 run_photo_check/resume_photo_check/run_menu_recognition은 기존 Fixture 함수를 재사용하며 실제 Cooking/이미지 관찰 Graph가 구현된 것은 아니다. Backend의 공유 링크 분석은 별도 경로다. 상세 Planning을 기존 초안·사진 결과로 평탄화하지 않는다. 인증/체험자 토큰/사진 보존·동의/기존 재시도·세대 정책은 유지한다.

이는 문서 수정 제안이며 Backend 코드 변경이나 계약 합의를 대신하지 않는다.
