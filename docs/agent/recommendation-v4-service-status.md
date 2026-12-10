# FINAL v4 — 추천 서비스 통합 상태 (2026-12-09)

[데이터·CP-1 자료](recommendation-v4-data-status.md)의 후속 문서다. 수치는 아래 날짜·커밋 기준이며, 정확도 개선 근거로 테스트 통과 수를 쓰지 않는다.

## 1. TASK별 상태

| TASK | 상태 | 근거 |
| --- | --- | --- |
| A. 변경 복구·PR 정리 | 완료 | #117(데이터·엔진) Ready, #119(Graph·API·Flutter) Draft. main 최신 반영, 새 backend-lint·pip-audit 로컬·CI 통과 |
| B. Flutter·실서비스 검증 | 완료(사진 OS 대화상자 제외) | 아래 8절 |
| C. Recognition 누락 점검 | 완료(미리보기 범위) | 추천 경로 P0 충족. 미등록 메뉴는 앱에서 웹 레시피·Agent Planning 읽기 전용 미리보기(2절) |
| D. 라벨링·CP-1 | 대기 | 사람 정답 CSV 역할·필수 열 0/304 작성, CP-1 미승인 |
| E. 인기도·LLM 검토 | 도구 준비/검증됨 | 인기도 수집·정규화·적재 도구 준비(실측 데이터 없음). LLM 검토 CONDITIONAL 실제 6회 호출로 검증·프롬프트 보정, 기본 OFF |
| F. 성능 평가 | 부분 | 독립 평가셋 30건 0/30 작성 → 정확도 NOT_MEASURED. 과거 22건 재생으로 운영 지표만 비교(7절) |

## 2. 이번 후속 변경

- `frontend/assets/prototype_v7/navigation.js`: 서버 "다음 5개 더 보기" 후 새 5개가 로컬 "더보기" 뒤에 숨던 문제 수정.
- `agent/recognition/recommendation_nodes.py`: 재료 0개 + 취향 없음 + 실측 인기도 없음이면 카탈로그 ID 순 목록 대신 `WAIT_INPUT`(`INGREDIENTS_OR_PREFERENCES_REQUIRED`).
- `agent/recommendation/engine.py`: HEURISTIC에서 `주재료` group이 없을 때 요리명에 들어간 재료(2자 이상)를 MAIN으로 추정. 라벨/STRICT에는 적용하지 않고 결과는 계속 ESTIMATED.

### 12/09 후속 (데이터 대기 중 개발)

- 기본 양념 분리(`82fcc01`): 간장·설탕·물 등은 `missing_seasonings`로 분리, 앱에 "집에 있는지 확인할 기본 양념"으로 표시. 핵심 점수·필수 판정에서 제외.
- 취향 필터(`74edfec`, policy v4.3): `preference_terms`(국물·매운맛·순한맛·고기·해산물·채식·밥·면·디저트·간단·볶음·구이·튀김·샐러드)를 요리명·재료로 확인. 어긋나면 `PREFERENCE_MISMATCH` 거절, 벡터 후보는 60개로 확대하고 범위 밖 후보는 긍정 근거가 있을 때만 ESTIMATED로 허용. "매콤한 국물" → 해장국·김치찌개류(이전: 매운락교무침). 디저트는 고기·해산물 요리 제외.
- LLM 검토 프롬프트(`3f968f9`): 부족 재료는 화면에 따로 표시되므로 그 이유만으로 보류하지 않도록 수정. 수정 전 감자·양파·당근 10건 중 9건 REVIEW → 수정 후 10건 ACCEPT. 실제 호출 6회(입력 9,473 / 출력 3,226 토큰). 근거 `.local/recommendation-v4-llm-review-check.json`.
- 데이터 적재 도구(`10741f9`, `scripts/load_recommendation_data.py`): 역할 라벨(LLM/사람)을 recipe id·version·content hash로 검증 후 UPSERT(LLM 행은 검수 표시 불가, 검수된 사람 행은 미검수 행으로 덮어쓰지 않음). 인기도는 template → DataLab collect(기준어+4개씩) → 기준어 대비 정규화 → 검증·적재. 기본은 검증만, `--apply` 시 한 트랜잭션, 레시피 원본이 바뀌면 롤백, 로컬이 아닌 DB는 `--cp1-approved` 없이는 거부. 로컬 Docker 사본 DB에서 라벨 304행 2회 적재(멱등), 인기도는 가짜 픽스처 40건으로 경로만 확인.
- 메뉴 조리 계획 미리보기(`977ae62`): `POST /v1/menu-plans` → `menu_plan` 작업 → Agent `run_menu_plan_preview`(DB 우선, 없으면 웹 레시피) → `menu-plan-preview/v1`(plan_status, 단계, 도구, 이슈, 출처). 세션·작업·가전 명령을 만들지 않고 `executable`은 항상 false. `AGENT_MENU_PLANNING=1`일 때만 동작(기본 꺼짐, 로컬 개발 스크립트만 켬). 앱은 메뉴 이름 검색 결과가 없거나 완성 사진 메뉴에 레시피가 없을 때 "웹 레시피로 조리 계획 보기"를 띄운다. 계획이 없으면 원문 순서를 "검수 전"으로 표시.
- 웹 레시피 검증: 추출한 요리명이 본문에 그대로 없을 때 검색 결과의 페이지 제목으로 메뉴 일치를 확인. 감바스·치킨 난반이 `MENU_MISMATCH`로 실패하던 것이 FOUND로 바뀜.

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

- Backend·Agent 전체 회귀 872 passed / 2 skipped / 3 xfailed(12/09 후속 후). CI lint(ruff E9/F63/F7/F82) 통과. `flutter analyze` 이슈 없음, `flutter test` 45 passed, `flutter build web` 성공.
- 12/09 앱 재검증(헤드리스 Chrome, 로컬 API·Worker): 재료 3개 추천·더 보기·선택·취향 화면 정상, 기본 양념 구역 표시. 메뉴 이름 "감바스" → 미등록 안내 → 웹 레시피 찾음 → 미리보기(LIMITED, 원문 11단계). `check_recommendation_integration.py` 재실행 통과(멱등·404·409, Graph 추가 실행 0).
- Planning→Cooking 호환성(`.local/recommendation-v4-planning-cooking-compat.json`, 12/08 실제 계획 5건): LIMITED는 `PLAN_NOT_READY`로 거부. 자동 생성 READY(카레라이스 DB, 가라아게 웹, 두 메뉴)는 검수된 cooking 정책이 없어 `COOKING_POLICY_MISSING`으로 거부. 이는 `generated-planning-cooking-draft.md`의 ADAPTER_REQUIRED 설계대로다. 두 메뉴 계획은 Cooking context에 Planning과 같은 자원 수량(user:attention 2, 화구 2)을 넘기지 않으면 `PLAN_STRUCTURE_INVALID`가 먼저 난다.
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
- Backend 담당: CP-1 검토·승인, #119 병합 시점 결정, `menu_plan` 작업 유형과 `/v1/menu-plans` 검토. 생성 계획 실행(C1·Cooking 어댑터)은 별도 합의.
- Cooking 담당: 자동 생성 계획용 정책 어댑터(generated-cooking-policy/v1) 없이는 READY 계획도 시작되지 않는다.
- 데이터 담당: `NAVER_CLIENT_ID/SECRET` 발급 후 `load_recommendation_data.py popularity template → collect → normalize → load`(검증만). 공용 DB 적재는 CP-1 승인 후 `--apply --cp1-approved`.

## 12. 남은 문제·미검증

- OS 파일 선택 대화상자와 모바일 카메라, Android/iOS 빌드는 미검증.
- 앱의 Agent Planning 연동은 읽기 전용 미리보기다. 조리 안내는 여전히 등록 레시피의 기준 레시피 순서로만 시작한다. 생성 계획 실행은 Backend C1 계약과 Cooking 어댑터가 필요하다.
- Planning 자동 생성이 현재 모델에서 레시피 1건에 약 50~60초 걸려 60초 요청 상한에 자주 닿는다(감바스·바스크 치즈케이크 `EXTERNAL_DEADLINE`). 상한은 계약값이라 바꾸지 않았다. 더 빠른 모델 지정 여부는 담당자 결정.
- `.env`의 `PLANNING_LLM_MODEL`/`RECOGNITION_LLM_MODEL`이 표시 이름("GPT-6.1 Terra")이라 API가 거부한다(`LLM_REQUEST_REJECTED`). 로컬 개발 스크립트는 프로세스 안에서만 소문자·하이픈 ID로 바꾼다. `.env`는 수정하지 않았다.
- 취향 필터는 키워드 정책이라 표현이 정책에 없으면 의미 검색에만 의존한다.
