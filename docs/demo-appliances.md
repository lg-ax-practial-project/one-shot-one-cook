# 회원별 시연 가전

2026-12-14 김민 요청: 지정된 팀원들이 Google 계정으로 로그인하면 BEF3WBQT 인덕션과 MLJ39KR 광파오븐을 각각의 회원에게 시연용으로 준비한다. 아직 가입하지 않은 팀원도 첫 로그인에서 동일하게 처리한다. 일반 가입자는 대상이 아니다.

## 구현

기존 `users → user_appliances → appliance_specs`를 사용하며 스키마/환경변수 추가는 없다. 운영자 전용 CLI가 승인된 팀원의 이메일 해시를 비공개 records(kind=demo_team_email, owner=_auth)에 저장한다. 이메일 원문과 해시는 코드·PR·로그에 넣지 않는다. 아직 가입하지 않은 사람의 users/social_accounts를 미리 만들지 않는다.

Google ID token 검증 후 email_verified=true인 Gmail 주소를 정규화(strip/lower)해 비공개 목록과 정확히 비교한다. 점/플러스 별칭을 임의로 합치지 않는다. 해당 계정이면 회원 생성/조회 후 기존 회원 ID에 두 가전을 준비하고 JWT를 발급한다. 이메일은 자격 확인에 일시적으로만 사용하며 회원 매핑은 기존 provider/sub로 유지한다. 외부·미검증 이메일과 일반 회원에게는 생성하지 않는다. 실패하면 가전 준비만 savepoint로 되돌리고 Google 로그인은 유지한다. /v1/me의 demo_appliance_status=unavailable로 준비 실패를 구분한다. 기존 화면의 목록 조회/빈 상태 처리는 유지한다. 설정 복구 후 재로그인하면 재시도한다.

시연 행은 `registered_via=mock`, `connection=not_connected`, `thinq_device_id=NULL`로 저장한다. 실제 ThinQ 기기 ID나 연결 성공을 만들지 않는다. 기존 `GET /v1/user-appliances` 및 등록 응답에 `is_demo` boolean을 추가한다. #176의 디자인과 '우리 집 가전' 버튼/목록 조회 경로를 그대로 활용하고, 목록의 상태 문구에 모델 코드·시연용·실물 미연결만 표시한다. 홈 요약 카드, HTML/CSS, Flutter 화면과 흐름은 변경하지 않는다. JWT의 회원 ID로 기존 `/v1/me`와 목록을 조회하므로 재로그인에도 같은 행을 가져온다.

CLI의 기본 동작은 조회/검증뿐이며 `--apply`가 있어야 기록한다. 가전 준비는 기존 Google 회원 여부, 정확한 모델/품목, 같은 모델의 기존 가전을 확인한다. 반복 실행은 추가 0건이며 수동 등록·실물 연결·삭제된 기록과 충돌하면 덮어쓰지 않는다. 일반 회원 API로 시연 등록을 요청할 수 없다. 실제 회원 ID와 팀원 이메일은 Git에서 제외한 비공개 대상 파일로만 입력한다.

```text
backend에서 필요한 실행 환경변수 설정 후:
python -m scripts.configure_demo_team --team-file <비공개-팀원.json>
python -m scripts.configure_demo_team --team-file <비공개-팀원.json> --apply

기존 특정 회원의 명시적 사전 등록이 필요한 경우:
python -m scripts.seed_demo_appliances --target-file <비공개-대상.json>
python -m scripts.seed_demo_appliances --target-file <비공개-대상.json> --apply
```

팀원 파일은 emails 배열, 특정 회원 대상 파일은 user_id 필드가 있는 JSON이다. 실제 값은 공유하지 않는다. DB 이전 시 users/social_accounts/user_appliances와 records의 비공개 자격 목록 및 준비 상태를 함께 복원해야 한다. 이미 로그인한 팀원도 코드/목록 반영 후 Google 로그인을 다시 진행하면 준비된다. 저장된 JWT의 새로고침만으로는 이메일을 다시 검증하지 않으므로 최초 한 번은 Google 로그인이 필요하다. 준비된 가전은 재접속에도 유지된다. 팀 자격 철회는 관리자가 해당 자격 record의 enabled를 false로 바꾸며, 이미 등록된 가전을 자동 삭제하지 않는다.

## 실제 ThinQ와의 구분

로컬 실제 PAT 호출은 처음 401/1309(권한 부족), 새 PAT로 재시험한 GET /devices는 2026-12-14 HTTP 200 및 빈 배열이었다. 이는 실제 목록 조회 성공의 근거이며 두 모델의 실물 존재/지원/원격 제어 성공의 근거가 아니다. 이번 등록은 그 결과와 별개로 사용자 승인 아래 준비한 시연 데이터다. 빈 목록이나 인증 실패를 일반 사용자에게 성공으로 바꾸는 자동 fallback은 추가하지 않는다. PAT도 서비스에 배포하지 않는다.

모델은 DB 카탈로그 및 기존 설명서 가이드에 있는 것을 사용한다. ThinQ 지원 상태는 unverified로 유지한다. 실제 조리·수치 변환·가열 제어는 이번 검증 범위가 아니다.

## 검증

- SQLite API/로그인/대상 검증 60개 통과, PostgreSQL 전용 5개는 해당 실행에서 건너뜀.
- 격리한 로컬 PostgreSQL 시연 등록/Google 로그인 테스트 11개 통과. 팀원의 최초/재로그인 준비, 중복 실행 0건, 다른 회원의 목록/내 가전 ID 비노출, 비팀원·미검증 이메일 제외, 일반 API에서 mock 등록 422, 기존 수동 가전 충돌 시 로그인 유지/부분 생성 없음 확인.
- 실제 로컬 Google 회원에 두 모델 사양을 준비해 처음 등록 2건, 재실행 0건 확인. 공유 DB에는 테스트용 가전을 만들지 않았다.
- 최신 #176 기준 Flutter analyze, 테스트 61개 및 release 웹 빌드 통과. 현재 체크아웃의 API를 로컬 Docker 18096에서 실행하고 임시 로컬 앱 JWT로 실제 HTTP 조회해 두 모델·is_demo=true·실물 미연결·/me 목록 일치를 확인했다. 이 시험은 Google OAuth를 새로 수행한 시험과 구분한다. 실제 화면과 DEV 반영은 후속 확인 결과로 구분해 기록한다.
- 기존 로컬 초안의 홈 요약 카드에서 혼합 캐시 오류가 발견됐다. 최신 #176 기준으로 해당 UI 변경을 모두 제외해 오류가 난 DOM 영역 자체를 추가하지 않는다. 프론트 변경은 기존 가전 목록의 상태 문구 한 곳뿐이다. 이전 로컬 초안은 별도 체크아웃에 보존했다.
