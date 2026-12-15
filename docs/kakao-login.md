# 카카오 웹 로그인 및 시연 가전

2026-12-14 김민 요청. REST Authorization Code 방식이며 기존 users/social_accounts와 앱 JWT/회원 세션 검증을 사용한다. 카카오 회원번호로 매핑하고 Google 회원과 자동 통합하지 않는다. 이메일·프로필 동의를 요청하지 않고 카카오 토큰/프로필은 저장하지 않는다.

기존 카카오 버튼에서 팝업으로 GET /v1/auth/kakao/start를 열고, GET /v1/auth/kakao/callback에서 서버가 토큰 교환 및 사용자 조회를 한다. 5분짜리 일회용 state와 HttpOnly/SameSite=Lax 쿠키를 비교하고 소비한다. 서버에서 생성한 앱 JWT만 같은 origin의 opener에 postMessage로 전달하며 클라이언트는 origin과 popup source를 검사한다. URL에 JWT를 넣지 않는다. callback은 no-store/no-referrer/CSP를 사용한다. 팝업 차단/닫기/시간 초과 시 다시 시도할 수 있다. 브라우저별 팝업 정책과 실폰은 별도 검증이 필요하다.

시연 가전은 비공개 records(kind=demo_team_kakao)에 승인한 카카오 회원번호의 해시만 등록한다. Google 이메일 목록과 독립적이며 일반 카카오 가입자는 대상이 아니다. 지정한 계정이 로그인하면 BEF3WBQT/MLJ39KR 두 대를 자기 회원에 준비한다. 기존 데이터 보존·중복 방지·등록 실패 시 로그인 유지 정책은 Google과 같다. mock/not_connected로 저장하며 실제 ThinQ 연결을 뜻하지 않는다.

운영자: backend에서 환경변수를 설정하고 `python -m scripts.configure_kakao_demo --target-file <비공개파일> --apply` 실행. 파일은 provider_subject 문자열 필드를 갖는 JSON이며 코드/로그/PR에 넣지 않는다. 다른 팀원은 각자의 실제 카카오 회원번호를 확인하고 명시적으로 허용한 후 다음 로그인부터 적용된다. 아직 로그인하지 않은 팀원 전체가 자동 대상이라는 뜻은 아니다.

## DEV 활성화

인프라 담당자가 SSM과 배포/롤백 스크립트에 KAKAO_REST_API_KEY, KAKAO_CLIENT_SECRET, KAKAO_REDIRECT_URI를 추가해야 한다. 시크릿은 SecureString으로 관리한다. DEV URI는 `https://d15uha3pqt17lt.cloudfront.net/v1/auth/kakao/callback`, 로컬은 `http://localhost:8183/v1/auth/kakao/callback`이다. 카카오 콘솔 REST API 키에 둘 다 등록한다. APP_JWT_SECRET은 기존 설정을 재사용한다. 미설정 시 카카오 시작만 LOGIN_DISABLED이며 Google 흐름은 유지된다. Compose 변경이 있어 담당자 승인이 필요하다.

## 검증

실제 로컬 카카오 인증 후 회원 1명/로그인 세션 저장을 확인했다. 해당 회원의 비공개 자격 설정 후 두 가전 생성·반복 준비 시 추가 0건을 확인했다. 김민이 실제 카카오 재로그인 후 우리 집 가전에서 두 모델의 시연용 표시를 확인했다. 최신 main 로그인 디자인 변경을 합친 뒤 Flutter analyze/테스트/release 빌드 통과. 자동 테스트에서 카카오 응답은 모의 처리하며 쿠키 불일치 시 외부 호출 없음, state 재사용 거절, 같은 카카오 계정 재로그인 동일 회원, 비대상 제외 및 중복 등록 방지를 확인했다. 실제 DEV 카카오 인증·실폰은 미검증이다.

공식 문서: https://developers.kakao.com/docs/ko/kakaologin/rest-api (2026-12-14 확인).

## 전체 카카오 회원 시연 모드

2026-12-14 김민 확정: DEV 시연에서는 모든 카카오 회원에게 두 모델을 자동 준비한다. 관리자가 records(kind=demo_settings, owner=_auth, id=kakao_all)의 enabled를 true로 설정하면 local/test/development/dev 환경의 검증된 카카오 로그인에만 적용한다. false 또는 설정 부재 시 기존 개별 허용 목록을 사용한다. production에서는 이 모드를 적용하지 않는다. 회원번호 수집/수동 등록 없이 첫 로그인·재로그인 때 본인 가전을 준비하며 이미 저장한 JWT 재접속만으로는 신규 준비하지 않는다. 가전은 계속 mock/not_connected이며 일반 사용자도 시연 환경에 로그인하면 생성된다. 끄더라도 기존 가전은 삭제하지 않는다. DB 이전 시 이 설정도 함께 복원한다.

## 선택적 표시 이름

카카오 로그인 callback의 기존 postMessage(type=onecook-kakao, token)에 동의한 kakao_account.profile.nickname이 비어 있지 않을 때만 display_name을 추가한다. nickname 동의 필요 상태이거나 값 누락/빈 문자열이면 필드를 생략한다. 닉네임을 DB/JWT/서버 로그에 저장하지 않는다. HTML script 문맥의 < 문자를 유니코드 escape하여 닉네임에 의한 script 종료 삽입을 막는다. 프론트는 display_name을 텍스트로 표시하고 없으면 카카오 사용자로 표시한다. 기존 main의 JS 브리지는 token만 반환하므로 아현 담당 브리지에서 display_name 전달을 연결해야 한다. 콘솔의 카카오 로그인 동의항목에서 닉네임(profile_nickname)을 선택 동의로 설정해야 실제 제공될 수 있다. 추가 동의를 강제로 요청하지 않는다.


## 기존 가입자의 닉네임 추가 동의 (2026-12-15)

콘솔에서 profile_nickname을 선택 동의로 활성화해도 기존 연결 계정에 동의가 자동 추가되지 않는다. 시작 요청에 scope=profile_nickname을 포함해 기존 가입자도 동의할 수 있게 한다. 콘솔에서 해당 선택 동의 설정이 먼저 필요하다. 추가 동의를 거절(access_denied)하면 기존 state/HttpOnly 쿠키 및 미만료 여부를 확인하고 state를 일회 소비한 뒤 scope 없는 로그인으로 한 번만 이어간다. 그 로그인도 취소하면 종료하며 재시도 루프를 만들지 않는다. 이름 없이도 로그인 가능 정책을 유지한다.

김민이 실제 로컬 카카오 추가 동의 후 홈 이름 표시를 확인했다. 로컬 전용 관측에서 kakao_callback_display_name_present=true만 확인했고 실제 이름/토큰은 기록하지 않았다. PostgreSQL 카카오 관련 10개 검사, 별도 SQLite 인증 검사 13개(전용 PG 2개 skip), release 웹 빌드 통과. 로컬 관측 스크립트는 .local에만 있고 배포 코드에 포함하지 않는다. UI/DB/환경변수/SSM 변경은 없다. DEV 다른 사용자 표시는 배포 후 확인한다.
