# D-001·D-002 Cooking·Backend 변경 요청서

| 항목 | 내용 |
|---|---|
| 요청자 | Agent 개발(Planning) |
| 대상 | 한부용(Cooking `agent/cooking/validator.py`), 김민(Backend `tests/test_agent_cooking.py`, 세션 응답) |
| 기준 브랜치 | `claude/project-thread-7g93z5` (기준 `77cf1ec` 위 D-001·D-002·G5·G2 커밋) |
| 상태 | 요청. 다른 담당자 코드라 Planning 쪽에서는 고치지 않았다 |

## 1. 왜 필요한가

D-001·D-002 결정으로 Planning 자동 생성 계획의 익힘 단계(`<recipe>:safety-core-temperature`)는 더 이상 온도계 측정을 요구하지 않는다. 대신 사용자가 직접 익힘 상태를 확인하는 안전 확인을 낸다.

| 필드 | 이전 | 이후 |
|---|---|---|
| `task_policies[gate].confirmation_code` | `CORE_MEASUREMENT_REQUIRED` | `DONENESS_CONFIRMED` |
| `confirmation` | `SAFETY_REQUIRED` | `SAFETY_REQUIRED` (그대로) |
| `safety_requirements[0].kind` | `CORE_TEMPERATURE` | `DONENESS_CONFIRMATION` |
| `measurement_required` | `true` | `false` |
| `user_confirmation_required` | 없음 | `true` |
| 기준 온도 | `minimum_c`, `hold_sec` (측정 기준) | `reference_standard{minimum_c, hold_sec, source_url, checked_on, reference_only:true}` (참고용) |
| `satisfied_during_planning` | `false` | `false` |
| 온도계 보유 시 | 측정 필수 | 선택 팁만 안내(`thermometer_tip.required=false`) |

Planning 검증(`validate_generated`)은 고기·해산물이 있으면 이 확인 단계가 반드시 있어야 계획을 READY로 낸다(`SAFETY_CONFIRMATION_MISSING`). 안전 확인 자체를 빼지는 않았다.

## 2. 현재 결과 (실제 실행)

쇠고기 자동 생성 계획(가짜 LLM, API 호출 없음)을 `start_cooking_session`에 넣은 결과:

```json
{"code": "GENERATED_SAFETY_RULE_INVALID", "detail": "자동 생성 계획의 안전 측정 기준이 고정 기준보다 약합니다."}
```

위험 식재료가 없는 계획(감자볶음)은 새 카드 필드를 포함한 채 `SESSION_STARTED`로 정상 시작한다.

실패 테스트 8건(전체 `agent/tests tests`: 8 failed, 1031 passed, 1 skipped, 3 xfailed):

| 파일 | 테스트 | 원인 |
|---|---|---|
| `agent/tests/test_cooking_generated_policy.py` | `test_generated_plan_policies_are_rebuilt_and_bound_to_the_plan` | validator가 CORE_TEMPERATURE만 허용 |
| 〃 | `test_generated_plan_cooks_to_completion_only_with_a_measured_core_temperature` | 측정 완료를 전제로 한 시나리오 |
| 〃 | `test_measurement_is_refused_where_no_measurement_is_defined` | 〃 |
| 〃 | `test_snapshot_without_a_measurement_is_rejected` | 〃 |
| `tests/test_agent_cooking.py` | `test_ready_generated_plan_cooks_through_session_endpoints` | 세션이 `plan_failed` |
| 〃 | `test_agent_session_rejects_photo_and_unsupported_events` | 〃 |
| 〃 | `test_core_step_without_its_temperature_rule_cannot_start` | `CORE_MEASUREMENT_REQUIRED` 기대 |
| 〃 | `test_failed_next_step_start_stores_nothing` | 세션이 시작되지 않음 |

## 3. Cooking 변경 제안 (한부용)

`backend/agent/cooking/validator.py`

1. `GENERATED_CODES`에 `'DONENESS_CONFIRMED':'SAFETY_REQUIRED'` 추가.
2. `generated_policy`의 `safety_requirements` 반복문에서 아래 항목을 허용:
   - `kind=='DONENESS_CONFIRMATION'`
   - `user_confirmation_required is True`, `measurement_required is False`, `satisfied_during_planning is False`
   - `reference_standard.minimum_c >= floor_c`, `reference_standard.hold_sec >= floor_hold` (고정 기준보다 약하면 지금처럼 `GENERATED_SAFETY_RULE_INVALID`)
   - 이 항목은 `TaskPolicy.safety_requirements`에 넣지 않는다(측정 입력을 요구하지 않음). 대신 코드는 `DONENESS_CONFIRMED`.
3. 코드 결정: `CORE_TEMPERATURE` 항목이 있으면 `CORE_MEASUREMENT_REQUIRED`(진행 중 세션 호환), `DONENESS_CONFIRMATION`이 있으면 `DONENESS_CONFIRMED`, 둘 다 없으면 기존대로 `HYGIENE_CONFIRMED`/`STEP_OBSERVED`.
4. 그대로 유지할 것:
   - `:safety-core-temperature` 단계에 계획상 요구사항이 비어 있으면 `GENERATED_POLICY_MISMATCH` (안전 확인 누락 방지)
   - 확인 항목이 SAFETY 단계가 아니면 거부
   - `min_elapsed_sec==0`
5. 테스트 4건은 "측정 완료"가 아니라 "사용자 안전 확인(`safety_confirmed`) 후 완료"로 기대값을 바꾸고, 측정 입력이 와도 이 단계에서는 요구하지 않는지 확인.

사진·겉색만으로 익었다고 판단하지 않는다는 원칙은 Planning 안내 문구에 들어 있고, Cooking 확인은 사용자의 명시적 확인(TAP)이다. 사진으로 안전을 확정하는 경로는 만들지 않는다.

## 4. Backend 변경 제안 (김민)

`backend/app/services/agent_cooking.py`는 코드 변경이 필요 없다. `CORE_MEASUREMENT_REQUIRED`가 아닌 SAFETY_REQUIRED 확인은 이미 `safety_confirmed`를 요구하는 분기(`SAFETY_CONFIRMATION_REQUIRED`)로 간다.

| 위치 | 제안 |
|---|---|
| `tests/test_agent_cooking.py:125` 근처 | `CORE_MEASUREMENT_REQUIRED` 기대를 `DONENESS_CONFIRMED`로 바꾸고, 요구사항을 비운 변조 계획이 여전히 `plan_failed`인지 확인 |
| 나머지 3건 | Cooking 변경 후 다시 실행. 익힘 단계 완료 요청에 `safety_confirmed: true`를 보내도록 시나리오 수정 |
| 세션 `tasks[]` (선택, G2) | `title`, `ingredients`를 Planning `cooking_tasks[]`에서 그대로 복사. 기존 `label`(=Planning `instruction`)은 유지 |

## 5. 순서와 완료 조건

1. 팀이 D-001·D-002 반영을 확인한다.
2. 한부용: validator 변경 + Cooking 테스트 4건 갱신.
3. 김민: Backend 테스트 4건 갱신(필요 시 세션 카드 필드 복사).
4. 완료 조건: 같은 브랜치에서 `agent/tests tests` 전체 실패 0건, 쇠고기 자동 생성 계획이 Backend 세션에서 시작→익힘 확인→완료까지 진행.

진행 중 세션은 예전 계획(측정 코드)을 그대로 갖고 있으므로 CORE_TEMPERATURE 허용을 지우면 안 된다.
