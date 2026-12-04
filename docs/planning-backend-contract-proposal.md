# Planning ↔ Backend 계약 확장 제안 (미합의)

기준: 2026-12-04, `feat/agent-planning-1`. 이 문서는 제안이며 공통 Backend 모델, Worker, OpenAPI, Docker 및 운영 설정은 변경하지 않았다.

## 현재 계약과 차이

`app.schemas.contracts.AgentPlanInput`은 `recipe_ids` 최대 2개, `servings` 1~4, 레시피별 `spicy/salt`, `appliance_ids`와 Job 컨텍스트를 받는다. 내부 `PlanningRequest`는 같은 입력을 허용하며 Playground에서는 Job 컨텍스트를 생략할 수 있다. 도구 보유 수량은 개발 호출의 별도 `capacities` 인자로 제공한다. 운영에서는 권한 검증된 환경 스냅샷으로 전달하는 계약이 필요하다.

현재 `PlanOutput`은 `task_drafts` 1~64개만 허용하고 추가 필드를 금지한다. `Draft`에는 레시피 ID와 label만 있다. `app.services.jobs.apply()`는 초안을 받으면 Session을 바로 `ready`로 바꾼다. 기존 계약에 `plan` 또는 `plan_status`만 임의로 추가하면 Pydantic 검증이 실패하며, 기존 형태로 평탄화하면 수량·출처·DAG·제한 상태가 사라진다.

현재 세션 생성은 DB에 존재하는 모든 레시피를 허용하는 구조도 아니다. `app.services.sessions.RECIPES`의 `rcp_curry_v1`, `rcp_karaage_v1`만 받으며 두 ID는 실제 카탈로그에 존재하지 않았다. 독립 검수 레시피와 실제 DB 레시피 모두 운영 세션으로 연결하는 협의가 필요하다.

## 제안하는 응답

```python
# 합의 및 Backend 구현 전에는 적용하지 않는 예시
class PlanOutputV1(Model):
    contract_version: Literal["planning-1.0"]
    task_drafts: list[Draft]  # LIMITED/BLOCKED에서는 빈 배열 허용
    plan: CookingPlan
    plan_status: Literal["READY", "LIMITED", "BLOCKED"]
```

`CookingPlan`에는 `plan_schema_version`, 원본 레시피, 조정 재료, 도구, 설정 확장 결과, 작업 ID·의존성·자원 슬롯, Stage, 계산 근거, 출처, 검증 이슈, `data_mode`, `execution_ready`가 포함된다. Decimal은 JSON에서 문자열로 직렬화하며 알 수 없는 수량/시간/설정은 `null`이다.

다음 동작을 함께 합의해야 한다.

1. 정상 업무 결과인 LIMITED/BLOCKED도 Job은 `completed`로 기록할 수 있다. Session을 자동 `ready`로 변경하지 않고 조리 작업과 가전 명령을 생성하지 않는다. 실제 시스템 장애는 별도 오류 정책으로 처리한다.
2. READY를 적용할 때에도 `execution_ready`, `data_mode=live`, 전체 검증 결과와 schema version을 재검사한다. 사용자 승인이 출처 검증을 대신하지 않는다.
3. Backend가 task ID를 다시 발급하면 DAG, Stage, 도구 사용 단계, 세척/안전 참조와 가전 설정 참조를 모두 같은 매핑으로 변환한다. 단계 실행 가능 여부는 DAG 기준으로 검증한다. Stage를 전체 완료 대기 장벽으로 추가하지 않는다.
4. `required_resources`와 `resource_assignments`를 유지한다. 동일 자원 슬롯을 사용하는 작업은 DAG로 순차 보장한다. 보유 수량이 확인되지 않은 자원은 기본 1개로 보수적으로 계획하며, 없다고 확인된 자원은 0으로 전달한다.
5. 레시피 허용 정책, 권한 검증된 가전/도구 스냅샷, 독립 검수 레시피 적재·버전 관리, API/Worker의 동일 schema 버전을 정한다. 카탈로그 recipe ID 상세 SELECT의 향후 Backend 이전 인터페이스는 `get_original(recipe_id)`이다.
6. 공통 모델과 Job result Union, API 문서, apply 및 이벤트 실행 검증을 함께 수정하고 회귀 테스트한다. 배포 이미지의 Agent COPY와 의존성 연결은 이후 별도 작업으로 진행한다.

## 이번 Adapter의 동작

`agent.entrypoints.run_plan()`은 기존 `AgentPlanInput` 검증 후 내부 Planning을 실행한다. `to_backend_output()`은 상태와 DAG를 표현할 수 없는 C0에 대해 항상 `PlanningContractNotSupported`를 발생시킨다. 내부 READY도 C0 작업으로 평탄화하지 않는다. 현재 Worker에서 해당 모듈을 선택하면 `AGENT_CONTRACT_ERROR`로 처리되므로 운영 모듈 설정을 바꾸지 않아야 한다.

운영의 기존 `app.services.fixture_agent`는 그대로 유지했다. Menu Recognition 및 Photo/Cooking 진입점은 기존 Fixture 함수만 재사용한다. Playground는 공통 `run_planning()`을 직접 호출해 내부 결과를 확인한다. 이는 Backend 실행 통합 완료를 의미하지 않는다.

## Planning 2차 추가 제안 (공통 계약 미변경)

Agent 내부에는 구조화된 `CookingCondition`, 원본/정규화 가전 사양, 규칙 ID·버전, 호환성, 계산/후보/최종 설정, 설정별 검증 이슈, 선택 출처(`catalog/registered/fixture`)와 물리 기기·화구 자원을 추가했다. 수량 변경 시 가전 조리 분량은 검수된 `weight_ingredient_keys`의 g/kg 수량으로 계산한다. 확인되지 않은 분량에 원본 시간을 임의 비례 적용하지 않는다.

`candidate_setting`은 디버깅용이며 실행할 수 없다. `final_setting`은 live에서 조리 근거·모델별 사양·규칙·설정 단위 검증을 모두 통과한 경우에만 생성한다. Fixture는 계산이 맞아도 `FIXTURE_VALIDATED`, final_setting=null이다. final_setting이 있더라도 ThinQ 제어 검증을 의미하지 않으며 실행 유형은 manual, requires_user_approval=true이다.

운영 연계에는 신뢰할 수 있는 owner_id를 받는 `RegisteredApplianceProvider`와 사용자 소유/미삭제 가전 조회가 필요하다. C0에는 해당 소유자 컨텍스트가 없어 기본 실행 경로는 계정 가전 조회를 연결하지 않는다. Playground의 `catalog:MODEL` 선택은 개발용이며 사용자 등록으로 간주하지 않는다. 기기 전체 동시 사용 수와 화구 슬롯, 검증된 최종 duration_sec도 DAG와 함께 전달해야 한다.

공통 계약 확정은 Planning 3차 이후에 진행한다. 이번에는 Backend 스키마·Job 적용·세션·Worker·인증·토큰·기존 Fixture·운영 모듈·Docker/Compose·CI/CD를 변경하지 않았고 `PlanningContractNotSupported`를 유지했다.
