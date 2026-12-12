<!-- claude-projects-attribution: {"github_login":"j-wonee"} -->
_Requested by **주원** · [project thread](https://claude.ai/code/project/chan_01T1Y8RLRSFvsMF4xKW884je?thread=cmsg_01T1Y8RLRSFvsMF4xKW884je1CTjpoRnMqiU57VLUrGvDS)_

## 작업 내용

Planning 1차 스택(#146~#152), Agent 보완(D-001·D-002, G2 카드, G5), Cooking 익힘 확인(#155), Backend 연동(#156), 기준 인분 복구(#153)를 최신 main 위에서 하나로 통합했습니다. 김민 `dev/min-backend-integration`(#156)을 기반으로 main과 #153을 병합하고, 통합 검증에서 찾은 Agent 범위 오류 3건을 고쳤습니다.

## 변경 유형

- [x] 기능 추가
- [x] 버그 수정
- [x] 문서 변경
- [x] 테스트

## 주요 변경 사항

- Planning: 입력 Context·실행 판정·부분 복구·기준 인분·가전 설정안·참고 영상·재생 평가(#146~#152)
- D-001·D-002: 익힘 단계는 측정 대신 사용자 확인(`DONENESS_CONFIRMED`, SAFETY_REQUIRED). Cooking이 수용하고(#155) Backend 세션이 온도 입력 없이 완료(#156). 측정 기반 예전 세션은 계속 측정 요구
- G2 조리 카드 `planning-step-card/v1.1`: `tasks[]`에 `title`·`ingredients`, 예전 세션은 null·[], OpenAPI 갱신
- G5: 외부 레시피 검색은 명시적으로 허용할 때만(Agent·Backend 기본 False)
- #153: 기준 인분 복구 스크립트, 분수 분량, 은퇴 레시피 교체, 카레라이스 중복 정리
- 통합 수정: #153 복구 레시피의 원본 인분 근거 인식, 분할 투입 재료 첫 단계 분량 표시 충돌, DB 후보별 레시피 버전

## 테스트 결과

- Docker `oneshot-test`, 네트워크 차단: `agent/tests tests` 1,073 passed, 0 failed, 1 skipped, 3 xfailed / ruff E9·F63·F7·F82 통과
- #154를 이 브랜치 위에 병합한 검증본: 1,075 passed, 0 failed, 3 skipped, 3 xfailed
- 실제 세션 흐름(TestClient·가짜 LLM): 생성 → 카드 반환 → 시작 → 9단계 → 안전 확인 → 완료 → 저장 → 이력
- 실제 LLM·유료 API·공유 DB 쓰기 0건

## 연관 변경 사항

- [x] API 규약 변경 (세션 `tasks[].title`·`ingredients`, 인식 결과 `decision`·`menu`·`decision_reason`, `MenuPlanRequest.allow_external` 기본 False)
- [ ] DB 스키마 변경

## 체크리스트

- [x] 로컬 테스트를 수행했습니다.
- [x] 필요한 문서 및 테스트를 수정했습니다.
- [x] API Key 및 개인정보가 포함되지 않았습니다.
- [x] 다른 담당자의 작업에 미치는 영향을 확인했습니다.

## 리뷰 요청 사항

- 김민: Backend 변경(#156·#153)이 그대로 들어왔는지, 통합 수정 `575b153`(후보별 버전)과 `jobs.py` 연결
- 한부용: Cooking 변경(#155) 그대로인지. 재료별 참고 기준 검사(해산물 85℃)는 별도 PR로 보강 제안 — 보고서 8절
- 병합 후 #146~#152·#155·#156은 내용이 모두 포함되어 종료 권장(삭제 아님). #153이 먼저 병합되면 이 PR은 그 부분만 줄어듭니다
- 미검증: Flutter 화면(김아현 미구현), dev 서버 흐름, 실제 LLM 제목 품질, 병행 조리 실제 세션

Audit: D-001·D-002·D-007(G2)·G5·G15·D-010(G8, #154 별도)

상세: `docs/planning/agent-integration-final-report.md`

🤖 Generated with [Claude Code](https://claude.com/claude-code)
