# FINAL v4 — TASK-1~3 첫 개발 단위

기준 main `bc54841`, 2026-12-09 KST. 추천 실행의 최종 구조는 Backend/Flutter/Streamlit → Recognition Graph → `agent.recommendation`이다. 공통 엔진은 별도 Graph가 아니며 DB·HTTP·LangGraph를 import하지 않는다. 이 PR은 환경·데이터 도구·순수 계산을 준비하는 단위다. Graph와 실제 API 통합은 다음 개발 단위이며 아직 완료로 표시하지 않는다.

## 실제 확인 결과

- 계정 모델 목록에서 `gpt-6.1-terra` 확인. 기존 표시명 설정은 HTTP400 실패, 명시적 개발 프로세스 override로 strict Text 출력 HTTP200 성공(입력38/출력12토큰).
- 같은 모델에 합성 빨간 단색 이미지1장을 보낸 strict Vision 입력 확인 HTTP200(입력62/출력29토큰). 식재료 정확도 평가가 아닌 전송·스키마 검증이다. 환경파일·운영 설정은 수정하지 않았다.
- 정책 변경 전 과거22개 입력으로 Graph/Catalog/Legacy 서비스 함수 결과·지연을 저장했다. 22건 실행 실패0, Embedding1회, Text/Vision0. Legacy가 지원하지 않는 메뉴명은 UNSUPPORTED로 기록. HTTP·독립 정답 평가가 아니다.
- 읽기 전용 snapshot 1,676개 레시피, SHA256 `c0b31c3ac44de21abb89bb804f5fe07b24c92da4fd0173bf9eedd0fc6cd55c1b`. 가라아게 누락 임베딩은 변경하지 않았다.
- 기존25개 레시피·재료304개의 사람 CSV/JSON 빈 양식과 문맥 자료, 독립30건 CSV, 메뉴 ID 참고 목록, CSV 검증/변환 도구를 제공했다. 사람 정답이나 추천 순위는 미리 입력하지 않았다.
- LLM 표본 분류25/25 구조·ID 검증 성공, 입력30,321/출력14,815토큰, API25회. 사람 정답 미확보로 MAIN/필수 정확도는 NOT_MEASURED. 전체 실행은 품질 gate로 차단된다.
- 단가·청구 비용은 검증하지 못해 cost_usd=null/BILLING_RATE_NOT_VERIFIED로 기록했다. 금액을 임의 추정하지 않았고 비용 승인 대기는 없다.
- CSV/엔진 단위22 passed. 로컬 전용 PostgreSQL16의 upgrade/downgrade·기존 레시피 보존·제약 시험1 passed. 전체 Agent/Backend 회귀836 passed / 2 skipped / 3 xfailed(43.74초). skip에는 별도 실행한 opt-in PG 시험과 Windows symlink 시험이 포함된다. xfail은 기존 것이다.
- 최초 sandbox 전체 회귀는 Streamlit의 Windows asyncio socketpair accept에서 중단됐다. 코드 오류로 집계하지 않았고 로컬 소켓 접근을 허용한 재실행의 완료 결과를 위에 적었다.

## 데이터·계산 계약

신규 Alembic revision `0003_recommendation_data`는 기존 `0002_d4_catalog` 뒤에 연결한다. 기존 JSONB 원문은 유지한다. `recipe_ingredient_roles`의 복합 PK는 recipe_id/version/key, 부모 recipes에 중복 없는 (recipe_id,version) 보조 UNIQUE를 추가해 복합 FK를 확보한다. key는 JSONB의 실제 key인지 trigger로 확인한다. 해시는 데이터 도구·조회에서 다시 검증하고 낡은 라벨은 STRICT에 쓰지 않는다.

`menu_popularity.menu_id TEXT`는 dishes.dish_id를 참조한다. 상태·점수·기간·실측 근거·집단별 중복 제약이 있다. 실제 인기 데이터 수집/적재는 아직 수행하지 않았다. ORM 전환 없이 psycopg+Alembic을 유지한다.

엔진은 HEURISTIC/STRICT를 구분하고 추정·정상·보류를 별도 반환한다. 역할과 필수 여부는 독립적이다. 필수재료 group을 MAIN으로 승격하지 않는다. 명시 조건 불일치 제외, 확인 불가 보류, 물·양념만 일치 제외, MAIN/활용 필터·제한 완화, F=0.6C+0.4U와 구간, 비교 가능한 실측 인기/임시 중앙값을 구현했다. 벡터와 F는 합산하지 않는다. 검수/Planning READY를 추천 상태로 덮어쓰지 않는다.

기존 비교 키·별칭 설정을 recommendation/normalization.py와 name_policy.json으로 이동했고 기존 quality import는 호환 재노출한다. 역사적 점수 함수는 기존 경로가 다음 단위에서 Graph로 전환될 때 운영 호출에서 제거한다.

## CP-1 제출 자료 — 공용 DB 미적용

영향: 신규 테이블2개, 부모 레시피 보조 UNIQUE1개, key 검증 function/trigger 각1개. 원문·ID·기존 검증 상태·Planning/Cooking 스키마는 변경하지 않는다. DDL 잠금 및 UNIQUE 인덱스 생성 시간은 테스트 소규모 값으로 운영 시간을 보장할 수 없다.

적용 전: Backend가 대상 DB/현재 Alembic revision/쓰기 권한과 테이블 충돌을 확인한다. DB 관리 절차에 따라 schema와 원본 recipes/dishes, 기존 신규 테이블 존재 시 해당 데이터까지 백업한다. 복구 가능성·백업 위치를 확인한 뒤 maintenance 범위를 정한다. public DB 직접 apply는 승인 전 실행하지 않는다.

순서: (1) CP-1 명시 승인 (2) 검토된 백업 (3) 0003 upgrade 및 제약 확인 (4) 원문 ID/version/hash가 맞는 라벨 파일 검증·트랜잭션 UPSERT (5) 실측 인기 파일 검증·UPSERT (6) 유효 라벨 커버리지·원문 보존 재조회. 운영 STRICT/인기 활성화는 별도 승인이다.

롤백: 소비자가 신규 테이블 부재를 안전하게 처리하는지 먼저 확인한다. 새로 적재한 역할/인기 결과는 파일·DB 백업으로 보존한 뒤 `alembic downgrade 0002_d4_catalog`로 이번 신규 개체와 보조 UNIQUE만 제거한다. downgrade는 신규 데이터 제거를 포함하므로 운영 실행은 별도 승인·백업 후에만 한다. 기존 dishes/recipes 데이터는 로컬 검증에서 그대로 보존됐다.

## 팀원 입력과 남은 작업

검수 담당자에게 [CSV 안내](recommendation-human-review-guide.md)와 로컬 배포 zip을 전달하면 된다. 라벨 비교는 독립 답변을 받아야 진행할 수 있다. 추천30건도 팀원이 독립 작성한다. 그동안 Graph/Backend/Flutter/Streamlit 통합은 진행한다.

남음: 실제 Graph 단일 진입점과 모든 서비스 Adapter, 사용자 선택·페이지 저장·세션 격리, LLM 리뷰/의도/웹 경로, 데이터 UPSERT·인기 도구, 사람 라벨 비교/전체 라벨링, 독립 A/B, 브라우저·Flutter·실제 API 검증. 공용 DB·배포 설정 변경과 운영 활성화는 미수행이다.
