# Cooking P0 개발 기록

## 시작 기준과 READY 자료

2026-12-05, main a8b08eb에서 시작했다. Recognition #41/#43(f64c32c) 병합과 기존 Planning·Streamlit을 확인했다. Backend 공통 계약·Worker·인증·운영 AGENT_MODULE·Docker/CI는 변경하지 않는다. 로컬 D5-IMPL-DETAIL-v1.3.md 및 Recognition 공개 사진/expected.json/평가 자료는 보존하고 이번 PR에 포함하지 않는다.

[READY 부족 분석](ready-data-gap.md)에 실제 함수·필드·현재 충족 여부·확보 방식을 기록했다. 최신 읽기 전용 실측은 레시피1,675(imported, 기준 인분 존재0)/가전76/등록0, 운영 검수 레시피·규칙 파일0이다. 카레1/김치찌개 관련4의 DB 원문만 CANDIDATE로 별도 보존했다. 즉석밥 제목 일치0. 확정 시연 메뉴·모델·실조리 검수는 미확보이며 실제 READY를 생성했다고 주장하지 않는다. 새 LLM/Tavily 수집 Agent나 DB 쓰기는 없다.

기존 Fixture를 재사용해 TestRepository/Provider를 주입하고 실제 run_plan_detailed를 실행했다. F1~F6은 출처/Envelope에 TEST_FIXTURE를 명시한 양성 READY, 기존 Fixture 경로 F7은 LIMITED, 잘못된 입력 F8은 BLOCKED다. Planning의 READY/Fixture 정책은 수정하지 않았다. 양성 테스트는 운영 진입 경로에서 로딩하지 않고 테스트 환경+서버 allow_test_fixture=True로만 실행한다.

## PR 1: 계약·실제 Mock 진입점

`agent.entrypoints.start_cooking_session`과 `handle_cooking_event`는 Pydantic cooking-session/v1 dict를 반환한다. 기존 run_photo_check/resume_photo_check는 Fixture 그대로다. PR 1은 COOKING_ENGINE=mock을 명시해야 하며 production에서 Mock을 거부한다. [최종 계약과 코드 예](../contracts/cooking-session-contract.md).

Mock은 Backend가 전달한 현재 상태만으로 결정론적으로 변경안을 계산한다. Task pending/active/done, Session cooking/finished/cancelled, plan_version/task_revision 이름을 재사용한다. Agent 운영 상태 저장소·DB 쓰기·명령 전송은 없다. Backend receipt 조회와 CAS/트랜잭션·명령 outbox 적용이 필요하다. 병행 작업의 task_revision이 같으면 오래된 전역 버전만으로 유실시키지 않되 최종 적용 전 CAS는 반드시 검사해야 한다.

기존 Planning의 DAG·자원·감독·가전 검증 함수를 재사용한다. 설정 승인→Mock 명령안→Backend 전송 확인→수동 시작 확인을 구분하며 승인만으로 started_at을 만들지 않는다. 서버 Clock을 주입하고 최소시간·명시적 사용자/안전 확인을 검사한다. 타이머/가전 종료는 자동 완료가 아니다. GO_BACK은 안내만 변경하고 계획 duration/DAG/Stage/시간표를 재계산하지 않는다. 중단해도 가전 정지를 보장하지 않는다.

TaskCheck는 선택적 Vision/사용자 확인/필수 안전을 분리한다. P0 1단계 REQUEST_CHECK는 CHECK_NOT_AVAILABLE, observation=null이다. 선택적 체크 미요청/취소는 일반 완료를 막지 않고 필수 확인은 취소로 우회하지 못한다. 실제 Vision은 별도 P0 2단계 범위다.

PR 1 검증: 신규 계약25건, 전체 Agent+최신 Backend **452 passed/1 skipped/실패0**, 18.88초. skip은 기존 Windows symlink 생성 권한 시험이다. 기존 테스트는 삭제/완화하지 않았고 dotenv.load_dotenv를 테스트 실행에서 격리했다. 증거 backend/.local/cooking-pr1-regression.xml. JSON schema와 Mock 시작/이벤트/중복/미지원 응답은 docs/contracts 및 docs/evidence/cooking에 있다. 실제 운영 동시성·DB 재시작 복원·가전 전송 검증은 하지 않았다.

## 외부 호출과 후속 범위

Cooking Mock/엔진 검증의 LLM/Gemini/Embedding/Tavily/ThinQ 호출0. PART 0은 DB 읽기 전용 조회만 수행했다. 실제 조리 최소조건과 정확한 가전 근거는 팀 결정·공식 자료·실조리 시험으로 확보해야 한다. PR 2에서 LangGraph orchestration, 테스트 상태 Adapter, 기존 Streamlit Cooking 탭과 F1~F8 브라우저 검증을 추가한다. 운영 Backend 상태 저장과의 연결은 별도 합의가 필요하다.

## PR 2: 진행 엔진·LangGraph·Streamlit

`agent/cooking/graph.py`는 load_context → validate_plan → validate_event → (initialize | apply_step_event | apply_approval_event | apply_progress_event | check_placeholder | abort_session) → compute_actions → validate_proposal → build_response의 유한 그래프다. 실제 조건 분기 노드이며 한 호출에 한 번 실행되고 checkpointer를 쓰지 않는다. Graph와 개발 Mock은 같은 순수 규칙(`engine.py`)을 공유한다. COOKING_ENGINE 기본값은 graph다.

PR 1 보강(3ccc399)을 포함한다: 수락 변경안은 plan_version+1·세션/계획/출처 일치를 Pydantic에서 검증하고, 기기 실제 시작 확인 시 device_status를 unknown으로 되돌려 시작 전에 받은 종료 신호로 새 가열을 완료하지 못하게 한다. validate_proposal은 Agent 응답 자체도 상태 불변식·명령 설정 위조를 재검사한다.

추가 조리(extension) 기록 자리: TaskProgress.extensions(ExtensionRecord). 원본 예상·실제 경과·제안/확인 추가 시간·근거·상태를 계획과 분리해 남기며, 계획 duration/타임라인과 안전 최소 시간은 바꾸지 않는다. 판단 로직은 P0 2단계에서 구현한다. [계약 §6](../contracts/cooking-session-contract.md).

Streamlit Cooking 탭(`playground/cooking_panel.py`)과 개발 전용 상태 Adapter(`playground/cooking_adapter.py`)는 Agent 변경안을 로컬 시험 상태에만 CAS로 반영한다. 운영 세션 저장소가 아니다. TEST_FIXTURE 표시, 가상 서버 시각, 같은 이벤트 재전송, 오래된 task_revision, 직렬화·복원 도구를 제공한다. 기존 Planning 결과가 LIMITED/BLOCKED이면 경고만 표시하고 시작 버튼을 막는다.

검증 결과는 PR 본문과 backend/.local/handoff-status.md에 기록한다. Gemini/LLM/Embedding/ThinQ 호출0.

## PR 3a: 사진 확인 계약·판단 규칙·Graph 분기

check_placeholder 자리에 check_context → resolve_image → observe_image → decide_check → apply_check 노드를 추가했다(체크 지점 없는 단계는 기존 check_placeholder 유지). 관찰은 Provider, 판단은 `check_rules.decide` 순수 함수다. 체크 지점은 레시피 Cooking 정책의 `vision_checkpoint` 데이터이며 P0는 TEST_FIXTURE 3곳(`agent/tests/fixtures/ready_plans/vision_checkpoints.json`)이다. Recognition의 Image Resolver·전처리·호출 예산·오류 분류를 재사용하고 새 Vision 인프라를 만들지 않았다.

PR 3a는 Mock Provider(`COOKING_VISION_PROVIDER=mock`, 개발 환경 전용)만 연결한다. 실제 Gemini는 PR 3b. 규칙·동시성(STALE_CHECK_RESULT, 신뢰 재적용, receipt 중복)·오류(일시/영구, 품질과 분리)·사진 없이 진행·최소 시간·필수 확인 게이트를 단위 테스트 37건으로 검증했다. [계약 §7](../contracts/cooking-session-contract.md).

## PR 3b: 실제 Gemini 관찰·평가·Streamlit 사진 확인

`GeminiCookingVisionProvider`가 PR 3a의 Mock 자리에 들어갔다. Graph·판단 규칙·계약은 그대로이며 모델은 관찰만 하고 판단은 `check_rules.decide`가 한다. 체크 지점 항목에 `value_descriptions`(값별 관찰 의미)를 데이터로 추가했다. 단위 테스트는 가짜 HTTP 클라이언트만 쓰고 실제 API를 부르지 않는다(프롬프트 내용, 429 두 종류, 503, 깨진 JSON, 모르는 항목, 모델·키 누락 시 호출 0회 거절).

Streamlit Cooking 탭: 체크 지점이 있는 단계에만 사진 업로드 또는 평가 샘플 선택, Provider(Mock/Gemini) 선택, 품질·관찰·불확실·기대 상태·근거·재촬영 안내·안전 안내·연장 제안, 완료 확인·연장 확인·거절·취소 버튼, Provider 호출 수와 응답 시간을 보여 준다. 같은 작업·같은 task_revision·같은 사진 해시는 결과를 재사용한다(재호출 없음). "오래된 task_revision 결과 적용" 시험 도구로 STALE_CHECK_RESULT를 확인한다. 체크 지점 출처가 TEST_FIXTURE임을 화면에 표시한다.

### 사진 평가

도구: `python -m agent.cooking.check_cli --eval playground/samples/cooking_checks/expected.json --run-label <이름> --output docs/evidence/cooking_checks/<파일>.json`. 기대 결과(expected.json)는 API 실행 전에 사람이 작성했고 모델 출력을 정답으로 쓰지 않았다. 형식은 [expected.example.json](../../backend/playground/samples/cooking_checks/expected.example.json)이다. 사진과 실제 expected.json은 저장소에 넣지 않는다(공개 사진은 Wikimedia Commons CC 라이선스, 출처 URL·라이선스를 라벨에 기록). 결과 파일에는 파일 이름만 남긴다: [초기 평가](../evidence/cooking_checks/initial-evaluation.json), [재평가](../evidence/cooking_checks/reeval-evaluation.json).

**실제 팀 조리 사진 검증 미실행.** 표본은 공개 사진(PUBLIC_PHOTO) 16장과 그중 일부를 흐림·어둡게·잘라냄·김·반사로 변형한 AUGMENTED 5장, 모두 21장이다. 그중 정량 집계 16장(공개 11, 변형 5), 나머지 5장은 라벨이 애매해 정성 관찰만 했다. 모델 gemini-3.5-flash-lite.

| 실행 | 호출 | 판단 일치(정량) | 품질 일치 | 공개 사진 판단 | 변형 사진 판단 | 재촬영 이유 일치 | 응답 시간 평균 / 중앙 / 최대 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 초기 | 21 | 11/16 | 12/16 | 7/11 | 4/5 | 5/9 | 3.91s / 3.58s / 6.13s |
| 재평가(값 설명 추가, GLARE 정의) | 22 | 12/16 | 12/16 | 7/11 | 5/5 | 5/9 | 3.46s / 4.04s / 6.81s |

기대 판단별(재평가): RETAKE_REQUIRED 9/9, SAFETY_NOTICE 1/1, EXPECTED_STATE 2/5, NOT_YET 0/1. 틀린 경우는 실제 끓는 물에서 김을 과하게 보고 재촬영을 요구하거나 기대 상태를 NOT_YET으로 본 것으로, 모두 완료를 늦추는 안전한 방향이다. 정량 표본에서 잘못된 EXPECTED_STATE(잘못된 완료 제안)는 두 실행 모두 0건이다. 정성 표본 onion_pan_1(과조리 의심 라벨)은 재평가에서 EXPECTED_STATE로 나왔다. 사용자 확인 없이는 완료되지 않지만 과조리 감지 한계로 기록한다. POSSIBLE_OVERCOOKING은 정량 실사진이 없어 Mock 테스트로만 검증했다. 결과를 본 뒤 규칙을 더 조정하지 않았다. 표본이 작아 일반화 정확도로 쓰지 않는다.

브라우저 검증(Streamlit :8531, F1/F5 물 끓이기 단계): 체크 지점 없는 준비 단계는 버튼 없이 안내만 표시, Mock not_yet → 60초 연장 제안 → 연장 확인(task_revision +1, 계획 불변), 같은 사진 재요청은 Agent·Provider 재호출 없이 재사용, 오래된 결과 적용은 STALE_CHECK_RESULT(상태 불변), 실제 Gemini 1회(4.4초) EXPECTED_STATE → 직접 확인 후 단계 완료·세션 finished, Mock blur → RETAKE_REQUIRED와 재촬영 안내.

## TASK 5 (v1.7): 독립 평가셋 개선 전·후

동결된 계획에 따라 관찰 프롬프트만 보강했다(김·기포와 품질 문제 구분, 갈변과 국소 탄 흔적 구분·애매하면 uncertain, 항목별 근거·내부 안전 확정 금지). Python 판단 규칙·최소 시간·호출 예산은 그대로다. heldout-v1 정량 15장: 판단 14/15→13/15, 품질 14/15→14/15, 재촬영 이유 6/8→6/8, 잘못된 완료 0→0, 과조리 놓침 0→0. 정상 김·기포 재촬영(정성 4장) 2/4→0/4. 하락 1건은 변형 occluded-2가 RETAKE 대신 UNCERTAIN(사용자 확인)으로 바뀐 것이며 개선을 유지했다. Gemini 39회. 팀 실제 조리 사진은 미검증. 상세: [통합 보고](agent-integration-report.md) §2.
