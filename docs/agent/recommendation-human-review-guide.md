# FINAL v4 독립 검수 자료

이 문서는 기존 DB 레시피의 재료 라벨 검수와 독립 추천 평가를 위한 입력 안내다. 새 레시피를 작성하거나 LLM 출력을 정답으로 복사하는 작업이 아니다.

## 재료 역할 정답 25건

`backend/scripts/prepare_recommendation_review.py --output backend/.local/recommendation-v4-review`는 DB를 읽기 전용으로 조회한다. 1,676개 중 시연 메뉴와 서로 다른 재료 그룹 구성을 포함한 25개를 결정적으로 추출했다. 사람 검수 대상 재료는 304개다. 이 표본은 독립 추천 평가 30건과 별개다.

- `human-review.csv`: Excel에서 열 수 있는 UTF-8 BOM 표. 마지막 role / is_required / reason을 데이터 담당자가 직접 작성한다.
- `representative-recipes.json`: 같은 25개 기존 레시피의 원문 재료·조리 단계. 검수 시 함께 참고한다.
- `human-labels.template.json`: 같은 ingredient_key와 원본 해시가 있는 기계 입력 양식. role, is_required, reason을 채우고 label_author와 independently_labeled=true를 기록한다.
- `catalog-snapshot.json`: A 기준선과 라벨 원본 검증용 전체 읽기 전용 스냅샷. Git 제외이며 팀 공유 시 데이터 관리 규칙에 따른다.

MAIN은 메뉴의 중심 식재료, SUB는 조리에 참여하는 핵심 부재료, SEASONING은 간·소스·조미 목적, UNKNOWN은 근거 부족이다. 필수 여부는 역할과 독립적으로 판단한다. 필수 재료라고 MAIN으로 자동 분류하지 않는다. 소스·육수·선택 재료의 문맥은 원문 조리 단계를 확인한다. 불확실하면 UNKNOWN / null을 사용하고 이유를 남긴다. 기존 group은 참고이며 정답이 아니다.

role은 MAIN/SUB/SEASONING/UNKNOWN, is_required는 TRUE/FALSE/NULL이다. NULL은 판단 불가이며 빈칸은 미작성으로 거부한다. 검수자는 role/is_required/reason 3열만 작성하고 나머지 원문 열은 변경하지 않는다. LLM 결과는 먼저 보지 않고 독립 판단한다. 파일이 준비되면 로컬 경로를 Codex에 알려 비교를 진행한다.

통과 기준: 구조화·ID 매핑100%, 원문 변경0, MAIN 이진 정확도90% 이상, 필수 여부 정확도90% 이상. MAIN Precision/Recall과 UNKNOWN/null 비율도 따로 보고한다. 부분 입력이나 정답 부족은 통과로 처리하지 않는다. LLM은 검수 완료로 승격할 수 없다. 통과 전 전체 자동 라벨링을 실행하지 않는다.

## 독립 추천 평가 30건 이상

JSONL 한 줄에 사례 하나. 실제 정답은 팀원이 작성한다. 예시는 형식 확인용이며 정량 평가 정답이 아니다.

필드: case_id, split, input_kind, input, intent, explicit_constraints, preferences, inferred_conditions, selection_mode, selected_main_ingredients, confirmed_ingredients, acceptable_dish_ids, acceptable_recipe_ids, forbidden_recipe_ids, expected_action, constraint_checks, role_data_version, db_snapshot_id, policy_version, label_author, labeled_at, evidence, quantitative_include, exclusion_reason.

복수 적합 ID를 허용한다. expected_action은 CANDIDATES/WAIT_INPUT/RETAKE/OUT_OF_SCOPE/NO_MATCH/REVIEW_REQUIRED 중 하나다. 추론 조건은 사용자 명시 필수 조건으로 승격하지 않는다. 메뉴 정답은 DB의 실제 ID로 작성하고 동명 dish_id를 임의 합치지 않는다. 사진 원본·파생은 개발/평가 split을 넘겨 중복시키지 않는다.

`docs/contracts/recommendation-evaluation-examples.jsonl` 3건은 빈 정답 목록과 quantitative_include=false를 가진 형식 예시다. 이를 독립30건으로 계산하지 않는다. 기존22건 replay도 독립30건을 대체하지 않는다.

현재 DB에는 치킨 가라아게가 등록되어 있다. 과거 미등록 기대를 그대로 적용하지 말고 snapshot 버전을 명시한다. 라벨을 모델 개선 전에 동결한다. A/B는 같은 입력·조건·DB·역할 데이터에서 실행하고 지원 불가·빈 결과·오류를 제외해 부풀리지 않는다.

공용 DB 변경과 적재는 CP-1 승인 이후다. 검수 양식은 원문을 수정하거나 DB에 저장하지 않는다.

## 팀원에게 전달할 파일과 제출 방법

모든 파일은 `backend/.local/recommendation-v4-review/`에 있다. Git 제외이므로 파일 자체를 팀의 공유 수단으로 전달한다.

1. `human-review-with-context.csv`: 기존 25건·304개 재료. Excel의 줄 바꿈 표시를 켜면 전체 재료·조리 단계를 같은 행에서 볼 수 있다. role/is_required/reason 3열만 작성하고 CSV UTF-8로 `human-review-completed.csv`를 저장한다. 초기 빈 양식과 원문 JSON도 보존한다.
2. `recommendation-evaluation-30.csv`: 팀이 독립 작성할 30행. `case_id` 외에는 답이 미리 들어 있지 않다. `menu-lookup.csv`는 현재 DB 메뉴·레시피 ID를 찾는 참고 목록이며 순위나 추천 정답이 아니다.
3. 이 안내문. LLM 분류 파일·현재 추천 출력은 정답 작성자에게 함께 전달하지 않는다.

평가 CSV 작성: input_kind=TEXT/INGREDIENTS/IMAGE/URL, user_input=사용자 문장·로컬 사진 참조·URL. 재료 입력은 confirmed_ingredients에 `감자|양파`처럼 `|`로 구분한다. intent=DISH/RECOMMEND/OUT_OF_SCOPE/GENERAL. selection_mode=MAIN_SELECTED/ALL_AVAILABLE 또는 비움, main_ingredients도 `|` 구분한다. 제외 재료는 excluded_ingredients, 다른 필수 조건·취향은 JSON 객체 열에 적는다(없으면 비움). expected_action은 위 허용값이다. acceptable_menus에는 허용 레시피 ID를 `|`로 구분하며 중복 없는 정확 메뉴명도 가능하다. 동명 메뉴는 ID로 지정한다. forbidden_menus는 금지 ID/메뉴, evidence는 사람이 판단한 근거다. CANDIDATES 기대에는 허용 메뉴가 최소1개 필요하다. 모든 30건을 채우고 `recommendation-evaluation-completed.csv`로 저장한다.

Backend 폴더에서 변환한다. --author는 실제 작성자 식별명이며 레시피 답을 추가하는 옵션이 아니다.

```powershell
.\.venv\Scripts\python.exe scripts/convert_recommendation_review.py roles --csv .local/recommendation-v4-review/human-review-completed.csv --recipes .local/recommendation-v4-review/representative-recipes.json --author "데이터 담당자" --output .local/recommendation-v4-review/human-labels.completed.json
.\.venv\Scripts\python.exe scripts/convert_recommendation_review.py evaluation --csv .local/recommendation-v4-review/recommendation-evaluation-completed.csv --recipes .local/recommendation-v4-review/catalog-snapshot.json --author "평가 담당자" --output .local/recommendation-v4-review/independent-evaluation.completed.jsonl
```

변환기는 행 누락·중복, 원문 수정, 잘못된 role/bool, 없는 메뉴·모호한 동명 메뉴, 중복 case_id, 허용/금지 충돌과 미완성 평가를 거부한다. DB/API 호출은 없다. 완료된 CSV 경로를 채팅으로 알려주면 Codex가 변환·검증할 수 있으며, 팀원이 JSON/JSONL을 직접 편집할 필요는 없다. 정답 비교 전에는 전체 자동 라벨링 통과로 표시하지 않는다.
