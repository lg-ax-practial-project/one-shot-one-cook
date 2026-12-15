# 손질 도움말 API

## 범위

조리 단계 문장의 썰기 표현을 규칙 코드로 감지하고 PostgreSQL `oneshot.preparation_help`를 읽는다. 사진 판정, Agent 내부 로직, 기존 계획·plan_hash·조리 진행 상태, 프론트 화면은 바꾸지 않는다. 새 모델·키·외부 API 호출은 없다.

## 인증과 공개 상태

기존 Bearer 인증과 Redis 요청 제한을 사용한다. 기본 조회는 `published`만 반환한다. 인증된 개발 환경(`local`, `test`, `dev`, `development`)에서만 명시적 `include_draft=true`로 초안을 미리 볼 수 있다. 다른 환경은 403이다. 원본 14건은 현재 draft이며 이 PR이 자동 공개하지 않는다. 이미지 사용 허락·내용 검수는 별도이며 프론트에서 미검수 이미지 주소를 자동 표시하지 않는다.

## 문장에 맞는 도움말

`GET /v1/preparation-help?q=감자를%20깍뚝썰어%20주세요&include_draft=true`

```json
{
  "matches": [{"help_id": "dice", "matched_text": "깍뚝썰", "start": 4, "end": 7}],
  "items": [{"help_id": "dice", "version": 1, "category": "technique", "title": "깍둑썰기", "aliases": [], "description": "예시 설명", "steps": ["예시 순서"], "tips": [{"label": "원샷 TIP!", "text": "예시 팁"}], "image_refs": [], "source": {}, "status": "draft"}],
  "common": [],
  "preview": true
}
```

본문은 형식 예시다. 실제 공통 도움말 4건은 common에 따로 반환한다. 해당 단계용 items와 섞어서 전부 표시하지 않는다. matches는 문장 등장 순서·NFC 정규화 후 문자 위치를 보존하며 같은 종류가 여러 번 나오면 각 위치를 반환한다. items는 ID별 한 건이다. 재료별 자동 귀속이나 사진 판정 목표 변경은 하지 않는다. 여러 기법이 감지되면 프론트에서 각각 선택하도록 연결한다. 애매한 문장은 사진 판정의 확정 조건으로 사용하지 않는다.

지원 ID: slice, julienne, round, dice, mince, diagonal, thin_slice, flat_square, half_moon, rotary_peel. 명시적 기법이 없고 썰기 동사가 있으면 slice로 연결한다. `야채 썰기`를 julienne으로, `다진 마늘을 넣기`를 mince로 보지 않는다. 단순한 부정형은 제외하지만 자연어 전체 의미를 판별하는 기능은 아니다. aliases는 콘텐츠 메타데이터이며 검수하지 않은 DB 문구가 코드 감지 규칙을 자동 변경하지 않는다.

감지되지 않으면 matches/items가 빈 배열이다. 감지됐어도 공개된 자료가 없으면 items는 비어 있을 수 있다. common은 별도로 계속 조회할 수 있다. 도움말 누락을 조리 실패로 처리하지 않는다.

## ID 조회

`GET /v1/preparation-help/dice?include_draft=true`

허용 상태 중 가장 높은 version 한 건을 반환한다. 미존재·draft 비공개·retired는 404. DB 연결/권한/테이블 오류는 기존 CATALOG_UNAVAILABLE 503이며 fixture로 대체하지 않는다. 조회 요청이므로 Idempotency-Key와 요청 본문은 없다.

## 마이그레이션

`DATABASE_URL`을 대상 DB로 설정하고 backend에서 `python -m alembic upgrade head`를 실행한다. 0006_preparation_help는 새 DB에 테이블을 생성하고, 이미 수동 생성한 테이블은 컬럼·타입·NOT NULL·기본값·복합 기본키 일치를 검증한 뒤 채택한다. 불일치하면 실패하고 데이터를 덮어쓰지 않는다. 소유자·접근 권한은 환경별 운영 정책을 유지한다. 신규 DB의 서비스 읽기 권한은 인프라 운영자가 확인한다. 자동 시드·자동 publish·자동 downgrade는 없다. 원문 CSV/사진과 실제 접속 정보는 PR에 포함하지 않는다. updated_at은 수정 시 관리 도구가 명시적으로 갱신한다.

## 검증

`python -m pytest tests/test_preparation_help.py tests/test_contract.py -q`

`RECORDS_TEST_DATABASE_URL`을 disposable 로컬 PostgreSQL admin DB로 설정하면 `tests/test_preparation_help_migration.py`에서 새 DB의 전체 migration과 기존 테이블 채택·데이터 보존·불일치 거절을 시험한다. 공용 RDS에 pytest를 연결하지 않는다. 실제 RDS HTTP 검증 결과는 PR 본문에 구분 기록한다.
