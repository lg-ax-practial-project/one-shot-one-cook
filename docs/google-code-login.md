# Google 코드 방식 팝업 로그인

2026-12-14 김민·김아현 요청: 기존 D-1 버튼 클릭 한 번으로 Google 인증 팝업을 열고 앱 중간 안내 dialog를 제거한다. 기존 Google 회원 provider/sub 매핑·앱 JWT·동의·가전은 기존 서비스를 재사용한다.

프론트는 기존 googleLogin 액션을 사용한다. 최상위 브리지 oneCookGoogleLogin은 GET /v1/auth/google/start를 팝업으로 열고, GET /v1/auth/google/callback은 인증 코드 교환 후 {type:onecook-google, token, display_name?}을 같은 origin의 opener에 postMessage로 전달한다. 브리지는 origin/source 확인 후 기존 Flutter 형식 {token, displayName?} JSON 문자열로 반환한다. 별도 POST /google/code는 추가하지 않는다. 토큰은 URL에 넣지 않는다.

서버는 state/HttpOnly Lax 쿠키, PKCE S256 및 기존 ID token 서명·audience·만료·nonce 확인/일회 소비를 사용한다. scope는 openid/email/profile이며 Google API의 추가 데이터 접근이나 offline refresh token은 요청하지 않는다. Google 계정 선택/동의 화면은 계정 상태와 Google 정책에 따라 표시된다. 팝업 차단·취소·시간 초과 시 재시도 안내한다.

## 설정

기존 GOOGLE_CLIENT_ID와 APP_JWT_SECRET 재사용. 추가 GOOGLE_CLIENT_SECRET은 서버 비공개 설정에만 저장하고 GOOGLE_REDIRECT_URI는 환경별 단일 확정 주소로 설정한다. 배포/롤백 스크립트에 두 변수 주입이 필요하며 Compose 연결 변경은 담당자 승인이 필요하다.

Google 콘솔의 기존 웹 클라이언트 승인된 리디렉션 URI에 아래 두 주소를 등록한다.
- http://localhost:8183/v1/auth/google/callback
- https://d15uha3pqt17lt.cloudfront.net/v1/auth/google/callback

로컬 실제 Google 인증은 Client Secret과 URI 등록 후 확인한다. 자동 테스트에서 Google 코드 교환/서명 검증 응답은 모의 처리한다. 기존 GIS ID token 로그인 API는 유지하지만 새 버튼은 서버 코드 방식을 사용하므로 배포 전 설정을 준비해야 한다. 카카오 콜백 display_name 연동과 같은 PR에 포함한다.

공식 출처: https://developers.google.com/identity/protocols/oauth2/web-server (2026-12-14 확인)
