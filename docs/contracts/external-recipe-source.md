# 외부 레시피 출처 계약 (external-recipe/v1, PR-2 초안)

2026-12-08. Agent 소유 초안이다. Recognition 출력(menu-recognition/v1)과 Backend C0는 바꾸지 않았다. 운영 연결 전에
Backend·화면 담당자 합의가 필요하다.

## 진입점

```python
from agent.recognition.menu_plan import plan_menu, resolve_menu_source
result = plan_menu("치킨 가라아게", 2, base_servings=None, preferences=None)
```

- `resolve_menu_source(menu)`: DB 정확 제목·등록 별칭 일치가 있으면 `origin=db`(외부 호출 없음). 없으면 외부 검색.
  `allow_external=False`면 `NOT_FOUND / DB_NOT_REGISTERED`만 돌려준다.
- `plan_menu(...)`: 출처 확정 후 기존 `run_plan_detailed(auto_generate=true)`를 호출한다. Planning 60초 예산은 출처 확정 뒤 시작한다.
- 외부 경로 요청 예산: Search 1, Extract 1(문서 2), LLM 구조화 최대 2, 60초. 개발 검증은 `ONESHOT_DEV_BUDGET_FILE` 장부에 `tavily`/`planning_llm`으로 기록된다.

## 응답 `menu_source`

| 필드 | 의미 |
|---|---|
| `status` | `FOUND`, `NOT_FOUND`(일치 검색 결과 없음), `INSUFFICIENT`(본문은 있으나 원문 대조·충분성 미달), `UNAVAILABLE`(키·네트워크·예산·입력 오류) |
| `origin` | `db` 또는 `external`, 실패 시 null |
| `recipe_id` | DB면 실제 ID, 외부면 `ext-`+16자 해시(DB FK 아님) |
| `issues` | 사유 코드 목록 |
| `db_partial_titles` | 외부로 전환할 때 참고한 DB 부분 일치 제목(예: 소고기 가라아게). 대체 메뉴로 자동 선택하지 않는다 |
| `events` | 검색 결과별 제목 일치 판정, 추출 URL, 본문 선택 순서, 원문 대조 결과 |
| `verification` | `menu_match`, 거절 재료, 거절 단계, 수량 미증명 재료 |
| `api_usage` | search/extract/documents/llm/retries/tokens |

`planning`은 기존 DetailedPlanningOutput(planning-3.0) 그대로다. `status!=FOUND`이면 null이다.

## 외부 `planning_source` (Planning 공통 입력)

DB 원본과 같은 키를 쓴다: `recipe_id, version, title, base_servings, ingredients[{key,name,amount_text,group}], steps[{seq,instruction}], source, verification`.

- `version=1`은 미등록 외부 스냅샷의 Planning 내부 번호이며 DB 버전이 아니다(`source.revision_semantics=external_snapshot_not_db_version`).
- `base_servings`는 본문에 "N인분"이 그대로 있을 때만 값이 있다(`source.servings_origin=SOURCE`). 없으면 null → 사용자 입력이 없으면 LIMITED.
- 재료 `amount_text`와 단계 `instruction`은 본문 원문 그대로다. 증명되지 않은 수량은 빈 문자열(미확인)이다.
- `source`: `kind=external_web`, `url`, `page_title`, `retrieved_at`(UTC), `content_sha256`(정규화 본문), `db_registered=false`, `human_reviewed=false`.
- `verification="external_unreviewed"`. 검수 완료나 운영 DB 등록으로 승격하지 않는다.

## 판정·안전

- 외부 출처 계획에는 `recipe_analysis[].notices`에 `EXTERNAL_SOURCE_UNREVIEWED`(CONDITIONAL)가 붙는다. 상태 판정 규칙은 PR-1과 같다.
- 고정 안전 규칙(생고기·어패류 중심온도 실측, 세척·분리)은 외부 레시피에도 동일하게 적용된다. 원문에 가열이 없는 생고기 레시피는 BLOCKED다(실제 관찰: 재료 목록이 빠진 페이지 → `RAW_FOOD_WITHOUT_HEAT`).
- 웹 본문 전체는 저장소·로그에 남기지 않는다. 운영 저장 시에도 URL·해시·추출 결과만 보관하고 원문 재배포를 피한다.

## 담당자 요청

1. Backend: 외부 출처 계획을 저장할 때 `ext-` ID를 DB recipe FK로 넣지 말고 `source` 메타데이터를 그대로 보존한다. 같은 메뉴 재요청 시 URL+`content_sha256` 기준 캐시를 권장한다(Tavily 상한).
2. 화면: 출처 링크, "외부 레시피·미검수" 안내, `display_text` 표시를 사용한다. `db_partial_titles`는 "등록된 비슷한 메뉴"로만 보여준다.
3. Cooking: 외부 출처 계획도 `cooking_handoff.status=ADAPTER_REQUIRED`다. 생성 정책 Adapter 전까지 실행하지 않는다.

예시: [external-recipe-source.example.json](external-recipe-source.example.json) (단위 테스트용 가상 레시피, 실제 웹 원문 아님).
