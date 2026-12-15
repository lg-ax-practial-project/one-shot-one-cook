# 로컬 ThinQ 조회와 Mock fallback

2026-12-15 김민 요청. 로컬에서만 공용 시연 PAT의 실제 목록 조회 후 빈 목록/허용 오류일 때 Mock 어댑터로 전환하고 로그인 회원 소유의 두 모델을 저장한다. 개인 ThinQ 계정 연동이나 실제 기기 등록·제어가 아니다.

## 동작

인증된 `POST /v1/user-appliances/demo-sync` → 실제 LG `GET https://api-kic.lgthinq.com/devices` 1회 → 빈 response 배열이면 Mock 어댑터 → 기존 user_appliances에 BEF3WBQT/MLJ39KR 준비 → 기존 `GET /v1/user-appliances`로 조회.

실제 요청은 bearer PAT와 x-api-key/x-country(KR)/x-client-id(UUID)/x-message-id(base64url UUID)/x-service-phase(OP) 헤더를 사용한다. 공식 SDK의 공개 서비스 API key는 로컬 설정에만 주입한다. 런타임에 GitHub에서 키를 내려받지 않는다. 실제 응답 원문·PAT·기기 ID는 로그/DB 결과 기록에 저장하지 않는다.

Mock은 ThinQ 목록의 messageId/timestamp/response 배열 형태를 사용하며 deviceId는 mock-으로 명시한다. 모델 사양은 기존 카탈로그로 검증한다. 실제 DB에는 registered_via=mock, connection=not_connected, thinq_device_id=NULL로 저장한다. 앱 API는 source=mock/fallback_reason/physical_connection=false/real_query와 별도의 thinq_response를 반환한다. 모의 응답 전체가 실제 ThinQ 응답이라는 의미는 아니다.

## 허용 조건

- 실제 200 + 정상 response=[]: empty_device_list.
- 연결 실패/시간 초과: network_unavailable. 요청은 connect 3초/read 5초 제한, 자동 재시도 없음.
- HTTP 429/500/502/503/504: temporary_http_error.
- 401/403, TLS 검증 오류, 그 외 HTTP, 잘못된 응답: fallback 없이 오류. 인증 실패를 실물 가전 부재로 해석하지 않는다.
- 실제 목록이 비어 있지 않으면 409 SHARED_PAT_HAS_REAL_DEVICES. 공용 PAT의 실제 기기를 다른 회원에게 복제하지 않으며 자동 Mock 전환도 하지 않는다.
- DB 실패/수동 가전 충돌: 부분 생성 없이 오류. 기존 수동 가전/연결된 가전/삭제 기록은 덮어쓰지 않는다.

## 로컬 제한

LOCAL_THINQ_DEMO_ENABLED=1, APP_ENV=local, RECORDS_BACKEND=postgresql 및 DB hostname이 localhost/127.0.0.1/host.docker.internal일 때만 동작한다. 기본 OFF이고 dev에서도 차단한다. 설정은 THINQ_PAT/THINQ_CLIENT_ID/THINQ_API_KEY이며 실제 값은 Git 제외 .local/runtime.env로만 주입한다. Compose/DEV/SSM은 변경하지 않는다.

외부 호출을 마친 뒤 DB 트랜잭션을 열어 회원별 저장과 출처 기록을 함께 커밋한다. 반복 호출은 목록을 다시 실제 조회하지만 가전은 중복 생성하지 않는다. 저장되는 demo_appliance_setup 기록은 실제 조회 결과의 건수/HTTP 상태, fallback 사유, 모델 코드, 확인 시각만 포함한다.

이번 단계는 명시적 로컬 API 시험이다. 기존 Google/Kakao 로그인 자동 준비 흐름은 변경하지 않았고 프론트 버튼도 추가하지 않았다. 따라서 로그인만으로 이번 ThinQ 조회가 자동 실행되는 것은 아니다. 다음 단계의 로그인/가전 관리 UI 연결은 별도다. 기존 로그인은 준비 상태 기록을 갱신할 수 있으므로 이번 시험 근거는 별도 비밀값 제외 JSON으로 보관한다.

## 실제 검증

실제 저장된 새 PAT로 HTTP 200/가전 0개를 확인했고 fallback_reason=empty_device_list, source=mock, 두 모델 신규 생성 2건·반복 호출 신규 0건, 기존 목록 API 및 PostgreSQL 출처 기록을 확인했다. 별도의 합성 로컬 소셜 회원과 임시 앱 JWT를 사용했으며 새 Google/Kakao OAuth 시험은 아니다. 실제 ThinQ 호출은 모의 처리하지 않았다.

기존 로컬 카카오 회원에는 수동 가전 2대가 있어 DEMO_MODEL_CONFLICT로 중단됐고 기존 데이터를 보존했다. 신규 시험 회원의 가전은 로컬 DB에만 남는다. 공유 DB와 DEV에는 쓰지 않았다. 별도 자동 테스트는 외부 응답을 모의 처리했으며 관련 23개가 통과했다. 실제 하드웨어/실제 기기 목록/각 오류의 외부 재현/제어는 미검증이다.

공식 근거(2026-12-15 확인): https://github.com/thinq-connect/pythinqconnect (LG Electronics SDK), thinqconnect/const.py와 기존 실제 PAT 요청 대조. 두 모델의 실제 ThinQ 지원 여부는 여전히 미검증이다.
