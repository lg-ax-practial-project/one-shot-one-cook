# planning-preference/v1 (2차 TASK-6)

앱이 보내는 두 항목(`spicy`, `salt`: low/normal/high)만 계획에 반영한다. 새 선호 항목은 추가하지 않는다.

## 반영 방식
- 코드가 레시피 원문 재료에서 매운/짠 양념을 찾고(주재료·절임용 소금 제외), 그 양념을 쓰는 작업의 `details.preference_notes`에 조정 안내를 붙인다.
- 분량 숫자는 바꾸지 않는다. 원문에 비율이 없으므로 LLM이나 코드가 감량·증량 비율을 정하지 않는다.
- 생고기·생선과 섞이는 양념(첫 가열 전에만 쓰임)은 "맛보지 마세요" 안내로 바꾼다(위생).
- 대체 재료, 영양 주장, 안전 판단 변경 없음. 모델 호출 없음.

## 출력
- 입력: `request.preferences[recipe_id] = {spicy, salt}` (normal은 무시)
- `analysis.preference_adjustment[recipe_id]`: `{schema_version, recipe_id, requested, items:[{key, name, preference, value, direction, source_amount_text, planned_amount_text, amount_changed:false, basis:'NO_SOURCE_RATIO_GUIDANCE_ONLY', task_ids, raw_contact, guidance}], excluded:[{key, name, preference, reason: MAIN_INGREDIENT_IDENTITY|CURING_OR_PRESERVATION_USE}], policy}`
- 알림 `PREFERENCE_ADJUSTMENT`(info) 또는 `PREFERENCE_NO_ADJUSTABLE_INGREDIENT`(info). 상태(READY/LIMITED/BLOCKED)에는 영향 없음.
- 기존 일반 안내 `PREFERENCE_GUIDANCE`는 구체 안내로 대체되었다(Backend/Flutter가 이 코드를 읽는지 확인 필요: 읽는 곳은 저장소 검색에서 찾지 못함).
