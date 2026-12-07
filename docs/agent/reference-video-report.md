# 참고 영상 개발·검증 보고

## TASK 4a (2026-12-07 KST)

기존 Recognition/Planning/Cooking을 변경하지 않고 검색 모듈을 추가했다. 신규 단위 테스트 20개 통과. 실제 YouTube API는 김치볶음밥 검색 1회 + videos.list 일괄 1회, 0.797초, 후보 5개였다. 키는 출력·수정하지 않았다. 원본 응답은 로컬 backend/.local/video-search-probe.json에만 저장했다.

인기도 기준 상위 후보는 eIo2BaE6LxI(745초)이다. 이 결과는 메타데이터 검증이며 실제 영상 분석·DB 단계 매핑·Cooking 재생·비동기 UI 검증은 TASK 4b/4c의 별도 항목이다. 운영 Backend/Celery/Redis에는 연결하지 않았다. 실제 READY와 Flutter·실물 가전은 미검증이다.

전체 회귀: Agent + Backend 계약 568 passed, 1 skipped (27.96초). 처음 sandbox 실행은 Streamlit 구간에서 정체되어 종료했고, 같은 Mock 테스트를 호스트에서 완료했다. 테스트 전용 APP_ENV/test 토큰은 프로세스 환경에만 지정했다. .env 변경 없음. PR·병합 후 CI/ECR은 해당 수행 결과로 추가 기록한다.

PR #61은 dc72acaf000a6eca61402f39c11fd3aaa970f5b0로 squash 병합. PR/merge-group CI 성공. main CI [47723142234](https://github.com/lg-ax-practial-project/one-shot-one-cook/actions/runs/47723142234)와 ecr-push 성공. Agent 테스트는 로컬 별도 수행이며 GitHub 기본 CI가 Agent 전체 테스트를 수행한다고 해석하면 안 된다.

## TASK 4b 실제 API 검증 (2026-12-07 KST)

models.list 1회에서 계정의 gemini-3.5-flash-lite/generateContent를 확인했다. google-genai 미설치, 기존 HTTPX 구조화 응답 경로를 재사용했다. 실제 요청 parts에 fileData.fileUri를 사용했으며 영상에서 보이는 재료/동작과 들리는 발화를 함께 받았다. 단순 URL 텍스트 분석이 아니다. 음성 발화의 독립 전사 정확도는 평가하지 않았다.

자동 검색은 김치볶음밥(후보5, 0.797초), 카레라이스(후보0, 0.734초), 계란말이(후보4, 0.782초)의 3건이다. 검색3/details3. 카레라이스는 엄격한 제목 메뉴 필터의 누락 가능성이 있어 별칭 확장 대상이다. '3건 모두 영상 확보'로 보고하지 않는다.

공유 URL 2건은 _S4ZbJmfiSw(김치볶음밥), sXLkKIXE05Q(계란말이). 각각 details1 + 실제 Gemini 미디어 식별1, 6.921초/6.953초. DB 후보 선택 및 사용자 승인 전 Planning을 실행하지 않는 응답 계약이다. 해당 영상의 독립 구간 정답을 확보하지 못했으므로 기능 확인용이다.

DB 매핑 대상: MF-320-v1 김치볶음밥(실제 step-1~4)과 MF-377-v1 장어계란말이. 후자는 일반 계란말이 영상에 장어 단계가 없어 일치하지 않는다. 실제 DB에서 메뉴가 비슷하다는 이유로 그대로 대체할 수 없음을 확인했다. 장어 후보의 수치 '5개'와 원문 '다섯 개'도 직접 인용 불일치로 거절됐다.

진단을 포함한 **이번 Gemini 영상 총12회** = DB 매핑/진단10 + 공유 메뉴 식별2. YouTube 누계 search3/details5, 모델 목록 조회1. HTTP/SDK 무한 재시도 없음, 개별 요청 상한2 유지. 최초2회는 HTTP400 INVALID_ARGUMENT(중첩 배열/길이 제약이 많은 JSON Schema가 serving state 한도 초과). 전송 스키마를 단순화하고 로컬 Pydantic 제한은 유지했다. 이후 잘못된 시간 범위는 거절했고, MM:SS 원문을 Python에서 초로 바꾸도록 수정했다.

김치 영상 eIo2BaE6LxI는 Gemini 실행 전 공식 플레이어에서 3:43(재료 썰기 설명), 6:12(팬 조리/설탕 설명), 8:41(밥 혼합 설명)을 직접 확인했다. 구간 경계 정답은 아니므로 정량 타임스탬프 오차를 계산하지 않는다. 초 숫자 출력은 범위 밖 및 시간순서 문제가 있었고, 단순 상한 제약만으로 나온 출력도 잘못된 매핑이 있어 초기 실험 결과로만 보존했다. MM:SS 응답은 13.594초/2회(복구 포함)였으며, 최종 재료 누락·대체 검사로 재검증한 결과 **DB 전체 단계 확실한 연결0/4 → 전체 영상 참고만**이다. 모델이 낸 원래 3/4 후보를 정확도로 보고하지 않는다.

로컬 원본/진단은 backend/.local/video-*.json, shared-video-*.json. 기존 관찰의 오프라인 재검증은 새 추론이 아니며 생성 프롬프트와 재검증 버전을 구분해야 한다. 공개 영상 본문/긴 발화 인용은 Git 문서에 저장하지 않았다. 시연 메뉴 확정 뒤 해당 DB 레시피와 방법이 맞는 영상을 우선 예열·검수해야 한다.

회귀: 4b 핵심10개와 기존20개가 통과했고 전체 Agent+Backend 계약은 578 passed, 1 skipped (27.09초). 이후 MM:SS·재료 누락 회귀1개를 추가했으며 최종 PR 검증 결과는 별도 기록한다. 영상 내용/단계 정확도는 정량 검증 미완료이며 실제 READY/운영 Celery/Redis/Flutter/가전은 미검증이다.

PR #63은 2fe12579f6bc8982ea4b8a537c6831c12a9fd754로 병합됐다. PR/merge-group/main CI 및 ecr-push 성공: [47724833944](https://github.com/lg-ax-practial-project/one-shot-one-cook/actions/runs/47724833944).

## TASK 4c — 비동기·Cooking·예열 (v1.6 재개 포함)

기존 화면에 thread 개발 Adapter와 fragment polling을 연결했다. 메뉴 선택 후 자동 예약, 동일 레시피/버전/모델/요청유형 중복 방지, 선택 토큰·ID/version 재확인, 실패·시간초과 결과의 늦은 적용 거절을 구현했다. Cooking은 결과를 읽기만 한다. 인분·가전·원문 지시 일치 미확인은 전체 영상이며, 명시적 TEST_FIXTURE Mock만 10~20초 UI 시험값을 표시한다.

중단 전 실제 브라우저(:18507): FS-2958-v1 일본식 계란말이 Planning은 LIMITED. 자동 search1/details1/Gemini1을 실행했고 RUNNING/GEMINI_VIDEO_ANALYSIS 4.5초에도 Planning 결과가 보였다. RUNNING10.7초에 목표 인분2→3 변경이 반영됐으며 이후 DONE. 영상 -W9zpIxSi8M, 실제 분석12.828초. 상태 화면 경과가 완료 후에도 증가하는 표시 문제는 종료 시각을 저장하도록 수정했다. **누적 search4/details6/Gemini영상13**, 모델 목록1. 재개 후 실제 영상 추론 추가0.

캐시 warm 재사용은 cache_hit=true, YouTube search/details 및 Gemini 모두0회. 출력의 elapsed_sec12.828은 원래 분석 시간이며, 이번 명령 시간과 혼동하지 않도록 request_elapsed_sec를 추가했다. 캐시 폴더는 로컬이며 운영 EC2에 전달하지 않았다.

재개 후 기존 브라우저에서 실제 LIMITED 시작 disabled를 확인하고 TEST_FIXTURE F1 READY를 별도로 생성했다. Mock 영상 옵션 → Cooking 시작 → 준비 단계 시작 → 공식 embed URL `?start=10&end=20` 확인 → 준비 완료 → 물 끓이기 단계 시작. 사진 샘플 boil_0.jpg/Mock expected → PENDING_CONFIRMATION/EXPECTED_STATE → 직접 확인했어요 → finished까지 진행했다. 사진 확인과 영상 UI 공존, 임의 자동 완료 없음. 이 경로의 외부 Provider 호출은0이며 실제 단계 매핑 정확도나 실조리 검증이 아니다.

메뉴 변경 중 늦은 결과 차단, 실행 중 Cooking 조작, 실패/지연/캐시 없음의 비차단, ID/version 및 인분/가전 불확실 시 전체 영상, Cooking 재제출 금지는 Mock 단위/AppTest로 검증한다. 실제 브라우저에서 이미 진행 중인 요청의 메뉴 변경 경쟁은 별도 재현하지 않았으며, 위 실제 요청 중 인분 조작과 자동 완료 확인을 구분한다. 실제 READY Cooking은 여전히 미확보다.

v1.6 재개 전체 회귀584 passed, 1 skipped(30.91초). 이후 Mock 재생/재호출 금지1개 추가, 영상 Adapter/AppTest5개 통과(4.74초). 최종 전체 회귀·PR/병합 CI는 수행 결과로 추가 기록한다. 테스트는 외부 API를 호출하지 않는다.

4c 최종 전체 회귀: **585 passed, 1 skipped, 30.58초**. Agent+Backend 계약 및 Streamlit AppTest 포함, 외부 API0. 남은 skip은 기존 Windows symlink 권한 시험이다.

PR #64 / c079b903a811b5ce14dd5097192488bd87c2e496 squash 병합. PR/merge-group/main CI 및 ecr-push 성공: [47727983772](https://github.com/lg-ax-practial-project/one-shot-one-cook/actions/runs/47727983772). 최신 main 동기화 후 TASK 2 브랜치에서 이어갔다.

## TASK 5 (v1.7): 최종 브라우저 확인

Streamlit :8540에서 FS-2958-v1 live Planning LIMITED, 영상 자동 작업 DONE 0.2초(캐시 적중, search/details/Gemini 0). 실제 LIMITED Cooking 시작 비활성. TEST_FIXTURE F1 Cooking에서 Mock 매핑 iframe(start=10&end=20) 공식 플레이어 실제 재생·종료 확인(UI 시험값). 실제 매핑 step-5 HIGH 0:12~0:14를 진단용 iframe으로 재생해 계란 말기 장면을 육안 확인했으나 1구간 표본이며 예고 장면일 수 있다. 사람 검수 영상 정답이 없어 매핑 정확도는 정량 미검증이다. Referer 없는 embed 직접 열기는 YouTube 오류 153. 누적 호출 변동 없음(search4/details6/Gemini 영상13). 상세: [통합 보고](agent-integration-report.md) §3.
