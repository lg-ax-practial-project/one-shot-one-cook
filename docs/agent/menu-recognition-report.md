# Menu Recognition R1·R2 개발 기록

## PR 1: 재료 사진 계약과 Mock

기준 main 4481486(PR #35~39 포함). 별도 `agent.entrypoints.run_ingredient_recognition`은 ingredient-recognition/v1 dict를 반환한다. 기존 run_menu_recognition과 운영 Worker는 보존했다. [계약 문서](../contracts/ingredient-recognition-contract.md)에 실제 시그니처, 정상/재촬영/비식재료 JSON, 오류와 Backend·Flutter의 남은 변경을 기록했다.

ImageResolver는 Backend의 DATA_DIR/photos/img_uuid 참조만 허용한다. Mock도 동일 Resolver/전처리를 거치고 테스트 환경을 재검사한다. 실제 형식·크기·픽셀·손상·EXIF 방향·리사이즈/메타데이터 제거를 구현했다. 기본 이미지10MiB/4천만픽셀은 Agent 상한이며 기존 Backend의5MiB/1600만픽셀 업로드 제한은 유지된다.

실제 Gemini Provider·키는 PR 1에서 사용하지 않았다. provider=gemini/미설정은 명시적 오류이며 Mock으로 대체하지 않는다. 5가지 Mock 정상/업무 결과/시스템 오류는 [실제 진입점 실행 예시](../evidence/recognition/mock-contract-examples.json)에 보존했다(합성 이미지; 사진 정확도 아님).

신규 테스트 36 passed/1 skipped(Windows symlink 생성 권한 없음), 기존 Agent·최신 Backend 포함 전체 375 passed/1 skipped/실패0(13.02초). 첫 회귀는 개발 .env의 새 모델 설정이 기존 UI 테스트에 유입되어 1건 실패했으며, 테스트 조건을 바꾸지 않고 dotenv.load_dotenv를 실행 과정에서 격리한 재실행에서 통과했다. 문자열 경로 탈출·절대경로·URL은 실제 테스트했다. 증거는 backend/.local/recognition-pr1-regression.xml이다. 미추적 D5 문서와 기존 Streamlit rename은 PR 1에 포함하지 않았다.

PR 2에서는 실제 Gemini·텍스트/카탈로그·Planning 연결 및 기존 Streamlit/CLI를 구현한다. 실제 Gemini 키/사진 샘플은 시작 시 찾지 못했으며 경로를 요청했다. 키/샘플이 끝까지 없으면 실제 Vision/브라우저 흐름은 미실행으로 보고한다. 검수 레시피·운영 READY를 임의 생성하지 않는다.
