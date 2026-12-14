# Google 웹 로그인

2026-12-14 김민 요청: LG EMP 로그인 제외, Google부터 웹에서 구현하고 Kakao·Android는 후속으로 진행한다. 기존 D3의 게스트 인증에 회원 인증을 추가한다. 기존 게스트 이력은 회원에게 자동 이전하지 않는다.

## 흐름과 저장

공식 Google Identity Services 버튼 → 서버가 Google ID token의 서명·발급자·대상 클라이언트·만료·nonce 검증 → `users` 및 `social_accounts(provider, provider_subject, user_id)` 생성·조회 → 앱 전용 HS256 JWT 발급 → 기존 `/v1/me`로 동의·가전·활성 조리 조회.

이메일로 계정을 합치지 않는다. Google의 `sub`를 계정 식별에 사용하며 이메일·이름·사진·Google ID token은 저장하지 않는다. 실제 계정 매핑은 SQLite/PostgreSQL 테이블에, 앱 세션은 기존 records에 만료 정보와 JWT jti의 해시로 저장한다. JWT는 24시간 후 만료한다. 만료 후 구글 로그인을 다시 진행한다. 웹 토큰은 sessionStorage에 보관되어 같은 탭의 새로고침을 지원한다. 명시적 로그아웃·탈퇴·게스트 이력 이전은 이번 범위 밖이다.

5분짜리 nonce는 DB와 HttpOnly/SameSite=Strict 쿠키로 브라우저에 연결하며 성공 시 한 번만 소비한다. 외부 Google 장애·잘못된 인증은 실패로 응답하며 Mock 인증으로 전환하지 않는다. 로그인 API는 기존 Redis에서 IP 단위 분당 60건으로 제한한다. 프록시 환경에서는 서버에 보이는 프록시 IP를 공유할 수 있으므로 실제 클라이언트 IP 전달 정책은 배포 시 확인한다.

## 설정

- `GOOGLE_CLIENT_ID`: 웹 OAuth 클라이언트 ID.
- `APP_JWT_SECRET`: 최소 32바이트의 충분히 무작위인 비밀키. 환경변수/비밀 저장소로 주입하고 API 인스턴스들에서 동일하게 유지한다. 키가 바뀌면 기존 회원 JWT는 무효가 된다.
- 위 설정이 없으면 Google 로그인만 503으로 닫힌다. 기존 게스트 인증은 유지한다.
- Google Client Secret 및 리디렉션 URI는 이 JavaScript 콜백 방식에 사용하지 않는다. 승인된 JavaScript 원본에 실제 웹 접속 origin을 등록한다.
- Google 요청 권한은 기본 로그인에 필요한 openid/email/profile뿐이다. Google 콘솔 Testing 상태에서 기본 로그인 예외를 적용할 수 있으나 실제 팀 외 계정 로그인은 별도 검증한다.

## DB와 배포

PostgreSQL은 배포 전 `backend`에서 대상 DB의 `DATABASE_URL`로 `python -m alembic upgrade head`를 실행해 `0005_social_accounts`를 적용해야 한다. 앱 시작 시 운영 스키마를 자동 생성하지 않는다. SQLite 개발 환경은 initialize에서 테이블을 추가하며 기존 데이터를 삭제하지 않는다. 기존 사용자의 가전 연결은 회원 ID로 조회하므로 Google 로그인만으로 다른 사용자의 PAT 또는 가전을 공유하지 않는다. ThinQ 및 가전 사전 등록은 이번 변경에서 구현하지 않는다.

기본 Compose와 EC2 Compose에 두 환경변수 전달 경로를 추가했다. 기본값은 빈 값이며 Jenkins 실행 환경의 실제 비밀키 주입은 별도 필요하다. 해당 비밀키 주입·마이그레이션·배포 승인 절차를 완료한 후 DEV에서 재검증한다. 문제가 있으면 로그인 환경변수를 비워 기능을 닫거나 이전 이미지를 배포한다. 이미 생성한 계정 매핑이 있으면 migration downgrade는 거절하며 테이블을 보존한다.

## 로컬 실행과 검증

백엔드 패키지는 requirements.txt, migration 패키지는 migrations/requirements.txt를 설치한다. 별도 로컬 PostgreSQL과 Redis를 사용하고 환경변수를 설정해 API를 `0.0.0.0:8080`에서 실행한다. `frontend`에서 `flutter build web --release` 후 저장소 루트에서 `python scripts/google_web_preview.py`로 등록된 `http://localhost:8183` 원본에 접속한다. API 호스트 매핑이 다르면 `ONESHOT_PREVIEW_API`를 로컬 API 주소로 지정한다. 프리뷰 서버는 loopback에서만 실행하는 개발 도구다.

2026-12-14 검증: SQLite에서 Google·게스트·기존 API 관련 60개 테스트 통과, 격리한 로컬 PostgreSQL에서 Google 인증 5개 및 runtime migration 3개 통과. 프론트 기존 흐름 19개 및 Google 동의 복구 2개 통과. Flutter analyze·웹 release 빌드 통과. 자동 테스트의 Google 인증 결과는 모의 응답이고 실제 OAuth 검증과 구분한다. 로컬 HTTP에서 웹·스크립트·ready·challenge 200 확인.

김민이 직접 `http://localhost:8183`에서 실제 Google 계정 로그인 후 동의 화면 진입, 동의 저장 후 새로고침→시작하기→추가 로그인/동의 없이 홈 복귀를 확인했다. 서버는 실제 Google 서명 검증 경로를 사용했으며 Mock 로그인은 없다. 격리 PostgreSQL에 Google social account 1건과 회원 세션 1건이 생성됐음을 직접 확인했다. 가전 사전 등록·조회 실사용, 전체 조리 이력 연계, 팀 외 계정, Android는 미검증이다. 로컬은 별도 빈 카탈로그 DB를 사용하므로 DEV 가전·레시피가 보이는 환경과 다르다. PR·병합·DEV 배포는 별도로 확인한다.

출처(2026-12-14 확인): [Google 서버 ID token 검증](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token), [JavaScript API](https://developers.google.com/identity/gsi/web/reference/js-reference), [대상·Testing 예외](https://support.google.com/cloud/answer/15549945?hl=en).
