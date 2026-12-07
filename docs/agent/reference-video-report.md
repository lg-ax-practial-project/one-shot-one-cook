# 참고 영상 개발·검증 보고

## TASK 4a (2026-12-07 KST)

기존 Recognition/Planning/Cooking을 변경하지 않고 검색 모듈을 추가했다. 신규 단위 테스트 20개 통과. 실제 YouTube API는 김치볶음밥 검색 1회 + videos.list 일괄 1회, 0.797초, 후보 5개였다. 키는 출력·수정하지 않았다. 원본 응답은 로컬 backend/.local/video-search-probe.json에만 저장했다.

인기도 기준 상위 후보는 eIo2BaE6LxI(745초)이다. 이 결과는 메타데이터 검증이며 실제 영상 분석·DB 단계 매핑·Cooking 재생·비동기 UI 검증은 TASK 4b/4c의 별도 항목이다. 운영 Backend/Celery/Redis에는 연결하지 않았다. 실제 READY와 Flutter·실물 가전은 미검증이다.

전체 회귀: Agent + Backend 계약 568 passed, 1 skipped (27.96초). 처음 sandbox 실행은 Streamlit 구간에서 정체되어 종료했고, 같은 Mock 테스트를 호스트에서 완료했다. 테스트 전용 APP_ENV/test 토큰은 프로세스 환경에만 지정했다. .env 변경 없음. PR·병합 후 CI/ECR은 해당 수행 결과로 추가 기록한다.
