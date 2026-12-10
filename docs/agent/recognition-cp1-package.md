# CP-1 승인 요청 자료: 추천 데이터 공용 DB 적재

상태: **승인 대기**. 이 문서의 어떤 단계도 공용 PostgreSQL에 아직 실행하지 않았다. 아래 수치는 로컬 Docker 사본(`127.0.0.1:55439/recommendation_v4_catalog`, 공용 카탈로그 1,676건 스냅샷 복사본)에서 확인한 값이다.

## 1. 무엇을 바꾸나

| 대상 | 변경 | 원본 영향 |
|---|---|---|
| `oneshot.recipes` | `UNIQUE(recipe_id, version)` 제약 1개 추가 (`uq_recipe_id_version`) | 데이터 변경 없음. 기존 행이 이미 유일해야 추가된다 |
| `oneshot.recipe_ingredient_roles` | 새 테이블 + 재료 key 검증 트리거 | 없음 (새 테이블) |
| `oneshot.menu_popularity` | 새 테이블 | 없음 (새 테이블) |
| `dishes`, `recipes`의 내용, `ingredients` JSONB | 변경하지 않음 | 적재 스크립트가 적재 전후 원본 해시를 비교한다 |

마이그레이션 파일: `backend/migrations/versions/0003_recommendation_data.py` (revision `0003_recommendation_data`, down `0002_d4_catalog`).
공용 DB 현재 상태(읽기 전용 조회, 2026-12-09): 두 테이블 모두 없음, `recipes` 1,676건.

## 2. 순서

1. **백업**: 공용 DB 관리자가 `oneshot` 스키마 전체를 덤프한다 (`pg_dump -n oneshot -Fc`). 덤프 파일 위치와 시각을 기록한다.
2. **사전 확인 (읽기 전용)**: `SELECT recipe_id, version, count(*) FROM oneshot.recipes GROUP BY 1,2 HAVING count(*)>1;` 결과 0행이어야 한다.
3. **마이그레이션**: `backend/migrations`에서 `DATABASE_URL=postgresql+psycopg://...` 설정 후 `python -m alembic upgrade 0003_recommendation_data`.
4. **역할 라벨 검증만 실행** (쓰기 없음): `python scripts/load_recommendation_data.py --database-url <공용> roles backend/.local/recommendation-v5-data/llm-full-v2/summary.json --source LLM`
5. **역할 라벨 적재**: 같은 명령에 `--apply --cp1-approved`. 이어서 사람 검수 25건을 `--source MANUAL`로 적재해 같은 key의 LLM 값을 덮어쓴다.
6. **인기도 적재**: `python scripts/load_recommendation_data.py --database-url <공용> --apply --cp1-approved popularity load --rows backend/.local/recommendation-v5-data/popularity-rows.full.json`
7. **사후 확인**: 아래 4절의 쿼리.
8. **기능 플래그는 별도 승인**: `RECOMMEND_ROLE_MODE`, `RECOGNITION_POPULARITY_ENABLED`, `RECOGNITION_LLM_REVIEW_MODE`는 운영 설정 변경이라 총괄 승인 후에만 바꾼다. 적재만으로는 운영 동작이 바뀌지 않는다 (기본값 HEURISTIC, 인기도 꺼짐, LLM 검토 꺼짐).

각 적재는 한 트랜잭션의 UPSERT라서 같은 파일을 다시 넣어도 결과가 같다 (로컬에서 2회 적재로 확인).

## 3. 되돌리기

- 데이터만 되돌릴 때: `DELETE FROM oneshot.menu_popularity WHERE normalization_version='datalab-anchor-log-v1';` / `DELETE FROM oneshot.recipe_ingredient_roles WHERE label_version IN ('ingredient-role/v2', ...);`
- 스키마까지 되돌릴 때: `python -m alembic downgrade 0002_d4_catalog` (두 테이블, 트리거 함수, 유일 제약 삭제). 원본 `recipes`·`dishes` 내용은 처음부터 건드리지 않으므로 복구 대상이 아니다.
- 최후 수단: 1단계 덤프로 `pg_restore`.

## 4. 사후 확인 쿼리

```sql
SELECT role_source, label_version, role, count(*) FROM oneshot.recipe_ingredient_roles GROUP BY 1,2,3 ORDER BY 1,2,3;
SELECT count(DISTINCT (recipe_id, recipe_version)) FROM oneshot.recipe_ingredient_roles;   -- STRICT 커버리지
SELECT status, count(*), min(score), max(score) FROM oneshot.menu_popularity GROUP BY 1;
SELECT count(*) FROM oneshot.recipes;   -- 1,676 그대로
```

## 5. 로컬 사본에서 확인한 결과

2026-12-09, 코드 05c8846 기준. 전체 근거는 `docs/evidence/recognition/final/recognition-final-report.md`.

| 확인 항목 | 결과 |
|---|---|
| 역할 라벨 | LLM(ingredient-role/v2) 1,676개 레시피 17,860행 + 사람 검수 25개 레시피 304행 = 18,164행. 재료 key 불일치 0, 해시 누락 0 |
| STRICT 커버리지 | 1,676/1,676 레시피 (100%) |
| 인기도 | 1,676행: MEASURED 773, INSUFFICIENT_DATA 903 (FIXTURE 40행 삭제 후 적재) |
| 멱등성 | 역할·인기도 모두 같은 파일 2회 적재 후 행 수·값 동일 |
| 원본 | 적재 전후 `recipes` 해시 동일(`original_recipes_unchanged: true`) |
| 사람 검수 대기 | 자동 검사 이상치 880개 레시피, 무작위 표본 40개, 시연 메뉴 35개 검수 CSV 준비. LLM 라벨은 `role_verified=false`로 적재 |

## 6. Planning·Cooking 영향

- Planning과 Cooking은 두 새 테이블을 읽지 않는다. 역할 라벨의 `is_required` 정의(요리 정체성 기준, evaluation-policy-v1 D1)는 Recognition 추천 전용이며 Planning의 재현 기준, Cooking의 안전 계약을 바꾸지 않는다.
- `recipes`에 추가되는 유일 제약은 기존 데이터와 충돌하지 않으며 Planning의 레시피 버전 고정(`recipe_id`+`version`)과 같은 의미다.
- 추천 결과 형식은 하위 호환이다: `allergy_check_candidates`, `safety_notice`는 기본값이 있는 새 필드다.
