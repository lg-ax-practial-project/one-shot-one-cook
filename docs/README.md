# 개발 문서 안내

2026-12-08 **Recognition·Planning 최종 통합 보고서**: [final-performance-report.md](agent/final-performance-report.md) (PR-1~5 결과, 실제 계획 표, API 사용량, Backend·Cooking 인수인계).

2026-12-08 최종 개선 PR1: [Planning 원본 자동 생성·실제 카레 계획 표](agent/final-performance-pr1-report.md), [Cooking 전달 초안과 협의 사항](contracts/generated-planning-cooking-draft.md), [사람 평가 빈 양식](agent/generated-plan-human-evaluation.md). 생성 계획은 정적 검증과 실제 음식 안전·운영 통합 완료를 구별한다.

2026-12-08 최종 개선 PR3: [가전 자동 설정·공식 매뉴얼 근거 안내](agent/final-performance-pr3-report.md), 증거 [final-performance-pr3.json](evidence/planning/final-performance-pr3.json).

2026-12-08 최종 개선 PR4: [다중 메뉴 병렬 조리 계획](agent/final-performance-pr4-report.md), 증거 [final-performance-pr4.json](evidence/planning/final-performance-pr4.json).

2026-12-08 최종 개선 PR5: [YouTube 참고 영상 검색 진단·개선과 재우기 대기 분리](agent/final-performance-pr5-report.md), 증거 [final-performance-pr5-youtube.json](evidence/planning/final-performance-pr5-youtube.json).

2026-12-08 최종 개선 PR2: [외부 레시피 검색·치킨 가라아게 실제 계획·일반화 확인](agent/final-performance-pr2-report.md), [외부 레시피 출처 계약](contracts/external-recipe-source.md)과 [예시 JSON](contracts/external-recipe-source.example.json). 사람 평가표는 카레·가라아게 작업별 양식으로 확장했다.

2026-12-07 추가: [Planning 자동 분석 진단·OFF/ON·개선 옵션](agent/planning-autogen-diagnosis.md)(Planning 소스 수정 없음), [Recognition 정규화·검색·조합 추천 개선과 평가](agent/recognition-search-quality-report.md). 자동 생성 계획의 READY 정책 변경은 사용자 결정 이후 별도 범위다.

메뉴 추천 `CATALOG_UNAVAILABLE` 수정: [실제 원인·DB/사진/브라우저 검증](agent/catalog-unavailable-fix-report.md), [정식 .venv Playground 실행](../backend/playground/README.md). 기존 임시 `PYTHONPATH=.local/planning-deps` 실행 안내는 이 방법으로 대체한다.

**최종 통합(v1.7)**: Backend·Frontend는 [Agent 최종 통합 계약](contracts/agent-backend-handoff.md)부터 읽는다(실제 Backend 코드 대조·충돌·남은 연동 작업). 검증 기록은 [통합 보고](agent/agent-integration-report.md)(PR 상태, Vision 독립 평가 개선 전·후, 영상 브라우저 확인, 시나리오, 회귀), 평가 원본은 [heldout-v1 결과](evidence/cooking_checks/heldout-v1-after.json).

참고 영상 TASK 4a~4c: [검색·실제 미디어·캐시·비동기·재생 계약](contracts/reference-video-contract.md), [실제 API/회귀/브라우저 기록](agent/reference-video-report.md), [Backend 공유 요약](agent/reference-video-backend-handoff.md). Streamlit 개발 Adapter와 운영 Celery/Redis 연결은 구분하며, 로컬 캐시는 EC2로 자동 전달되지 않는다.

READY 검수 자료: [신규 공식 출처 후보와 부족 조건](agent/ready-data-gap.md), [실조리 체크리스트](agent/ready-cooking-checklist.md), [후보별 실제 Planning 판정](evidence/ready/candidate-validation.json). CANDIDATE와 운영 검수 데이터·실제 READY를 구분한다.

Cooking P0 진행 엔진·조리 중 사진 확인(LangGraph, extension 기록 포함): [상태·이벤트·사진 확인 연동 계약](contracts/cooking-session-contract.md), [READY 데이터 부족·테스트 계획](agent/ready-data-gap.md), [개발·검증 기록](agent/cooking-report.md), [실제 Mock 입출력](evidence/cooking/contract-examples.json), [사진 확인 평가 결과](evidence/cooking_checks/reeval-evaluation.json). Agent 변경안과 Backend 확정 상태를 구분한다.

Menu Recognition R1·R2: [개발 보고](agent/menu-recognition-report.md), [사진 분석·메뉴 추천·Planning 연동 계약 및 Backend 요청](contracts/ingredient-recognition-contract.md), [공개 이미지 실측](evidence/recognition/public-image-evaluation.json), [Mock 응답/예외 예시](evidence/recognition/mock-contract-examples.json). 기존 MenuResult와 별도 계약이며 운영 AGENT_MODULE은 전환하지 않았다. 실제 사진과 expected.json은 Git에 넣지 않는다.

기준 main 6ad8321(Planning 1~3차), 2026-12-05. 현재 구현 판단은 소스와 JSON Schema를 우선한다. 운영 상세 연동·실조리 READY는 미완료다.

| 문서/자료 | 용도 | 작성·관리 |
| --- | --- | --- |
| [agent/planning-report.md](agent/planning-report.md) | 1~3차 구현·테스트·실측·실행·운영 제한 통합 | 안지성(Agent) |
| [agent/implementation-status.md](agent/implementation-status.md) | 실제 진입점·Graph·기존 설계와 차이·Cooking 선행 과제 | 안지성, Backend 협의 |
| [agent/planning-db-analysis.md](agent/planning-db-analysis.md) | 2026-12-04 읽기 전용 DB 구조·누락·벡터 실측(현재 재측정 아님) | 안지성, DB 담당 협의 |
| [contracts/planning-backend-integration.md](contracts/planning-backend-integration.md) | 김민님 연동 구현용 최종 명세, 확정 구현/요청 구분 | 안지성(Agent), 김민(Backend) 협의 |
| [contracts/planning-input.schema.json](contracts/planning-input.schema.json) | 실제 PlanningRequest 전체 입력 타입 | Agent 구현 기준 |
| [contracts/planning-contract.schema.json](contracts/planning-contract.schema.json) | planning-3.0 상세 출력 타입 | Agent 구현 기준, Backend 합의 필요 |
| [contracts/backend-integration-suggestions.md](contracts/backend-integration-suggestions.md) | Backend 소유 기존 연결 규약의 수정 제안 문장 | 안지성 제안, 김민 반영 판단 |
| [evidence/planning/phase2-db-validation.json](evidence/planning/phase2-db-validation.json) | 실제 76개 가전 정규화 원본 증거 | Agent 검증 기록, 내용 불변 |
| [evidence/planning/phase3-api-validation.json](evidence/planning/phase3-api-validation.json) | 실제 OpenAI/Tavily 표본·비용·거부·분기 증거 | Agent 검증 기록, 내용 불변 |
| [evidence/planning/examples/](evidence/planning/examples/) | 아래 여섯 실제/합성 원본 JSON | Agent 검증 기록, 내용 불변 |
| api/.gitkeep | 기존 API 문서 디렉터리 보존 | API 계약은 Backend 담당과 협의 |

예시: [01 합성 계산](evidence/planning/examples/01-synthetic-normal.json), [02 실제 DB LLM](evidence/planning/examples/02-real-db-llm.json), [03 실제 공식 근거](evidence/planning/examples/03-real-official-retrieval.json), [04 합성 설정 후보](evidence/planning/examples/04-synthetic-setting-candidate.json), [05 실제 LIMITED](evidence/planning/examples/05-real-limited.json), [06 합성 BLOCKED](evidence/planning/examples/06-synthetic-blocked.json). 03은 단독 근거 결과이며 상세 계약 envelope 예시가 아니다.

읽기 순서: Backend 담당자는 최종 연동 명세 → 스키마 → 예시 → 수정 제안, Agent/Cooking 담당자는 통합 보고 → 구현 상태 → DB 분석 → 실측 JSON 순서로 읽는다.

## 이전 자료와 정리 범위

요청된 D5-AGENT-DESIGN.md/D5-IMPL-DETAIL-v1.3.md 원본은 레포·상위 Docs에서 찾지 못해 포함하지 않았다. 과거 검토본을 원본으로 대체하지 않았다. 미추적 D5-AGENT-DESIGN-REVIEW.md/BACKEND-ANALYSIS.md는 원문 그대로 `backend/.local/docs-archive/`에 보관하며 PR에 넣지 않는다. docs/specs의 노션 내보내기 자료도 이번 커밋 대상이 아니다.

통합 전 세 보고서와 계약 제안은 [정리 전 Git 원본](https://github.com/lg-ax-practial-project/one-shot-one-cook/tree/6ad83218caf3ebf3de4227ad5cff309d7b26f6da/docs)에 남아 있다. DB 분석 미추적 원본은 같은 로컬 archive의 planning-db-analysis.original.md에 보존했다. 문서 이동을 참조하는 코드/테스트/CI 경로는 없었으며 docs/api/.gitkeep는 유지한다. 링크 검사는 레포 내부 상대 경로 대상으로 수행하며 외부 URL의 영구 유효성을 보장하지 않는다.
'n<!-- merge queue test A -->

<!-- code owner test A -->
