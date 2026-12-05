# Cooking P0 1단계 개발 기록

## 시작 기준과 READY 자료

2026-12-05, main a8b08eb에서 시작했다. Recognition #41/#43(f64c32c) 병합과 기존 Planning·Streamlit을 확인했다. Backend 공통 계약·Worker·인증·운영 AGENT_MODULE·Docker/CI는 변경하지 않는다. 로컬 D5-IMPL-DETAIL-v1.3.md 및 Recognition 공개 사진/expected.json/평가 자료는 보존하고 이번 PR에 포함하지 않는다.

[READY 부족 분석](ready-data-gap.md)에 실제 함수·필드·현재 충족 여부·확보 방식을 기록했다. 최신 읽기 전용 실측은 레시피1,675(imported, 기준 인분 존재0)/가전76/등록0, 운영 검수 레시피·규칙 파일0이다. 카레1/김치찌개 관련4의 DB 원문만 CANDIDATE로 별도 보존했다. 즉석밥 제목 일치0. 확정 시연 메뉴·모델·실조리 검수는 미확보이며 실제 READY를 생성했다고 주장하지 않는다. 새 LLM/Tavily 수집 Agent나 DB 쓰기는 없다.

기존 Fixture를 재사용해 TestRepository/Provider를 주입하고 실제 run_plan_detailed를 실행했다. F1~F6은 출처/Envelope에 TEST_FIXTURE를 명시한 양성 READY, 기존 Fixture 경로 F7은 LIMITED, 잘못된 입력 F8은 BLOCKED다. Planning의 READY/Fixture 정책은 수정하지 않았다. 양성 테스트는 운영 진입 경로에서 로딩하지 않고 테스트 환경+서버 allow_test_fixture=True로만 실행한다.

## PR 1: 계약·실제 Mock 진입점

`agent.entrypoints.start_cooking_session`과 `handle_cooking_event`는 Pydantic cooking-session/v1 dict를 반환한다. 기존 run_photo_check/resume_photo_check는 Fixture 그대로다. PR 1은 COOKING_ENGINE=mock을 명시해야 하며 production에서 Mock을 거부한다. [최종 계약과 코드 예](../contracts/cooking-session-contract.md).

Mock은 Backend가 전달한 현재 상태만으로 결정론적으로 변경안을 계산한다. Task pending/active/done, Session cooking/finished/cancelled, plan_version/task_revision 이름을 재사용한다. Agent 운영 상태 저장소·DB 쓰기·명령 전송은 없다. Backend receipt 조회와 CAS/트랜잭션·명령 outbox 적용이 필요하다. 병행 작업의 task_revision이 같으면 오래된 전역 버전만으로 유실시키지 않되 최종 적용 전 CAS는 반드시 검사해야 한다.

기존 Planning의 DAG·자원·감독·가전 검증 함수를 재사용한다. 설정 승인→Mock 명령안→Backend 전송 확인→수동 시작 확인을 구분하며 승인만으로 started_at을 만들지 않는다. 서버 Clock을 주입하고 최소시간·명시적 사용자/안전 확인을 검사한다. 타이머/가전 종료는 자동 완료가 아니다. GO_BACK은 안내만 변경하고 계획 duration/DAG/Stage/시간표를 재계산하지 않는다. 중단해도 가전 정지를 보장하지 않는다.

TaskCheck는 선택적 Vision/사용자 확인/필수 안전을 분리한다. P0 1단계 REQUEST_CHECK는 CHECK_NOT_AVAILABLE, observation=null이다. 선택적 체크 미요청/취소는 일반 완료를 막지 않고 필수 확인은 취소로 우회하지 못한다. 실제 Vision은 별도 P0 2단계 범위다.

PR 1 검증: 신규 계약23건, 전체 Agent+최신 Backend **450 passed/1 skipped/실패0**, 20.70초. skip은 기존 Windows symlink 생성 권한 시험이다. 기존 테스트는 삭제/완화하지 않았고 dotenv.load_dotenv를 테스트 실행에서 격리했다. 증거 backend/.local/cooking-pr1-regression.xml. JSON schema와 Mock 시작/이벤트/중복/미지원 응답은 docs/contracts 및 docs/evidence/cooking에 있다. 실제 운영 동시성·DB 재시작 복원·가전 전송 검증은 하지 않았다.

## 외부 호출과 후속 범위

Cooking Mock/엔진 검증의 LLM/Gemini/Embedding/Tavily/ThinQ 호출0. PART 0은 DB 읽기 전용 조회만 수행했다. 실제 조리 최소조건과 정확한 가전 근거는 팀 결정·공식 자료·실조리 시험으로 확보해야 한다. PR 2에서 LangGraph orchestration, 테스트 상태 Adapter, 기존 Streamlit Cooking 탭과 F1~F8 브라우저 검증을 추가한다. 운영 Backend 상태 저장과의 연결은 별도 합의가 필요하다.
