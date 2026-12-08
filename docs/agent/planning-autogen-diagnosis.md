# Planning 자동 분석 진단

이 문서는 2026-12-07 고정 main 진단 기록이다. 2026-12-08 이후 자동 생성 경로 구현·실측은 [PR1 개선 보고](final-performance-pr1-report.md)를 읽는다. 아래 당시 결론을 현재 구현 전체의 상태로 해석하지 않는다.

**현재는 원본 레시피와 사람이 입력한 기준 인분만으로 실행 가능한 조리 계획을 자동 완성할 수 없다.** LLM 구조화 경로는 있으나, 원문 보존·수치 근거 검증 및 사전 검수 중심의 실행 게이트가 있으며 자동 생성 결과만으로 READY를 만드는 경로는 없다.

2026-12-07 KST. 기준 main `8719da8`(PR #76 포함)을 detached worktree에 고정했다. 요청의 “PR #74 이후”와 달리 PR #74는 조사 시점 열린 Draft 문서 PR이며 main에 없었다. 이를 임의 병합하지 않았다. PART A의 Planning·Cooking 코드/프롬프트/DB/안전 규칙은 수정하지 않았다. Recognition 수정은 별도 `feat/recognition-search-quality` 브랜치다.

## 입력 → 기대 → 실제 결과

사용자가 채팅으로 **기준 4인분**을 지정했다. 카레라이스 `MF-8-v1`, 목표 4인분, 취향 `{}`, 보유 가전 `[]`, 도구 수량 `{}`를 동일하게 사용했다. DB 원본의 기준 인분은 null이다. 현재 PlanningRequest에는 기준 인분 입력 필드가 없어, 기존 Repository 주입 지점에서 **원본의 메모리 복사본에만 base_servings=4**를 넣었다. 원본·검수 파일·DB에는 저장하지 않았다. 이것은 진단 도구이며 실제 사용자 입력 기능이 완성됐다는 뜻이 아니다.

기대: 원본의 재료·조리법에 사람 기준 인분을 연결해 단계/시간/도구/완료 조건을 생성하고 검증한다. 실제: OFF는 검수 데이터 없음으로 분석을 건너뛰고, ON은 구조화를 실행했으나 추출 검증에서 탈락했다.

| 항목 | 외부 분석 OFF | 외부 분석 ON |
| --- | --- | --- |
| Runtime | `RequestRuntime()`(llm/web 없음) | `live_runtime()` 기존 OpenAI/Tavily Provider |
| 기준 / 목표 인분 | 사람 지정 4 / 4 | 동일 |
| 원본 단계 | 5개 보존 | 5개 보존 |
| LLM 분석 후보 단계 | 실행 안 함 | 5개, 모두 ACTIVE·순차 의존 |
| 최종 실행 단계 | 0 | 0 |
| 단계별 시간 | 없음 | 후보 5개 모두 null, 최종 없음 |
| 관찰 가능한 완료 조건 | 원본 문장에만 존재 | 별도 필드/사진 기준으로 구조화되지 않음 |
| 준비 도구 / 세척·재사용 | 0 / 없음 | 추출 후보 도구도 0 / 없음 |
| 가전 요구·설정 | 없음 | 후보/최종 모두 없음 |
| 병행 단계 | 0 | 0 |
| 재료량 환산 | 원문 참고값, 보정량 null | 최종은 동일. 분석 내부에 **비실행 미검수** 계산 미리보기 존재 |
| 최종 상태 | LIMITED | LIMITED |
| 제한 사유 | CURATED_MISSING, REFERENCE_ONLY | 왼쪽 + LLM_EXTRACTED_UNVERIFIED, EXTRACTION_NUMBER_UNGROUNDED, EXTRACTION_QUOTE_MISMATCH |
| 시간 | 0.250초 | 21.453초 |
| 실제 API | 전부 0 | Planning LLM 1, 나머지 0 |

ON 모델은 기존 환경의 `gpt-4.1-mini-2025-04-14`. SDK 자체 재시도 0, 이번 요청 재시도 0. 입력/출력 토큰 2,982/1,455. PART A 합계 LLM **1/3**, Search **0/2**, Extract **0/2**, Embedding/Gemini/YouTube **0**. 사용하지 않은 예산을 채우기 위해 불필요한 호출을 하지 않았다.

## 실제 사용자에게 제공되는 재료·조리 안내

| 재료 | DB 원문 | 최종 OFF/ON 표시 | ON 분석 후보에서의 주의점 |
| --- | --- | --- | --- |
| 쇠고기 | 200g | 200g, 참고값 | 미검수 미리보기 200g |
| 감자 | 2개 | 2개, 참고값 | 미검수 미리보기 2개 |
| 양파 | 1개 | 1개, 참고값 | 미검수 미리보기 1개 |
| 당근 | 1/2개 | **1/2개, 참고값** | LLM이 quantity=1로 잘못 출력. 검증 거절. 미리보기의 1개를 정답으로 쓰면 안 됨 |
| 완두콩 / 카레 | 4큰술 / 70g | 원문 그대로 | 실행 가능한 조정값으로 승격되지 않음 |
| 우유 / 밥 | 1/2컵 / 4공기 | 원문 그대로 | 미검수 후보는 0.5컵 / 4공기 |
| 소금 / 통후추 | 약간 / 약간 | 원문 그대로 | 임의 수량 생성 안 함 |

원본 5단계: ① 쇠고기·채소를 썰어 버터에 볶기 → ② 찬물 2컵에 카레 풀기 → ③ 완두와 물을 넣고 끓인 뒤 카레 넣기 → ④ 국물이 되직해지면 우유와 소금·후춧가루 넣기 → ⑤ 밥 위에 카레 담기. **이는 보존된 원문 안내이며 실행 cooking_tasks 5개가 생성됐다는 뜻이 아니다.** 원문에는 가열 시간·정확 화력·안전 완료 온도가 없다. “되직해지면”은 관찰 문구지만 사진 완료 조건 객체로 연결되지 않는다.

추가 실제 오븐 표본 `FS-571-v1` 연어오븐구이도 원본 조회 및 OFF를 실행했다: 원문 6단계, 마지막에 **200℃ 오븐에서 약 10분**이 있다. 기준 인분 null, 최종 LIMITED·tasks/tools/settings 0. 이 추가 표본의 사람 기준 인분과 정확 보유 모델이 없어 ON 비교는 하지 않았다. 200℃/10분 원문이 있다는 사실만으로 사용자 가전 설정을 확정하지 않았다. [오븐 OFF 증거](../evidence/planning/autogen-oven-off.json).

## 왜 최종 단계·도구가 0개인가

```mermaid
flowchart LR
  A[실제 DB 원본] --> B[resolve_recipes]
  B -->|검수 없음 + LLM 없음| C[limited]
  B -->|검수 없음 + LLM 있음| D[structure_recipe]
  D -->|추출 검증 실패| C
  D -->|추출 검증 통과| E[customize → tools → appliances → schedule]
  C --> F[validate_plan: LIMITED]
  E --> G[제한 사유가 남으면 READY 불가]
```

OFF의 `route_recipes`는 `curated_complete=false`이고 `runtime.llm is None`이므로 limited로 간다. `limited()`는 원문 재료를 참고값으로 만들고 cooking_tasks/stages/calculation_trace를 **명시적으로 빈 목록**으로 만든다.

ON에서는 `CURATED_MISSING`이 limitation이므로 구조화 진입을 막지 않는다. 실제 실패는 `llm/recipe_parser.validate_extraction()`의 당근 1/2개→quantity1 수치 불일치와 기준 인분 인용의 단위 검사였다. 원본 필드 값 “4”를 인용하면서 unit=인분을 붙여 검사에 실패했다. `structure_recipes()`는 검증 코드가 하나라도 있으면 normalized에 넣지 않는다. `structure_recipe()`의 extraction_usable=false → limited로 돌아간다. 따라서 정상 출력은 잘못된 당근 1개를 실행에 쓰지 않았다.

가령 이 추출 오류만 해소해도 자동 READY가 되지는 않는다. CURATED_MISSING/LLM_EXTRACTED_UNVERIFIED가 유지되고, `adapt_extraction()`은 scale·도구 세척·병행 허용·자원·안전 매핑을 보수적으로 초기화한다. 이는 현재 구현의 설계 차이이며 이번에 완화하지 않았다.

## A-Q01~12 답변과 코드 근거

경로는 `backend/agent/` 기준이며 함수명으로 분기 위치를 지정한다.

| 질문 | 답변 | 실제 코드·분기 근거 |
| --- | --- | --- |
| Q01 CURATED_MISSING 시 자동 분석 진입? | LLM이 주입되고 원본이 있으며 error/system 문제가 없으면 진입한다. OFF는 미진입, ON은 진입 확인 | `planning/enrichment.py:route_recipes`, `planning/graph.py:build_graph` resolve_recipes 조건부 edge |
| Q02 검수 없으면 tasks 생성 안 함? | 무조건 차단은 아니다. 구조화 검증 통과 시 후속 노드에 갈 수 있다. 미진입/검증 실패하면 limited가 tasks를 비운다 | `planning/nodes.py:resolve_recipes`, `planning/llm/recipe_parser.py:structure_recipes`, `planning/enrichment.py:structure_recipe`, `planning/nodes.py:limited` |
| Q03 RequestRuntime() 비활성 기능? | llm/web=None. 레시피 구조화·가전 웹 근거 노드가 비활성이다. 예산 기본값이 있어도 Provider가 자동 생기지 않는다 | `planning/runtime.py:RequestRuntime`, `planning/enrichment.py:route_recipes,needs_evidence`; DB·Python 계산은 별개 |
| Q04 외부 ON이면 단계/시간/완료조건/도구 자동 생성? | 단계·도구 구조화 후보는 가능. 이번 단계5/시간null/도구0. 원문 단계 보존 강제, 시간 근거 없는 추정 금지, 완료조건 전용 연결은 없음 | `planning/llm/prompts.py:RECIPE_PROMPT`, `recipe_parser.py:RecipeExtraction,validate_extraction,adapt_extraction`, `planning/schemas.py:CookingTask` |
| Q05 사람이 기준 인분만 넣으면? | 일반 요청에 입력 필드부터 없다. 진단 DI로 넣어도 구조화 후보·미검수 환산 미리보기까지만 가능했고 실행 계획은 실패 | `planning/schemas.py:PlanningRequest` → `app/schemas/contracts.py:CreateSession`; `recipe_parser.public_recipe`; `nodes.customize_recipes`는 normalized 필요 |
| Q06 세척/재사용·순서·병행은 자동 분석 기반? | 검수 metadata가 있으면 코드가 도구 사용/세척 참조·DAG·자원 충돌을 검증한다. LLM 결과는 세척 플래그 제거·연속 의존·ACTIVE 강제라 자율 세척/병행 생성과 다름 | `planning/utensils.py:prepare_tools,is_ancestor`, `planning/scheduler.py:merge_tasks,schedule,compatible`, `recipe_parser.py:adapt_extraction` |
| Q07 가전 설정 근거·계산? | 요리별 CookingCondition(음식/상태/분량/원본 설정·공식 출처), 정확 ApplianceSpec, 검증 rule이 필요. 현재는 사람이 준비한 구조화 근거 의존이 크며 원문만으로 완성하지 않음 | `planning/appliances.py:adapt_requirements,calculate_appliance`, `appliance/rules.py:select_rule`, `appliance/calculate.py`, `appliance/validate.py`; 웹 후보는 자동 검수 승격 불가 |
| Q08 checkpoint가 READY 필수? 현재 단계만으로 사진 분석? | Planning READY 자체의 필수는 아니다. Cooking 시작은 검수 cooking-policy/v1이 필요하고 사진 요청은 optional_vision+vision_checkpoint 없으면 CHECK_NOT_AVAILABLE. 현재 단계만으로 기준을 즉석 생성하는 경로 없음 | `planning/validator.py:classify`; `cooking/validator.py:policy_bundle,validate_plan`; `cooking/check_flow.py:prepare,unavailable`; `cooking/schemas.py:TaskPolicy` |
| Q09 자동 생성 검증→READY 경로? | 일반 validate_plan/classify는 있으나 현 LLM 경로는 미검수 limitation을 유지하므로 자동 생성만으로 READY 불가 | `planning/nodes.py:validate_plan`, `planning/validator.py:classify`(live·tasks·issues 없음), `enrichment.structure_recipe`(LLM_EXTRACTED_UNVERIFIED 추가), `schemas.CookingPlan.readiness` |
| Q10 Tavily 어디·무슨 용도? | Planning의 **가전 공식 사양/조리 근거 보완**. 가전 사양이 있고 미검증 설정이면 gather_evidence. 저장 공식 URL Extract 우선, 부족할 때 Search. Recognition은 Search0/Extract0 | `planning/enrichment.py:needs_evidence,gather_evidence`; `planning/evidence/search.py:stored_urls,retrieve_documents,query_for,TavilyProvider`; `recognition/runtime.py:RecognitionLimits` |
| Q11 DB 없는 메뉴→외부 레시피→Planning? | 미구현. 고정 main은 제목 실패 시 벡터 유사 후보로 가며 외부 원문 확보/메뉴 검증/외부 recipe_id 전달이 없다. PART B는 그 오대체를 NO_MATCH로 개선하며 외부 경로는 추가하지 않음 | `recognition/nodes.py:inspect_text,exact_lookup,retrieve_candidates`; `recognition/planning.py`는 실제 DB ID/version 재확인. `recipe_parser.text_recipe`는 개발 직접 입력 도구이고 이 흐름에 연결 안 됨 |
| Q12 보유 가전 조회/테스트 프로필? | 요청 appliance_ids만으로 계정을 추정하지 않는다. 인증된 owner_id+등록 ID를 RegisteredApplianceProvider로 주입. 개발 catalog:모델은 CatalogSelectionProvider로 구별, capacities는 자원별 수량 | `planning/appliances.py:RegisteredApplianceProvider,CatalogSelectionProvider,UnimplementedApplianceProvider`; `planning/repository.py:ApplianceRepository.get_registered`(소유자 scope); `planning/graph.py:run_planning` 주입 |

가전 개발 입력 예: `appliance_ids=["catalog:<정확 모델>"]` + `CatalogSelectionProvider()`는 카탈로그 비교다. 운영 입력은 인증된 owner_id를 `RegisteredApplianceProvider(owner_id)`에 넣고 해당 사용자 등록 appliance ID를 전달해야 한다. `{human:1, tool:board:1, ...}` 같은 capacities는 실제 자원 근거가 있는 것만 넘긴다. 이번 테스트는 소유 가전을 꾸미지 않고 빈 목록을 사용했다. 사용자·가전 프로필 신규 구현은 하지 않았다.

## 기능별 기획 대비 판정

S=국소 수정·기존 계약 내 검증, M=여러 노드/스키마/평가 확장, L=안전·Backend 저장/승인 계약까지 조정. 규모는 제안이며 일정 보장이 아니다.

| 기능 | 기획 의도 | 현재 구현 | 실제 실행 결과 | 원인 | 판정 | 필요한 개선 | 규모 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 원본 확보 | DB/외부 출처 | 실제 DB ID/version 조회 | MF8·FS571 성공 | DB 연결 정상 | 기획대로 구현됨(DB) | 외부는 별도 | S |
| 기준 인분 | 반드시 사람 입력 | DB/검수 facts를 사용, 요청 입력 없음; 프롬프트는 원문 명시 인분 추출도 허용 | 사람4를 DI 복사본으로만 전달 | 사용자 입력·provenance 계약 없음 | 기획과 다르게 구현됨 | 입력 필드·사람 출처·검증, 자동 확정 금지 | M |
| 환산 | Python 계산 | normalized/facts 필요 | 최종 보정량 없음 | 추출 거절/scale 검수 의존 | 구현됐으나 비활성화됨(이번 경로) | 사람 인분·단위·분수 검증 후 후보와 실행 분리 | M |
| 단계 | 원본 분석·작업화 | 원문 1단계=1task 보존 강제 | 후보5, 최종0 | 근거 검증 탈락 | 기획과 다르게 구현됨 | 작업 분해·출처 연결·검증 | M |
| 시간·완료조건 | 수치/예상범위/관찰조건 구별 | 단일 duration_sec, 추정 금지, 관찰조건 구조화 없음 | 전부null | 표현 계약·근거 정책 부족 | 기획과 다르게 구현됨 | 원문/예상/조건 타입 구분 | M |
| 도구 | 작업 분석 | LLM 후보+검수 facts | 후보0/최종0 | 제안 도구 없음, 후속 미진입 | 데이터 부족(실측), 일반화는 미완 | 출처/추론 구분·작업 연결 | M |
| 세척·재사용 | 위험/사용관계 판단 | 사전 cleaning_tasks 검증 | 없음 | adapt에서 세척 비활성 | 기획과 다르게 구현됨 | 오염·교차사용 정책과 생성 검증 | M |
| 가전 자동 설정 | 공식 근거+계산 | 정확 모델/조건/rule 계산 엔진 | 설정0 | 요리 조건·사용자 가전 없음 | 데이터 부족 + 구조화 연계 부족 | 검증 조건 생성·공식 근거 연결 | L |
| 의존·병행 | 작업 자원 검사 | DAG·자원 scheduling 구현 | 최종0 | 후속 미진입, LLM은 순차 고정 | 구현됐으나 비활성화됨/생성 제한 | 보수적 자원·병행 근거 생성 | M |
| 사진 확인 | 현재 단계 기준 선택 요청 | 사전 checkpoint 의존 | 추가 호출0, 코드 분석 | 관찰조건 생성/전달 없음 | 기획과 다르게 구현됨 | 단계 관찰 계약, 내부 익힘 확정 금지 | L |
| READY | 생성 결과 근거/안전 검증 | 사전 검수 출처·미검수 limitation | LIMITED | 자동 검증의 승인 경로 없음 | 기획과 다르게 구현됨 | 아래 옵션 사용자 결정 | L |
| Tavily 원본 보완/미등록 메뉴 | 외부 레시피 확보 | 가전용만 연결 | 레시피 외부 호출0 | 해당 Graph 경로 없음 | 미구현 | NEXT-03 별도 승인 범위 | M |

## Tavily 실제 동작 범위

가전 공식 URL 정규화→허용 도메인→Extract→필요 시 Search→정확 모델/본문/인용 검증→미검수 후보 보관 경로는 코드에 있다. 그러나 이번 MF8 ON은 structure_recipe 검증 실패로 **가전 노드 이전**에 끝났고, 보유 가전도 없으므로 해당 경로의 실제 호출 성공을 주장하지 않는다.

원본 레시피 보완 검색, DB 미등록 메뉴 검색, 외부 레시피 본문 추출, 메뉴 일치 검증, 외부 레시피 Planning 전달은 자동 메뉴 흐름에 없다. 고정 main의 `치킨 가라아게` 검증은 PART B의 변경 전 평가에서 **Embedding 1회(PART B 예산)**로 소고기 가라아게/크림소스치킨롤/오징어 가라아게를 반환했다. 이는 요청 메뉴의 외부 레시피를 찾은 것이 아니다. PART A에 Embedding을 사용한 결과로 섞지 않는다. 해당 외부 경로가 미구현이므로 Tavily 검색 질의·반환 URL·추출 재료/조리법은 **NOT_RUN/해당 없음**이다. 임의로 외부 레시피를 만들거나 DB에 적재하지 않았다.

## 개선 옵션 — 이번에는 구현하지 않음

| 옵션 | 기획 충족·범위 | 사용자 개입 | 안전 위험·제한 | Backend 영향 | 비용/시간 | 12/10 가능성 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 자동 생성·근거/안전 검증 후 READY | 가장 자율적. 생성 계약·검증기·도구/자원/안전/사진·가전 연계 L | 기준 인분·최종 가전 승인 | 모델 오류를 코드/근거로 차단해야 함. 내부 익힘 사진 확정 금지 | 생성 근거/승인 버전·상태 저장 필요, C1–C5 협의 | LLM·근거 검색 증가; 이번 구조화만 약21초 | 전체 안전 범위까지는 어렵다. 제한된 수동 요리 시제품만 검토 가능 |
| 2 자동 생성 후 사람 검수·승인 READY | 생성 M + 검수/버전/승인 L | 단계/근거 검토 부담 큼 | 승인 자체가 부족한 공식 근거를 대체하면 안 됨 | 검수자·원본·수정·승인/취소·계획 버전 계약 필요 | 생성 비용+사람 검토 시간 | 제한된 개발 검수 흐름은 범위 합의 후 가능성 있음; 운영 완성 보장 불가 |
| 3 일반 단계 자동, 안전/가전 승인 또는 제한 | 자동 생성 M + 위험 분리/부분 실행 계약 L | 기준 인분+위험 조건 승인 | 미검증 가열·생고기 안전은 제한. 미확인 시간은 범위/조건 표시 | 부분 실행 가능 상태/차단 이유를 Backend·Cooking과 합의 | 검증이 필요한 항목에만 Tool/LLM, 지연 예산 관리 | 수동 요리의 후보 생성/표시 중심 MVP는 검토 가능. 가전/실조리는 별도 검증 필요 |

권고는 **옵션3을 기본 방향으로, 위험 항목은 옵션2의 사람 검토와 결합**하는 것이다. 이는 제안일 뿐 READY 정책을 바꾸거나 실행 게이트를 우회하지 않았다. 사용자 결정이 필요한 것은 ① 이 방향 채택 여부 ② 12/10 범위를 “수동 조리 후보 생성·근거 표시”까지로 할지 ③ 승인 주체와 Backend 상태 계약이다. 별도 승인 전 NEXT-01~08은 진행하지 않는다.

## 재현·제한·산출물

- 실제 OFF/ON 입력·출력·Graph 추적: [autogen-diagnosis.json](../evidence/planning/autogen-diagnosis.json). JSON 내부의 recipe_analysis는 거절된 후보와 비실행 미리보기를 포함한다. 정답/READY 데이터가 아니다.
- 실행 환경: 기존 backend/.venv Python3.12.13, psycopg3.3.9 binary, 임시 PYTHONPATH 없음. 고정 worktree의 Agent를 import하고 기존 backend/.env만 읽었다. API 키/DSN/토큰은 기록하지 않았다.
- 진단 스크립트·원본 DB snapshot은 backend/.local에만 보존한다. 기준 인분 입력을 제품에 추가한 것이 아니므로 “기준만 입력하면 동작”한다고 안내하지 않는다.
- 미실행: 오븐 ON(사람 기준 인분·실모델 없음), 가전 공식 근거 실호출(노드 미도달), 외부 레시피 흐름(미구현), Gemini/YouTube(상한0), 실제 Cooking/가전/Flutter. 이전 평가 실적을 이번 결과로 재사용하지 않았다.
- P0: 사람 기준 인분 입력/출처 계약, 자동 구조화의 근거/수치 검증 오류, 생성 계획의 안전·승인 정책. P1: 시간 범위/완료 조건, 도구·세척·병행 생성, 사진 checkpoint 생성·전달, 공식 모델 근거 연계.
