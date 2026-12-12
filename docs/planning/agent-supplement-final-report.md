# 원샷원쿡 Agent 보완 개발 최종 보고 (TASK 0~6)

작성 2026-12-12. 확인된 사실과 제안을 구분했다. 실제로 실행하지 않은 값은 NOT_MEASURED.

## 1. 핵심 요약

| 항목 | 결과 |
|---|---|
| 기준 | 스택 PR #146~#152 끝 `77cf1ec` (Planning 1단계 TASK1~7 WIP) |
| 작업 브랜치 | `claude/project-thread-7g93z5` (worktree `.worktrees/agent-g2`) |
| 커밋 | `df67857` 계약 문서, `63d215b` D-001·D-002, `d1dbc4e` G5·G15, `485b753` G2 카드, 그리고 보고 문서 커밋 |
| 계약 | `planning-step-card/v1` 초안(팀 합의 전) |
| 테스트 | `agent/tests tests`: **8 failed / 1031 passed / 1 skipped / 3 xfailed** (기준 `77cf1ec`: agent/tests 927 passed, 1 skipped, 3 xfailed) |
| 실패 8건 | 전부 D-002로 인한 Cooking validator·Backend 테스트 불일치. 다른 담당자 코드라 변경 요청서로 넘김 |
| 실제 API 호출 | 0건 (가짜 LLM만 사용). 비용 0 |
| 실제 서비스 연동 | NOT_MEASURED (Cooking 변경 전이라 쇠고기 계획은 세션 시작 불가) |
| PR | 만들지 않음(지시서: PR 직전까지 준비) |

## 2. TASK별 상태

| TASK | 상태 | 내용 |
|---|---|---|
| 0 | 완료 | 실제 코드·PR·Audit(`1b187c9`) 확인. #145는 main에 squash 병합(`c7ab52e`), #146~#152 스택 위에서 작업 |
| 1 | 완료(합의 대기) | `docs/contracts/planning-step-card-contract.md`, 전달 자료 `docs/planning/g2-contract-v1-delivery.md`(팀 메시지 4종, audit 반영 명령) |
| 2 | Planning 완료 / 연동 미완 | 익힘 단계: 측정 필수 → 사용자 익힘 확인(`DONENESS_CONFIRMED`, SAFETY_REQUIRED). 기준 온도는 참고값으로만 유지, 온도계 있으면 선택 팁. 고기·해산물 계획에서 확인 단계가 빠지면 Planning이 거부. Cooking 수신은 변경 요청 |
| 3 | 완료 | Recognition `allow_external` 기본값 False(`run_menu_request`, `resolve_menu_source`, `plan_menu`, `plan_menus`). 명시적으로 True일 때만 웹 검색. 재촬영 한도는 아래 3절 참고 |
| 4 | 완료 | `title`·`ingredients` 생산(자동 생성·검수 레시피 두 경로), 전용 테스트 22건 |
| 5 | 부분 완료 | 카드 필드 포함 계획이 Cooking에서 정상 시작(위험 식재료 없음) 확인. 위험 식재료 계획은 D-002 불일치로 거부되는 것 확인·문서화 |
| 6 | 완료 | 이 문서 |

## 3. 판단이 필요했던 지점

| 지점 | 판단 | 근거 |
|---|---|---|
| 재촬영 한도 3→2 | **코드 변경 안 함**, 테스트로 고정 | `check_rules.retake_limit()=3`은 사진 시도 횟수 = 최초 1장 + 재촬영 2회. D3 TC-E2E-04와 이미 같다. 2로 바꾸면 재촬영 1회가 되어 명세 위반. 설명 문구 정정은 한부용님께 제안 |
| Recognition 재료·완성 음식 사진 재촬영 | 횟수 제한 코드 없음 | Frontend가 처리. 이번 범위 밖 |
| Backend `MenuPlanRequest.allow_external` 기본 True | 변경 안 함 | Backend 소유 코드. Agent 함수 기본값만 False. 공통 계약 변경 여부는 확인 필요 |
| Cooking validator | 수정 안 함 | 다른 담당자 코드. 변경 요청서 작성 |
| 기존 세션 호환 | 카드 필드가 입력에 없으면 직렬화에서 생략 | Cooking `plan_hash`가 바뀌지 않음을 테스트로 확인 |

## 4. 실제 카드 JSON (가짜 LLM 출력, 원문 `docs/planning/g2-card-sample-output.json`)

```json
{"task_id": "unit-veg:cook", "label": "COOK", "title": "감자 볶기",
 "ingredients": [{"name": "식용유", "amount_text": null},
                 {"name": "감자", "amount_text": null},
                 {"name": "소금", "amount_text": "¼큰술"}],
 "instruction": "팬에 식용유를 두르고 감자와 소금을 넣어 볶으세요. 사용량: 식용유 원문량 미기재, 소금 ¼큰술"}
{"task_id": "unit-source:safety-core-temperature", "label": "SAFETY", "title": "속까지 익었는지 확인",
 "ingredients": [],
 "instruction": "쇠고기 속까지 충분히 익었는지 직접 확인하세요. 확인 방법: 1) 깨끗한 칼로 가장 두꺼운 부분을 갈라 보세요. 2) 겉면과 자른 가운데에서 모두 김이 오르는지 확인하세요. 하나라도 덜 익어 보이면 더 가열한 뒤 다시 확인하세요. 사진이나 겉색만으로 익었다고 판단하지 마세요."}
```

규칙 요약: 식용유는 원문 분량 없음 → null, 감자는 앞 단계에서 이미 계량 → null(재사용), 소금은 원문 단계 분량 1/2큰술 × 인분 비율 1/2 → ¼큰술, 후추 "약간"은 그대로. 제목 검사에 실패하면 null이고 READY 판정·instruction·task_id는 바뀌지 않는다.

## 5. 테스트

| 범위 | 결과 |
|---|---|
| 카드 전용 `test_planning_step_cards.py` | 22 passed |
| Recognition G5·G15 (`test_menu_flow.py`, `test_retake_limit_g15.py` 등) | 46 passed |
| 전체 `agent/tests tests` (`-W error::UserWarning`) | 8 failed, 1031 passed, 1 skipped, 3 xfailed |

실행 환경: Docker 이미지 `oneshot-test`, `--network none`, `APP_ENV=test`. 회귀 테스트 통과는 AI 정확도가 아니다.

| 미측정 | 상태 |
|---|---|
| 실제 LLM 제목 품질(검사 통과율, 의미 적합도) | NOT_MEASURED (유료 호출 승인 필요) |
| 실제 레시피 기반 분량 추출 정확도 | NOT_MEASURED |
| Backend·Flutter에서 카드 표시 | NOT_MEASURED (Backend 세션 필드 복사 전) |
| 응답시간·토큰 변화 | NOT_MEASURED (프롬프트 버전 `planning-extraction-3.2`로 올림, 제목 필드 추가) |

## 6. 변경 파일

| 파일 | 변경 |
|---|---|
| `backend/agent/planning/safety_check.py` | 측정 절차 → 익힘 확인 요구·안내 |
| `backend/agent/planning/autogen.py` | 확인 단계 생성·검증, 카드 생산 |
| `backend/agent/planning/cards.py` (신규) | 제목 검사, 분량 텍스트, 카드 생성 |
| `backend/agent/planning/schemas.py` | `StepIngredient`, `CookingTask.title/ingredients`, 호환 직렬화 |
| `backend/agent/planning/autogen_models.py`, `llm/provider.py` | 제목 제안 필드, 프롬프트 버전 |
| `backend/agent/planning/nodes.py` | 검수 레시피 경로 카드 |
| `backend/agent/planning/evaluation/runner.py` | 확인형 기준 읽기 |
| `backend/agent/recognition/menu_flow.py`, `menu_plan.py` | `allow_external` 기본 False |
| 테스트 | `test_planning_step_cards.py`(신규), `test_retake_limit_g15.py`(신규), `test_planning_thermometer.py`, `test_autogen.py`, `test_external_recipe.py`, `test_planning_phase1_fixes.py`, `test_menu_flow.py` |
| 문서 | 계약서, 전달 자료, 변경 요청서, 카드 샘플 JSON, 이 보고서 |

## 7. 승인·확인 필요

1. **Cooking validator 변경**: 한부용님 반영(또는 총괄 승인 시 대리 반영). `docs/planning/d002-cooking-backend-change-request.md`
2. **Backend 테스트 4건 갱신, 세션 카드 필드 복사**: 김민님
3. **G2 계약 v1 팀 합의**: 김민·김아현·한부용
4. **Backend `allow_external` 기본값**을 공통 계약에서도 False로 할지
5. **실제 LLM 호출 평가**(제목 품질) 진행 여부와 예산
6. **PR 스택**: 이 브랜치는 #146~#152 위에 쌓였다. 권장 순서는 스택 병합 → 이 브랜치를 PR로 제출. D-001 관련 내용(#149·#152의 측정 필수 부분)은 이 브랜치가 대체한다. 병합·리베이스는 승인 후

## 8. 사용자 실행 명령 (audit 저장소, 직접 커밋)

```powershell
git pull
```

```powershell
git add standard/parts/agent.md
```

```powershell
git commit -m "docs(agent): G2 조리 카드 계약 v1 초안 반영"
```

```powershell
git push
```

audit 저장소 경로는 이 PC에서 찾지 못했다. 붙여 넣을 문안은 `docs/planning/g2-contract-v1-delivery.md` 2절.
