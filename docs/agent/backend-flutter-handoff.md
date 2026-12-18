# Backend·Flutter 인계: 위생 단계 제거 · 가전 권장 시작값 · 단계별 영상 구간

작성 2026-12-18 · 기준 main `28ccd0f`(#292~#296 병합 후) · 이번 작업에서는 Backend·Flutter 코드를 바꾸지 않았습니다.

각 항목은 **연결됨**(코드 경로가 이미 이어져 있음)과 **미연결**(팀원 작업 필요)로 나눴습니다. "연결됨"도 Flutter 실기기와 EC2에서는 이번에 검증하지 않았습니다.

## 1. 위생 단계 제거 (#292)

| 항목 | 내용 | 상태 |
|---|---|---|
| 새 계획의 Task | `hygiene-initial`, `wash-*`, `handwash-*` Task를 더 이상 만들지 않습니다. 대표 15개 레시피 기준 위생 Task 25개 → 0개, 레시피당 Task 0~4개 감소 | 연결됨(Agent) |
| 순서 제약 | 생고기·생선 손질 전에 같은 칼·도마를 쓰는 채소 손질을 먼저 배치합니다. 불가능하면 해당 Task 지시문에 "세척·소독 후 쓰거나 다른 도구" 안내 1문장 + `details.hygiene.reason = RAW_CUT_TOOL_REUSE` | 연결됨(Agent) |
| 도구 상태 | 칼·도마는 `cleaning_required=true`, `cleaning_tasks=[]`, `cleaning_instruction` 문구로 남습니다. 자동으로 깨끗한 상태가 되지 않습니다 | 연결됨(Agent) |
| 병행 조리 | `parallel.hygiene_violations`가 다른 메뉴의 깨끗한 손질을 생고기 손질보다 앞에 두고 `cross_recipe_hygiene_edges`(reason `CLEAN_PREP_BEFORE_RAW_CUT`)로 기록합니다 | 연결됨(Agent) |
| 진행 중 세션 | 기존 세션은 그대로입니다. 옛 `wash-*` Task가 있는 세션을 위해 cards.py 라벨, step_images 정규식, Cooking `HYGIENE_CONFIRMED` 처리는 남겨 두었습니다 | 유지 |
| Flutter 확인 | 단계 수가 줄어 단계 번호·완료 수(n/N)가 바뀝니다. 단계 번호나 Task ID(`wash-*`)를 하드코딩한 화면·테스트가 있는지 확인이 필요합니다 | **확인 필요** |

## 2. 가전 권장 시작값 (#293)

| 항목 | 내용 | 상태 |
|---|---|---|
| 값의 생성 | Planning이 `plan.appliance_settings[]`에 단계별 설정을 넣습니다. 범주가 하나로 정해진 가열 단계는 제조사 공식 범위의 가장 낮은 단계를 시작값으로 제안합니다(서비스 규칙, origin `OFFICIAL_RANGE_START`) | 연결됨(Agent) |
| 유사 조리 규칙 | `similar_cooking_rules.json` 중 `induction-thick-simmer`만 APPROVED(김민, 2026-12-18). 국·탕, 조림 규칙은 PENDING이라 수동 안내 | 연결됨(Agent) |
| Backend 저장 | `POST /v1/sessions` → 작업자에서 `detailed_planning.run`이 `appliance_settings`를 검증하고(모델 코드 일치, `final_setting`은 registered·source_refs 필수, READY면 `validate_appliance_plan` 통과) `planning_result`에 저장 | 연결됨 |
| Backend API 노출 | 세션 응답의 Task(`SessionTask`)에는 가전 필드가 없습니다. 승인·Mock 전송 엔드포인트도 Backend에는 없습니다(승인→Mock은 Streamlit Cooking에서만 동작) | **미연결** |
| Flutter 표시 | `appliance_api.dart`는 모델 목록·등록만 합니다. 단계 카드에 권장 시작값·범위·근거를 보여 주는 코드가 없습니다 | **미연결** |
| 표시 문구 기준 | Streamlit `playground/plan_view.py`의 `task_appliance_line()`이 기준 문구입니다. 예: "인덕션 BEF3WBQT · 권장 시작 6단 · 참고 범위 볶음·구이·전 6~8단 · 근거: 제조사 가이드 · 시작값은 참고 범위의 가장 낮은 단계(서비스 규칙, 제조사 권장값 아님)" | 참고 |

연동 시 지킬 점: 실제 가전 제어 금지(Mock만), 터보 자동 제안 금지, 비가열 단계에는 가전 영역을 숨김, 수치가 없으면 원문 불 세기와 이유를 그대로 표시.

## 3. 단계별 영상 구간 (#294 및 기존 #273·#283)

### 3.1 데이터 흐름

| 단계 | 위치 | 상태 |
|---|---|---|
| 영상 검색·분석 시점 | 사용자가 Cooking에서 참고 영상을 고르면 Flutter `linkVideo` 액션 → `CookingPlanApi.requestVideoLinks()` → `POST /v1/sessions/{id}/video-links` (`{recipe_id, url}`, 202, 비동기 job `video_link`) | 연결됨 |
| 분석 | 작업자 `app/services/video_links.analyze`: YouTube 메타데이터 1회 + `agent.reference_video.analysis.analyze_candidates`(Gemini `gemini-3.5-flash-lite`, 영상 1개, 최대 2회 호출, 마감 240초) | 연결됨 |
| Task 매칭 | `agent.planning.video_link.link_result`: 원문 단계(`step_key`)↔계획 Task(`details.source_step`) 기준. 표시 순번으로 매칭하지 않습니다. 계획 지문이 바뀌면 `STALE_PLAN`으로 버립니다. #294에서 구간 검증(`valid_segment`: 11자 YouTube ID, 0 ≤ start < end ≤ 영상 길이) 추가 | 연결됨 |
| 저장 | 세션 문서 `video_links[]` + 각 Task의 `video_url`, `video_start_sec`, `video_end_sec`. 계획 버전은 올리지 않습니다 | 연결됨 |
| API 전달 | `GET /v1/sessions/{id}` 응답 `tasks[]`의 `video_url`(≤300자), `video_start_sec`(≥0), `video_end_sec`(≥0). job 결과는 `VideoLinkResult{status: LINKED/NO_MATCH/STALE_PLAN/STALE_RECIPE/FAILED, linked_tasks, video_url}` | 연결됨 |
| Flutter 수신 | `cooking_plan_api.dart` `CookingTaskCard.fromJson`이 세 필드를 읽고, `prototype_flow.dart`가 `videoUrl`·`videoStartSec`·`videoEndSec`(end > start일 때만)를 단계 카드에 넣습니다 | 연결됨 |
| Flutter 재생 | `cooking_video_sheet.dart`가 YouTube embed URL에 `start`/`end`를 붙여 재생합니다(F25: 구간 끝에서 정지) | 연결됨, **실기기 미검증** |

### 3.2 아직 이어지지 않은 부분

1. **공유 영상 레시피의 구간이 세션 Task로 자동 연결되지 않습니다.** 영상 링크로 만든 레시피는 `planning_source.source.step_times[{seq, video_start_sec, video_end_sec}]`에 원문 단계 구간을 갖고 있고, Backend는 이를 레시피 미리보기(`VideoRecipePreview.steps[]`)에만 씁니다. Streamlit은 #294의 `analysis_from_video_recipe()`로 이 값을 Task에 연결하지만 Backend에는 같은 연결이 없습니다. 연결하려면 세션 생성 후 `video_links.store`와 같은 방식으로 `link_result`를 호출하면 됩니다(Gemini 재호출 불필요).
2. **텍스트·사진 입력의 자동 참고 영상**은 Streamlit에서만 메뉴 선택 시 검색·분석합니다. Flutter는 사용자가 영상을 고른 뒤에만 `video-links`를 요청합니다.
3. 영상 job 완료 후 Flutter가 세션을 다시 읽는 시점(폴링·재접속)을 확인해야 합니다.

### 3.3 연동 시 확인 항목

- 같은 Task에 대해 Agent 매칭 결과, `GET /v1/sessions/{id}`의 세 필드, Flutter 플레이어 구간이 일치하는지
- 다음·이전 단계 이동, 병행 조리 중 Task 선택 시 구간 변경
- 인분 변경 후에도 Task ID와 구간 유지(Agent 리플레이·실모델에서는 유지 확인됨)
- 재계획으로 계획 지문이 바뀌면 이전 구간이 지워지는지(`STALE_PLAN`)
- 영상 오류·미매칭 시 단계 진행이 막히지 않는지
- 위생 Task 제거 후 단계 수와 완료 처리

## 4. 재료명·단위 (#295)

Agent가 재료를 정리하면서 tsp→작은술, tbsp→큰술, cup→컵, lb→약 g(원문 g 병기 우선), oz→온스로 바꾸고 원문은 `source_name`/`source_amount_text`에 남깁니다. 양수 분량은 0으로 표시하지 않습니다("⅛개 미만" 등). Backend `StepIngredient`·Flutter 표시는 바꾸지 않았고 Agent가 넘긴 문자열을 그대로 씁니다. Flutter에서 영어 단위가 다시 보이면 Backend가 Agent 결과 대신 원문 필드를 쓰는 경로가 있는지 확인하면 됩니다.

## 5. 이번에 검증한 범위

| 환경 | 결과 |
|---|---|
| 단위·전체 회귀 | 백엔드 1968 passed, 17 skipped, 3 xfailed(병합 후) · CI 통과 |
| Streamlit(사용자 PC, 실모델) | 카레·가라아게 Planning, 위생 Task 0, 가전 권장값, 영상 타임라인, Cooking 구간 재생·종료 정지·단계 전환 확인 |
| Backend API · Flutter 실기기 · EC2 | **이번 범위에서 제외, 미검증** |
