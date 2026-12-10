# 계약 변경 요청: 가전 설정안의 작업·계획 연결과 전송 조건 (`appliance-binding/v1`, TASK-5)

- 요청 영역: Backend(세션·계획 저장, 가전 설정 전송 API), Cooking(사용자 승인 이벤트), Flutter(설정 확인 화면)
- 작성: Planning 1차 TASK-5. Planning 구현 완료(Agent 완료). 다른 영역은 수정하지 않았다.
- 현재 상태: **Backend 연동 미완료, 서비스 통합 미완료**. 기존 가이드·규칙 엔진(`agent/planning/appliance/guidance.py`, 공식 가이드 BEF3W*QT·MLJ39*)을 그대로 쓰고 결과에 연결 정보만 더했다. 제어 범위는 늘리지 않았다(오븐 MOCK 설정, 인덕션 수동 안내).

## 1. 세 가지 구분

`appliance_guidance.tasks[task_id].control`:

| 필드 | 뜻 |
|---|---|
| `settable` | 이 모델 공식 가이드로 이 작업의 설정을 안내할 수 있음 |
| `setting_verified` | 원문 값이 매뉴얼에서 설정 가능한 값으로 모두 확인됨(`status=VALIDATED`) |
| `auto_control` | 자동 전송 가능(오븐 + MOCK 명령이 있을 때만). 인덕션은 항상 `false` |
| `final_values` | 근거가 확인된 필드만. 근거 없는 숫자는 최종값으로 넣지 않음 |
| `manual_path_available` | 항상 `true`. 자동 설정이 실패·거절돼도 `manual_instruction`으로 조리 계속 |

## 2. 연결과 재검증

```json
"binding": {
  "version": "appliance-binding/v1",
  "task_id": "MF-202-v1:bake",
  "task_fingerprint": "6c1f...",
  "plan_fingerprint": "a93e...",
  "plan_version": null,
  "valid_while": "task_fingerprint and plan_fingerprint unchanged"
}
```

- `plan_version`은 Planning이 알 수 없어 `null`이다. **Backend가 계획 저장 시 채운다.**
- 계획이 바뀌면(인분·작업·순서 변경) `revalidate(bundle, tasks, details)`가 지문이 달라진 설정안을 `STALE`로 바꾸고 명령·최종값·자동 제어를 지운다.

## 3. 전송 조건 (`send_guarded`)

MOCK 전송은 아래가 모두 맞을 때만 수락한다. 하나라도 빠지면 거절하고 수동 경로는 그대로 둔다.

1. 명령에 `binding`이 있음(`UNBOUND_COMMAND`)
2. Cooking에서 사용자가 해당 단계 설정을 승인함(`COOKING_APPROVAL_REQUIRED`)
3. Backend가 세션·계획 버전·사용자 가전을 검증함(`BACKEND_VALIDATION_REQUIRED`)
4. 현재 계획의 지문이 명령의 지문과 같음(`STALE_PLAN_BINDING`)
5. 확인이 필요한 필드(시간·예열 등)를 사용자가 확인함(`USER_CONFIRMATION_REQUIRED`, 기존 규칙)

결과는 항상 `device_contacted=false`, `heating_started=false`다. 실제 ThinQ 상태 조회와 설정 전송 Mock은 구분하며 이번 범위에서 실제 전송은 하지 않는다.

## 4. 다른 담당자에게 필요한 변경 (승인 필요)

1. **Backend**: 계획 저장 시 `binding.plan_version`을 채운다. 설정 전송 API는 `send_guarded`를 호출하고 `cooking_approved`(Cooking 승인 이벤트), `backend_validated`(세션·가전 소유 확인), `current`(저장된 계획에서 다시 계산한 지문)를 넘긴다.
2. **Cooking**: 단계 진행 중 "이 설정을 보낼까요?" 승인 이벤트를 만든다. 거절·실패 시 같은 단계의 수동 안내를 계속한다.
3. **Flutter**: `control.final_values`만 확정값으로 보여 주고, 나머지는 "제안·직접 확인"으로 표시한다. `STALE`이면 설정 버튼을 숨긴다.

## 5. 테스트 (`backend/agent/tests/test_planning_appliance_binding.py`)

- 오븐 200℃는 검증, 시간 단위는 미확인 → `final_values`에 온도·모드만
- 승인·검증·지문·사용자 확인 중 하나라도 없으면 전송 거절, 수동 경로 유지
- 작업 문장이 바뀌면 `STALE`, 이전 명령은 `STALE_PLAN_BINDING`으로 거절
- 실제 계획 출력의 인덕션 설정안은 자동 제어 없음, 계획이 그대로면 재검증 통과
