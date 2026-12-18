# 계약 변경 요청: 참고 영상 구간과 Planning 작업 연결 (`planning-video-link/v1`, TASK-6)

- 요청 영역: Backend(비동기 작업·저장), Worker/Celery(기존 영상 분석 호출), Flutter(작업별 영상 구간 표시)
- 작성: Planning 1차 TASK-6. Planning 쪽 연결 모듈 완료(Agent 완료). 기존 영상 분석(`agent/reference_video`)은 수정하지 않았고 호출하지도 않는다.
- 현재 상태: **Backend 연동 미완료, 서비스 통합 미완료**.

## 1. 원칙

- 영상 분석은 기존 Codex 구현(`analyze_candidates`)을 그대로 쓴다. 이번 작업은 결과를 Planning 작업에 연결하는 것만 한다.
- Planning은 영상 결과를 기다리지 않는다(`critical_path=false`). 영상 실패는 어떤 경우에도 계획·조리를 막지 않는다.
- Agent는 연결 결과만 돌려준다. 저장은 Backend가 한다.

## 2. 흐름

1. 사용자가 영상을 공유하면 `context.shared_video`(TASK-1)로 Planning에 전달.
2. Planning이 계획과 함께 `recipe_analysis[...].video_link_request`를 낸다: 계획 지문, 작업별 `task_version`·원문 `step_key`, 레시피 버전·지문.
3. Backend가 계획을 저장하며 `plan_version`을 정하고, `start_job(request, session_id, plan_version)`으로 **시작 시점 버전을 기록**해 기존 영상 분석 작업을 비동기로 실행한다.
4. 분석 결과가 오면 Backend가 최신 저장 상태(`current`)를 읽어 `link_result(job, analysis_result, current)`를 호출한다(**완료 시점 신선도 검증**).
5. 반환된 링크를 `merge_links(stored, incoming)`로 합쳐 저장한다(**중복 제거, 옛 계획 결과가 새 계획을 덮지 않음**).

## 3. 링크 필드

```json
{
  "link_id": "3f2a...",
  "session_id": "ses-1", "plan_version": 3,
  "task_id": "MF-8-v1:cook", "task_version": "b81c...",
  "video_id": "abcdefghijk", "url": "https://youtu.be/abcdefghijk",
  "start_sec": 30, "end_sec": 95,
  "match_status": "MATCHED", "match_basis": "NEIGHBOR_SCENE", "scene_id": "v2",
  "shared_scene_with": [], "unmatched_reason": null,
  "evidence": "화면 근거: 냄비에 쇠고기와 채소를 볶는 장면",
  "source": {"kind": "reference_video_analysis", "schema_version": "...", "prompt_version": "...",
             "model": "...", "cache_key": "...", "recipe_step_id": "step-1"}
}
```

- `match_status`: `MATCHED`(이 작업의 재료·행동이 화면에 보이는 장면 확인) · `UNMATCHED`(맞는 장면 없음). G02(12/18)부터 `MATCHED_STEP_SHARED`(나뉜 작업이 원문 단계 구간을 그대로 공유)는 쓰지 않는다.
- `match_basis`: `SOURCE_STEP_SCENE`(원문 단계에 대응된 장면) · `NEIGHBOR_SCENE`(바로 앞뒤 장면) · `VIDEO_SCENE`(영상의 다른 분석 장면). 찾는 순서도 이와 같다.
- 장면 사용 조건(reference-video-map/v1.3): `confidence=HIGH`, `0 ≤ start < end ≤ 영상 길이`, 장면 `actions`에 작업 행동 계열 포함, 장면 `ingredients`에 작업 핵심 재료 전부 포함. 음성·설명만으로는 근거가 아니다. 재료가 없는 작업은 자기 원문 단계 장면에서만 찾는다. v1.3 필드가 없는 옛 분석은 원문 단계 대응 구간만 쓰고, 나뉜 단계는 장면 시각 설명에 작업 재료·행동이 함께 있을 때만 쓴다.
- `shared_scene_with`: 같은 장면을 각각 검증을 통과해 함께 쓰는 다른 작업 ID. 시간을 임의로 쪼개지 않는다.
- `unmatched_reason`: `NO_VISIBLE_ACTION` · `NO_SCENE_WITH_TASK_FOOD_AND_ACTION` · `NO_VALID_SCENE` · `TASK_NOT_SHOWN_IN_SHARED_STEP_SCENE`
- 링크 규칙 버전 `planning-video-link/v2`.
- 결과 `status`: `LINKED` · `NO_MATCH` · `STALE_PLAN`(계획 버전·지문 변경) · `STALE_RECIPE`(레시피 버전·지문 불일치) · `FAILED`. 모두 `blocking=false`.
- 시작 후 바뀐 작업(`task_version` 불일치)은 링크를 만들지 않는다.

## 4. 다른 담당자에게 필요한 변경 (승인 필요)

1. **Backend**: 계획 저장 후 `video_link_request`가 있으면 `start_job` 스냅샷과 함께 기존 영상 분석 작업을 큐에 넣는다. 결과 수신 시 `link_result`·`merge_links`로 저장한다. 저장 위치·스키마는 Backend 담당 결정(DB 스키마 변경 필요 시 별도 승인).
2. **Worker**: 기존 `analyze_candidates` 호출 결과를 그대로 넘긴다(수정 불필요).
3. **Flutter**: 작업 화면에서 `start_sec~end_sec` 구간 재생, `UNMATCHED`면 영상 버튼을 숨긴다.

## 5. 테스트 (`backend/agent/tests/test_planning_video_link.py`)

- 영상 유무와 관계없이 계획 상태·작업 동일, 스냅샷만 추가
- 신선한 결과는 필수 필드를 가진 링크 생성, 나뉜 단계는 작업마다 자기 장면(`test_final_g02_task_video.py`)
- 계획 버전 변경·레시피 지문 불일치·작업 변경 시 링크 없음
- 같은 결과 두 번 → 중복 없음, 늦게 온 옛 계획 결과 무시
- 잘못된 결과도 비차단 실패
- 영상·모델 실제 호출: 0회(연결만 구현). 실제 영상 연결 품질은 **NOT_MEASURED**
