# FINAL v4 — 추천 서비스 통합 상태 (2026-12-09)

[데이터·CP-1 자료](recommendation-v4-data-status.md)의 후속 문서다. 수치는 아래 날짜·커밋 기준이며, 정확도 개선 근거로 테스트 통과 수를 쓰지 않는다.

## 1. TASK별 상태

| TASK | 상태 | 근거 |
| --- | --- | --- |
| A. 변경 복구·PR 정리 | 완료 | #117(데이터·엔진) Ready, #119(Graph·API·Flutter) Draft. main 최신 반영, 새 backend-lint·pip-audit 로컬·CI 통과 |
| B. Flutter·실서비스 검증 | 완료(사진 OS 대화상자 제외) | 아래 8절 |
| C. Recognition 누락 점검 | 부분 | 추천 경로 P0 충족, 앱의 메뉴 지정 경로는 웹 검색 미연결(12절) |
| D. 라벨링·CP-1 | 대기 | 사람 정답 CSV 역할·필수 열 0/304 작성, CP-1 미승인 |
| E. 인기도·LLM 검토 | 대기/구현됨 | 네이버 데이터랩 실측 파일 없음 → 인기도 미측정 유지. LLM 검토 OFF/CONDITIONAL/ALWAYS 구현, 기본 OFF |
| F. 성능 평가 | 부분 | 독립 평가셋 30건 0/30 작성 → 정확도 NOT_MEASURED. 과거 22건 재생으로 운영 지표만 비교(7절) |

## 2. 이번 후속 변경

- `frontend/assets/prototype_v7/navigation.js`: 서버 "다음 5개 더 보기" 후 새 5개가 로컬 "더보기" 뒤에 숨던 문제 수정.
- `agent/recognition/recommendation_nodes.py`: 재료 0개 + 취향 없음 + 실측 인기도 없음이면 카탈로그 ID 순 목록 대신 `WAIT_INPUT`(`INGREDIENTS_OR_PREFERENCES_REQUIRED`).
- `agent/recommendation/engine.py`: HEURISTIC에서 `주재료` group이 없을 때 요리명에 들어간 재료(2자 이상)를 MAIN으로 추정. 라벨/STRICT에는 적용하지 않고 결과는 계속 ESTIMATED.

## 3. Recognition Graph 흐름

```
validate_input ─ MENU_ID → exact_lookup → validate_candidates → finalize
               ├ TEXT → inspect_text ─ 무관 → finalize(UNRELATED_INPUT)
               │                     ├ 메뉴명 → 정확·별칭 검색 → (없으면 벡터 후보, 확정 금지)
               │                     └ 재료 나열 → recommendation_prepare
               ├ IMAGE → inspect_image → validate_vision(재촬영) → finalize
               └ INGREDIENTS / RECOMMEND → recommendation_prepare
                    ├ OUT_OF_SCOPE / GENERAL·DISH / 재료 2개+ 방식 미선택 / 재료·취향 없음 → WAIT_INPUT·OUT_OF_SCOPE 종료
                    └ recommendation_retrieve(읽기 전용) → rank(순수 엔진) → review(LLM, 기본 OFF) → finalize
```

## 4. 공통 추천 엔진

`backend/agent/recommendation/` (LangGraph·FastAPI·DB 드라이버 import 없음, 테스트로 검사). 정규화·별칭 → 필수 조건(제외·필수 재료, 미확인 조건 보류) → 역할(HEURISTIC/STRICT, 혼합 금지) → F=0.6C+0.4U, A≥80/B≥60/C≥40 → 구간·역할 신뢰도·(전체 활용 시 핵심 재료 수)·인기도 정렬. 인기도 미측정은 중앙값 임시 정렬이며 실측으로 표시하지 않는다.

## 5. DB·데이터

공용 DB 변경 없음. 0003 migration은 로컬 PostgreSQL16 upgrade/downgrade만 검증. 현재 서비스 응답의 `data_status`: roles/popularity `TABLE_NOT_APPLIED` → 모든 재료 추천은 ESTIMATED. 대표 25건 LLM 라벨은 보존, 재실행하지 않음.

## 6. API 계약

- `POST /v1/recommendations` (Idempotency-Key 필수): `request_context_id`, `request_revision`, `confirmed_ingredients`, `selection_mode`, `main_ingredients`, `hard_constraints`, `preferences` → `recommendation-page/v1` 5개, `next_cursor`.
- `GET /v1/recommendations/{set_id}?cursor=`: 저장된 결과에서 다음 5개. Graph 재실행 0회. 만료 410, 다른 사용자 404, 조건 변경 후 409 `STALE_RECOMMENDATION`.
- `/v1/catalog/recipes?ingredient=`, `/v1/recipe-recommendations`: 응답 형식 유지, 내부는 Recognition Graph 위임(순서 일치 확인).
- Flutter: `recommend`/`recommendMore` 브리지, 2개 이상이면 메인 지정/전체 활용 선택 필수, 정렬하지 않음.

## 7. A/B (과거 22건 재생, 독립 정답 아님)

A=bc54841, B=92e5571, 같은 공용 카탈로그 읽기 전용, 외부 AI 호출 0회.

| 구분 | n | 비어 있지 않음 A/B | Top-1 동일 | 평균 초 A/B | P95 초 A/B |
| --- | --- | --- | --- | --- | --- |
| 메뉴명 TEXT | 14 | 13/13 | 14 | 0.40/0.30 | 0.40/0.33 |
| 재료 | 8 | 7/7 | 4 | 1.01/1.01 | 2.76/1.52 |

Top-1/Top-3 적합도, 필수 조건 위반율, 무관 추천율은 독립 평가셋이 없어 NOT_MEASURED. C(인기도)·D(LLM 검토)는 데이터 미확보로 NOT_MEASURED. 원자료: `backend/.local/recommendation-v4-ab-replay.json`.

## 8. 검증 결과

- Backend·Agent 전체 회귀 861 passed / 2 skipped / 3 xfailed. `flutter analyze` 이슈 없음, `flutter test` 45 passed, `flutter build web` 성공.
- 실제 Flutter 웹(Chrome 헤드리스, 로컬 API, 공용 카탈로그 읽기 전용): 직접 입력 3개 → 방식 미선택 안내 → 메인 지정/전체 활용 각각 5개 → 더 보기 10개(Graph 추가 실행 0) → 2쪽 메뉴 선택 → 취향 → 기준 레시피 화면. 빈 결과 안내 확인. 사진: 실제 file input에 파일을 넣어 OpenAI Vision으로 "감자" 인식 → 단일 재료라 방식 선택 생략 → 5개 추천.
- Codex가 본 "초기화 오류"는 `build/web` 일부 파일 누락(404)과 데스크톱 앱 내장 브라우저의 iframe 차단이었고, 깨끗한 빌드에서는 재현되지 않았다.

## 9. PR·배포

#117 Ready(CI 통과, 자동 병합 대상). #119는 Draft 유지: main 병합 시 `web-deploy`가 데모 웹을 자동 배포하므로 담당자 확인 후 병합한다. 공용 DB·운영 설정 변경 없음.

## 10. 로컬 실행

```
cd backend
python scripts/run_recommendation_dev.py api      # 127.0.0.1:18660
python scripts/run_recommendation_dev.py worker
python scripts/run_recommendation_dev.py web      # frontend/build/web, 127.0.0.1:18661
python scripts/check_recommendation_integration.py
streamlit run playground/main.py
```

DB 접속 정보는 기존 `.env`의 읽기 전용 값을 쓰고 파일을 수정하지 않는다. Flutter 경로에 한글이 있으면 `flutter analyze`가 분석 서버 오류로 멈추므로 영문 경로의 링크에서 실행한다.

## 11. 팀원 인계

- 검수 담당: `human-review-with-context.csv`의 role/is_required/reason 304행, `recommendation-evaluation-30.csv` 30건을 독립 작성.
- Backend 담당: CP-1 검토·승인, #119 병합 시점 결정.
- 데이터 담당: 네이버 데이터랩 실측 파일이 있으면 menu_popularity 적재 계약으로 전달.

## 12. 남은 문제·미검증

- OS 파일 선택 대화상자와 모바일 카메라, Android/iOS 빌드는 미검증.
- 앱의 메뉴 이름·완성 사진 경로는 Backend 카탈로그 제목 검색과 기준 레시피(reference plan)를 쓴다. 미등록 메뉴의 웹 검색(Tavily)·Agent Planning 경로(`menu_plan.py`)는 Streamlit에서만 동작하고 앱에는 연결되지 않았다. Agent Planning을 앱에 쓰려면 Backend Planning 계약(C1) 확장이 필요하다.
- 재료 0개 + 취향 추천은 임베딩이 요리명·재료 중심이라 맛·분위기 질의 품질이 낮다(예: "매콤한 국물" → 매운락교무침).
- HEURISTIC 추천은 물·소금 같은 기본 재료를 "부족한 재료"로 표시한다(점수 계산에서는 제외).
