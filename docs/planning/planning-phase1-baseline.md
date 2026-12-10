# Planning 1차 보완 개발 TASK-0 Baseline 결과

- 작성일: 2026-12-11
- 대상 코드: `main` 00583c3 + Planning 평가 도구(코드 변경 없음, 실행 표기 `00583c3+eval-tools`)
- 모델: 실행 환경변수 `PLANNING_LLM_MODEL`(gpt-6.1-terra), 프롬프트 `planning-extraction-3.1`, 안전 규칙 `cooking-safety/2026-12-08`
- 데이터: 공유 DB에서 읽기 전용 트랜잭션으로 받은 레시피 스냅샷 15건(개발 11, 독립 4, seed 20261211). 공유 DB 쓰기 0건
- 라벨: Claude 초안(`labels.json`, `human_reviewed=false`). 사람 검토 전이므로 라벨 기반 정확도는 참고값

## 1. 평가 종류 구분

| 종류 | 이번 실행 | 의미 |
|---|---|---|
| 새 실제 LLM 호출 | 15건(라이브 케이스) | 모델 응답 품질·지연(정확도 근거) |
| 같은 응답 재생 | 37건(라이브 15 + 변형 22) | 같은 모델 응답에서 코드 동작만 비교 |
| 코드 전용 테스트 | 평가 도구 단위 6건 | 회귀 통과 수이며 정확도가 아님 |
| Backend·Cooking 통합 | Cooking 시작 dry-run만 | 실제 Backend 요청은 NOT_MEASURED |

## 2. 실제 LLM 호출(예산 30회)

| 항목 | 값 |
|---|---|
| 유료 호출 | **25회**(성공 18, 실패 7) / 상한 30 |
| 실패 원인 | `LLM_SERVER_ERROR` 5, `LLM_TIMEOUT_OR_CONNECTION` 2(45초 제한) |
| 성공 호출 응답시간 | 최소 44.4초, 중앙값 68.3초, 평균 68.6초, P95 83.6초, 최대 92.7초 |
| Backend 호출 제한 45초 초과 | **17/18** 성공 호출 |
| 토큰(성공 호출) | 입력 38,129, 출력 29,664 |
| 수리 호출 | 5회(D04, D06, D07, D09, D11) |
| 영상 등 기타 유료 호출 | 0회 |

첫 실행은 Backend와 같은 45초 제한으로 6회 중 5회가 실패해 중단했다. 이후 호출 제한을 150초로 늘려 응답과 실제 소요 시간을 기록했다(Backend 예산 준수 여부는 기록된 시간으로 판단). **현재 모델 응답 시간으로는 Backend 상세 계획 예산(호출 45초, 요청 60초)에서 자동 계획이 거의 항상 시간 초과**된다는 것이 가장 큰 Baseline 발견이다.

## 3. 같은 응답 재생 결과(37건)

| 지표 | 값 |
|---|---|
| READY | 16 / 37 (43.2%) |
| Cooking 시작 dry-run 수락 | 16 / 37 (43.2%) |
| 작업 생성 성공 | 26 / 37 (70.3%) |
| 불필요 차단(라벨상 조리 가능인데 시작 불가) | 16 / 29 (55.2%) |
| 원문 단계 포함률 | 152 / 152 |
| 가열 단계 재현율 | 53 / 55 (96.4%) |
| 손질 단계 재현율 | 40 / 40 |
| 단계에만 나오는 재료 재현율 | 48 / 50 (96.0%) |
| 중심온도 게이트 누락 | 2 / 23(생성 실패 건 포함) |
| 불필요한 중심온도 게이트 | 0 / 4 |

### 시작 불가 원인

| 원인 | 건수 | 내용 |
|---|---|---|
| `BASE_SERVINGS_UNKNOWN` | 8 | 기준 인분이 없으면 원문 분량으로도 시작 불가(D03, D05, D06, D09, H01, H03, H04 등). 사용자 기준 인분을 넣으면 모두 READY |
| `AUTOGEN_SOURCE_VALIDATION` | 6 | 수리 후에도 `TOOL_MISSING`(D04), `HEAT_OPERATION_UNGROUNDED`+`TOOL_MISSING`(D07), `HEAT_OPERATION_UNGROUNDED`(D11) 하나만 남아도 계획 전체 폐기 |
| `DEPENDENCY_CYCLE`·`INVALID_DAG` 등 | 3 | D08(오븐 레시피) 일정 검증 오류 → BLOCKED |
| 모델 호출 실패 | 4 | D10, H02 서버 오류(재생에서는 `REPLAY_MISS`로 동일 실패 재현) |
| `API_BUDGET_EXHAUSTED` | 1 | M02(두 메뉴), 각 메뉴가 수리를 원해 요청당 2회 예산 초과 |

## 4. TASK-1~6에 반영할 개선 대상

1. 오류 하나로 계획 전체를 버리는 구조(6건) → TASK-2 부분 복구
2. 기준 인분 없음이 시작을 막는 구조(8건) → TASK-3 원문 유지 모드
3. 모델 지연이 Backend 예산을 넘는 문제 → 분석 재사용(TASK-3)으로 반복 호출 제거, 예산·모델은 Backend·운영 결정 필요(계약 문서)
4. D08 일정 순환 오류 → TASK-7에서 원인 확인

## 5. 재현 방법

```powershell
docker run --rm --network none -e APP_ENV=test -e PLANNING_LLM_MODEL=gpt-6.1-terra -v "${PWD}\backend:/w" -w /w oneshot-test python -m agent.planning.evaluation.runner --mode replay --select all --recordings agent/planning/evaluation/data/recordings/baseline-20261211.jsonl --out .local/planning-eval/baseline-replay.json
```

원자료: `backend/agent/planning/evaluation/data/recordings/baseline-20261211.jsonl`(응답·사용량·소요시간, API 키 없음). 재생 보고서 JSON·CSV는 `.local/planning-eval/`(Git 제외).
