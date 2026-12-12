# Planning Graph 2차 개선 최종 보고 (2026-12-12)

- 기준: `main` **6551703** (#158). 1차(#145~#152)·v0.5·#153 포함, #154 미병합
- 작업 브랜치(로컬 커밋, stacked): `claude/planning-p2-task1-servings`(26bc25c) → `-task2-refinement`(da54ec3) → `-task4-in-recipe-parallel`(aa64375) → `-task6-preferences`(5e09f38) → `-task7-safety`(bfc183d) → `-task5-video`(7565631) → `-task8-eval`
- **GitHub 계정이 연결되지 않아 push·PR은 아직 못 했다.** 연결되면 브랜치별 PR(초안)로 올린다.
- 유료 호출: LLM 0, 영상 0, 검색 0. 공유 DB 접근·쓰기 0(.env 없음).
- 체크포인트·Baseline: `planning-phase2-checkpoint.md` 6절

## 1. TASK별 상태

| TASK | 상태 | 커밋 | 요약 |
|---|---|---|---|
| 0 인수인계 | 완료 | 26bc25c | 체크포인트 문서 |
| 1 인분·DB 호환 | 완료(Fixture) | 26bc25c | `servings_text`(원본, 정확한 "N인분"만) 근거 인정, 범위·근사 표현 거부, 근거 출처 유형 기록, 인분 사례 7종 구분, retired 버전은 고정 요청이 아니면 오류, 작업별 분량을 카드와 일치(가라아게 1/2/4인분 불일치 1→0). **실DB 검증 미완료** |
| 2 정제·복구 | 완료 | da54ec3 | 1차 보고 오류 6종 동시 주입 회귀, 첫 호출 실패 시 실행 불가 원문 미리보기(`planning-source-preview/v1`), 재시도 가능 여부 안내, 모델 ID 공백 거부 |
| 3 기기 설정 | 기존 유지 + 회귀 | 5e09f38 | 공식 가이드 모델만 AI 제안, 그 외 수동 안내, 자동 제어·전송 없음, 작업 변경 시 STALE |
| 4 레시피 안 병행 | Agent 완료 / 서비스 미연동 | aa64375 | 손 안 가는 대기 중 독립 손질을 이벤트 기반으로 병행(`in-recipe-parallel/v1`), 시계 일정 없음, 다중 메뉴 병행 보존 |
| 5 영상 연결 | 회귀만 | 7565631 | 합성 step_map으로 검증, 실제 영상 미측정 |
| 6 취향 | 완료 | 5e09f38 | 맵기·짠맛만, 해당 양념 작업에 구체 안내, 수치 변경 0, 주재료·절임 소금 제외, 생고기 양념은 맛보기 금지 |
| 7 안전 | 완료 + 보고 | bfc183d | D-001·D-002 회귀 유지, 미리보기 게이트 누락 1건 수정, 달걀·가공식품·G16 등 보고 |
| 8 평가 | 완료 | task8 | 아래 3절, CSV 2개 |

## 2. 그래프 변경

노드 구성은 그대로다(run_planning → load_context → resolve_recipes → generate_plan → validate_plan). 바뀐 것은 노드 내부다.

```mermaid
flowchart TD
  A[resolve_recipes] -->|retired 버전, 고정 요청 없음| E[RECIPE_RETIRED 오류]
  A --> B[generate_plan: 레시피별]
  B --> C{LLM 제안}
  C -->|성공| D[code_fix → 수리 1회 → fallback]
  C -->|공급자 실패| P[원문 미리보기 SOURCE_ONLY_PREVIEW<br/>실행 불가, 재시도 안내, 위험 재료 인식]
  D --> F[compose: 인분 사례·분량 카드 일치·위생·익힘 확인 게이트]
  P --> F
  F --> G[취향 조정 안내 planning-preference/v1]
  G --> H{레시피 수}
  H -->|1개| I[레시피 안 병행 in-recipe-parallel/v1<br/>실패 시 순차]
  H -->|2개| J[다중 메뉴 병행 parallel-cooking/v1 기존]
  I --> K[validate_plan · assessment]
  J --> K
```

## 3. 전후 비교 (재생 평가 `--allow-loose`, 유료 호출 0)

녹화 응답은 프롬프트 3.2 변경으로 정확 일치가 안 되어 레시피·호출 종류 기준으로 재생했다. 사람 검수 라벨 아님(`human_reviewed=false`). 상세: `eval/planning/planning-phase2-baseline.csv`, `planning-phase2-results.csv`.

| 지표 | 녹화 | main | 2차 |
|---|---|---|---|
| READY | final | 42/42 | 42/42 |
| READY | baseline | 37/42 | 37/42 |
| 생성 실패(FAILED) | baseline | 5/42 | 0/42 (5건은 실행 불가 미리보기) |
| 불필요한 실행 차단 | final / baseline | 0/34 / 3/34 | 0/34 / 3/34 |
| 익힘 확인 게이트 누락 | final | 2/38 | 2/38 (달걀 D07) |
| 익힘 확인 게이트 누락 | baseline | 2/32 | 2/38 (미리보기 포함, 수정 전 4/38) |
| 불필요한 게이트 | final | 0/6 | 0/6 |
| 가열 단계 재현 | final | 89/93 | 89/93 |
| 단계 전용 재료 | final | 73/75 | 73/75 |
| 레시피 안 병행 적용 | final | 해당 없음 | 5/40 (충돌 0) |
| 취향 수치 변경 | final | 해당 없음 | 0/2 |
| 레시피당 LLM 호출(재생) | final | 1.476 | 1.476 |
| 전체 테스트 | - | 1073 passed | 1126 passed, 1 skipped, 3 xfailed |

## 4. 완료 범위 구분

| 기능 | Agent 완료 | Backend 연동 완료 | 서비스 통합 완료 |
|---|---|---|---|
| 인분 근거·사례·retired | O | △ 실DB 미검증(`servings_text` 형식은 #153 Fixture 기준) | X |
| 원문 미리보기 | O | X Backend가 미리보기 상태 표시·재시도 버튼 필요 | X |
| 레시피 안 병행 | O (Agent Cooking 엔진에서 동시 시작 확인) | X Backend `_start_next` 직렬, 단일 레시피 capacities 미전달 | X Flutter `current_actions.first` |
| 취향 안내 | O | △ 기존 필드(`details`)로 전달, 화면 표시 미확인 | X |
| 기기 설정 | O(기존) | 기존 | 기존 |
| 영상 연결 | O(기존) | 기존 | 실제 영상 미측정 |

## 5. 다른 담당자에게 요청할 것 (보고만, 변경 안 함)
1. Backend(김민): 단일 레시피 계획에도 도구 수량(capacities)을 Cooking context로 전달, 동시 진행 시작 허용 → `contracts/in-recipe-parallel-v1-change-request.md`
2. Backend·Flutter: `SOURCE_ONLY_PREVIEW` 표시와 재시도 안내 → `contracts/planning-source-preview-v1.md`
3. Cooking(한부용): G16 미검수 자동 생성 계획 시작 정책
4. 승인 필요: 달걀 익힘 확인 포함 여부, 새우젓·통조림 판정, 베이컨·소시지 미포함 (`planning-phase2-safety-review.md`)

## 6. 남은 한계
- 공유 DB·실제 `servings_text` 검증, 실제 LLM 호출(live) 평가, 실제 영상 구간 정확도는 측정하지 않았다(승인·환경 필요).
- 재생 평가는 loose 일치라 프롬프트 3.2 응답과 다를 수 있다. 정확 재생에는 새 녹화(유료)가 필요하다.
- Playground 화면 추가는 하지 않았다(선택 항목).
- 3차 작업은 승인 전 시작하지 않는다.

## 7. 후속 보완 (2026-12-13)
- 생고기·생선을 손으로 다룬 손질 뒤 손 씻기 확인 작업(`handwash-*`) 추가. 재생 평가 20/42 사례에 추가, READY 42/42·불필요 차단 0/34 유지 (`planning-phase2-safety-review.md` 5절)
- 병행 조리 끝까지 실행 테스트(`test_planning_phase2_followup.py`): Agent Cooking 엔진에서 대기·병행 작업 동시 시작·완료·합류·세션 종료(가라아게 그릇 2개, 쇠고기무국, 카레+가라아게). Backend 세션 서비스는 한 번에 한 작업만 진행됨을 테스트로 기록
