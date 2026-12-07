# 참고 영상 Backend 공유 요약

TASK 4b 구현 계약: [reference-video-contract](../contracts/reference-video-contract.md). 전달 메시지는 전체 TASK 종료 후 통합 작성한다. 이 문서는 운영 연동 완료를 뜻하지 않는다.

- 검색: YouTube API 키, 요청별 search1/details1, 공개/임베드/지역/길이/메뉴 필터, TTL 검색 캐시. 결과 역할 REFERENCE_VIDEO.
- 분석: 실제 Gemini fileData 미디어, REFERENCE_VIDEO_MODEL 명시, 기존 GEMINI_API_KEY. DB recipe_id/version/실제 단계 ID를 전달하고 수치·시각·매핑을 재검증한다. 후보/복구 통합 Gemini 최대2회. 실패 예외의 api_counts도 영수증으로 보존해야 한다.
- 운영 Celery: 기존 Job에 영상 전용 kind/상태/선택 토큰을 연결하고 Planning Job과 독립 실행한다. 동일 recipe/version/fingerprint/model/prompt/schema의 작업은 원자적 중복 방지가 필요하다. 늦은 결과는 현재 recipe/version/선택 토큰과 비교한 뒤 적용한다.
- 운영 캐시: Redis 또는 기존 저장 구조 adapter, 키/TTL/metadata는 계약 참조. 로컬 .local/video_cache는 EC2로 전달되지 않는다. 배포 후 서버 환경에서 사전 분석하거나 검증된 import 절차가 필요하다.
- Cooking: 캐시만 조회하고 영상 미확보/지연/실패로 시작을 막지 않는다. 원본 task_source_refs로 DB 단계에 연결하되 인분/가전/조리법이 바뀌었으면 전체 영상 링크를 제공한다. 타임라인/안전 최소시간/가전 설정은 변경하지 않는다.
- 공유 URL: 미디어 메뉴 식별 → 기존 DB 검색 후보 → 사용자 DB 레시피 승인 → Planning. 영상 원본을 조리법으로 쓰는 TASK 6은 미구현이다.

4b는 PR #63 / 2fe12579f6bc8982ea4b8a537c6831c12a9fd754로 병합됐으며 main CI47724833944/ecr-push 성공을 확인했다. 공유 요약은 병합 이후 backend/.local/handoff-status.md에도 기록했다. 실제 팀원 발송은 하지 않았다.

4c 개발 Adapter는 별도 thread와 fragment polling으로 동작한다. 운영 Celery/잠금/캐시 adapter는 Backend 연결이 필요하다. warm CLI는 로컬 캐시만 예열한다. 운영 서버 자체의 사전 분석 또는 검증된 import 작업을 별도 준비해야 한다. Cooking은 결과를 읽기만 하며 인분/가전/원문 일치 미확인은 전체 영상으로 제한한다.

실제 영상 분석에서 스키마 복잡도 거절, 시간 표기 혼동 및 DB와 다른 재료 문제가 확인됐다. 시간 변환과 보수적 매핑으로 제한했고 결과는 초기 기능 검증이다. 실제 READY, 운영 Backend/Celery/Redis, Flutter 및 실물 가전 연동은 아직 검증하지 않았다.

최종 통합 계약(v1.7)은 [agent-backend-handoff](../contracts/agent-backend-handoff.md) §5에 정리했다. Frontend 재생은 Referer를 가진 iframe 또는 공식 SDK를 사용해야 한다(직접 embed 열기는 오류 153).
