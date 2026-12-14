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
