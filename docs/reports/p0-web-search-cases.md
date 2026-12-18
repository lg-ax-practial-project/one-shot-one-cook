# P0 TASK 2 · 외부 웹 레시피 검색 실패 사례 재현 (12/18)

기존 실패 메뉴 목록이 없어서, 코드에서 확인한 원인마다 재현 사례를 만들었다(`backend/agent/tests/test_p0_web_search.py`의 `CASES`, 가짜 Tavily·LLM, 외부 호출 0회). 같은 사례를 수정 전 main(`f3994be`)과 수정 후 코드에 그대로 돌린 결과다.

| 사례 | 원인 | 수정 전 | 수정 후 |
|---|---|---|---|
| 블로그 제목에 메뉴 이름 없음 | 검색 결과를 제목만으로 걸러 본문 추출 전에 탈락 | NOT_FOUND (NO_MATCHING_SEARCH_RESULT) | FOUND (검색 요약문·본문으로 같은 메뉴 확인) |
| 단계 1개를 띄어쓰기·어미만 다르게 옮김 | 단계 하나라도 원문과 글자 그대로 다르면 레시피 전체 폐기 | INSUFFICIENT (STEP_NOT_VERBATIM) | FOUND (원문 문장으로 교체, STEP_REPLACED_WITH_PAGE_TEXT) |
| 단계 1개를 바꿔 씀 | 위와 같음, 재시도 없음 | INSUFFICIENT (STEP_NOT_VERBATIM) | FOUND (같은 페이지 1회 재구조화, LLM 2회) |
| 계량값이 2개 미만 | 숫자 계량 2개 미만이면 본문 추출 전·검증에서 폐기 | NOT_FOUND (BODY_INCOMPLETE) | FOUND (계량 없음은 그대로 비워 두고 AMOUNTS_INSUFFICIENT 표시, Planning이 판단) |
| 괄호가 있는 메뉴 이름 | 한글·영문·숫자·공백 외 문자가 있으면 검색 전에 거부 | UNAVAILABLE (MENU_NAME_INVALID) | FOUND |
| 검색어 2개로 못 찾음 | 검색어 2개, 후보 6개 상한 | NOT_FOUND | FOUND (3번째 검색어 "메뉴 레시피") |

문장형 입력("마라샹궈 만드는 법 알려줘"): Recognition은 메뉴를 찾았지만(`decision_reason=EXTERNAL_SEARCH_DISABLED`) 앱이 "조건에 맞는 레시피를 찾지 못했어요"만 보여 주고 웹 검색을 제안하지 않았다. 이제 문장 응답에 `web_search_available`을 실어 메뉴 이름 검색과 같은 동의 화면을 띄운다. 웹 검색은 여전히 사용자 동의 후에만 실행한다.

실패 구분(`failure_kind`, 앱 `source_failure`): `NO_SEARCH_RESULTS`(검색 결과 없음), `NO_MATCHING_RESULTS`(결과는 있으나 같은 메뉴 아님), `API_FAILED`(API 호출 실패·예산), `EXTRACT_FAILED`(본문 추출 실패), `VERIFICATION_REJECTED`(구조화 후 검증 탈락), `INVALID_MENU`.

다른 메뉴 차단은 유지: 제목·요약문·본문 어디에도 메뉴가 없으면 추출하지 않고, 소고기 가라아게처럼 수식어가 다른 메뉴는 재료 목록으로 확인되지 않으면 탈락한다.
