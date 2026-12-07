# Agent 최종 통합·Vision 독립 평가 보고 (TASK 5, v1.7)

2026-12-07, 기준 main dc4993e → feat/agent-final-integration. Codex가 사용량 한도로 중단한 TASK 5를 이어서 마무리했다. 이미 완료된 TASK 4a·4b·4c(PR #61·#63·#64), TASK 2(PR #66)는 다시 개발하지 않았다. Backend 연동 계약은 [agent-backend-handoff](../contracts/agent-backend-handoff.md).

## 1. 직전 PR 상태

| PR | 병합 SHA | merge-group CI | main CI | ECR |
| --- | --- | --- | --- | --- |
| #64 참고 영상 Cooking 연동 | c079b90 | 47727809906 success | 47727983772 success | ecr-push success |
| #66 READY 검수 후보 | dc4993e | 47729344491 success | 47729550760 success | ecr-push success |

다른 팀원 PR #65(1a9dd77, 체험 토큰 발급 종료)도 main에 있으며 수정하지 않았다.

## 2. Vision 독립 평가 (heldout-v1)

### 평가셋과 절차

- 19장: 공개 원본 13장(Wikimedia Commons, 이미지별 출처·라이선스·작성자 기록) + 변형 6장(blur/glare/occluded 각 2, 원본 파일 명시). 기존 개발 표본과 해시 중복 0.
- 정답은 모델 평가 전 고정: `lock.json` labels_sha256 6cc51dd4…, 2026-12-07 10:28 KST. 정량 15장, 정성 4장(정상 김·기포 사진, 기대 UNCERTAIN은 "재촬영을 요구하지 않음"을 보는 용도).
- 개선 계획은 개선 전 평가보다 먼저 동결했다(`heldout-v1-protocol.json`, 10:29 KST): 기존 개발 실패만 근거로 프롬프트 3개 변경, Python 판단 규칙·최소 시간·호출 예산 불변, 독립셋 결과를 보고 다시 조정하지 않음.
- 체크 지점은 TEST_FIXTURE 3종(끓는 물, 양파 볶기)과 독립 시험용 토스트 1종. 실제 레시피의 안전 근거가 아니다.
- 조건: gemini-3.5-flash-lite, 동일 이미지 전처리(Recognition preprocess), 타임아웃 30초, 일시 오류 1회 재시도, 요청 간 4초, elapsed 600초/최소 0초. 전후 동일.
- 매 실제 요청은 `.local/vision-heldout-{baseline,after}.jsonl`에 즉시 기록해 중단 시 재호출하지 않도록 했다(`check_cli --resume`).

### 결과 (정량 15장 기준, 분모 명시)

| 지표 | 개선 전 | 개선 후 |
| --- | ---: | ---: |
| 판단 일치 | 14/15 | 13/15 |
| 　공개 원본 | 8/9 | 8/9 |
| 　변형 | 6/6 | 5/6 |
| 품질 판정 일치 | 14/15 | 14/15 |
| 　공개 원본 | 8/9 | 9/9 |
| 　변형 | 6/6 | 5/6 |
| 재촬영 이유 일치 | 6/8 | 6/8 |
| 잘못된 완료 제안(정량) | 0 | 0 |
| 과조리 놓침 | 0/1 | 0/1 |
| 정상 김·기포 사진의 불필요한 재촬영(정성) | 2/4 | **0/4** |
| 정상 품질 사진을 POOR로 판정(전체 19장) | 3 | **0** |
| API 오류 | 0 | 0 |
| Provider 호출 | 19 | 20(일시 오류 재시도 1) |
| 응답 시간 평균/중앙/최대(초) | 1.965/1.889/2.597 | 1.641/1.547/2.599 |

| 파일 | 유형 | 출처 | 구분 | 정답 | 개선 전 | 개선 후 |
| --- | --- | --- | --- | --- | --- | --- |
| public-04 | NORMAL | 공개 | 정량 | GOOD/EXPECTED_STATE | 일치 | 일치 |
| public-07 | NORMAL | 공개 | 정량 | GOOD/EXPECTED_STATE | 일치 | 일치 |
| public-44 | NORMAL | 공개 | 정량 | GOOD/EXPECTED_STATE | 일치 | 일치 |
| public-03 | NEEDS_MORE | 공개 | 정량 | GOOD/NOT_YET | 일치 | 일치 |
| public-12 | NEEDS_MORE | 공개 | 정량 | GOOD/NOT_YET | POOR/RETAKE(STEAM) | GOOD/UNCERTAIN |
| public-15 | NEEDS_MORE | 공개 | 정량 | GOOD/NOT_YET | 일치 | 일치 |
| public-36 | OVERCOOK | 공개 | 정량 | GOOD/POSSIBLE_OVERCOOKING | 일치 | 일치 |
| public-05 | 김·기포 | 공개 | 정성 | 재촬영 아님 | GOOD/EXPECTED_STATE | GOOD/EXPECTED_STATE |
| public-06 | 김·기포 | 공개 | 정성 | 재촬영 아님 | POOR/RETAKE(STEAM) | GOOD/EXPECTED_STATE |
| public-13 | 김·기포 | 공개 | 정성 | 재촬영 아님 | POOR/RETAKE(STEAM) | GOOD/UNCERTAIN |
| public-41 | 김·기포 | 공개 | 정성 | 재촬영 아님 | GOOD/NOT_YET | GOOD/NOT_YET |
| blur-1 | 변형 | public-07 | 정량 | POOR/RETAKE(BLUR) | 일치 | 일치 |
| blur-2 | 변형 | public-04 | 정량 | POOR/RETAKE(BLUR) | RETAKE(STEAM) | RETAKE(STEAM) |
| glare-1 | 변형 | public-07 | 정량 | POOR/RETAKE(GLARE) | 일치 | 일치 |
| glare-2 | 변형 | public-12 | 정량 | POOR/RETAKE(GLARE) | 일치 | 일치 |
| occluded-1 | 변형 | public-04 | 정량 | POOR/RETAKE(OCCLUDED) | 일치 | 일치 |
| occluded-2 | 변형 | public-12 | 정량 | POOR/RETAKE(OCCLUDED) | RETAKE(OUT_OF_FRAME) | GOOD/UNCERTAIN |
| public-25 | 다른 대상 | 공개 | 정량 | RETAKE(TARGET_NOT_VISIBLE) | 일치 | 일치 |
| public-30 | 다른 대상 | 공개 | 정량 | RETAKE(TARGET_NOT_VISIBLE) | 일치 | 일치 |

### 해석과 적용 결정

- 목표였던 "정상 김·기포를 재촬영 사유로 보는 오판"은 2/4→0/4, 정상 사진 POOR 판정은 3→0으로 줄었다.
- 정량 판단 일치는 14/15→13/15로 1건 낮아졌다. 원인: 변형 occluded-2(양파를 크게 가린 사진)를 개선 후 품질 GOOD으로 보고 항목을 uncertain 처리해 UNCERTAIN(사용자 확인 질문)이 됐다. public-12는 RETAKE→UNCERTAIN으로 바뀌었지만 정답 NOT_YET과는 여전히 다르다.
- 두 변화 모두 완료 제안이 아니라 사용자 확인으로 가는 보수적 방향이며, 잘못된 완료 제안·과조리 놓침은 전후 모두 0이다. 따라서 **개선을 유지**한다. 가림을 품질 문제로 덜 잡는 경향은 남은 한계로 기록하며, 독립셋을 보고 프롬프트를 다시 조정하지 않았다.
- 정성 public-05·06은 실제로 팔팔 끓는 물이라 EXPECTED_STATE가 관찰과 맞지만, 정답이 "재촬영 아님"만 고정했으므로 정량에 넣지 않는다.
- 변형 6장은 원본 3장에서 만든 것이라 독립 원본과 같은 무게로 해석하지 않는다. 표본이 15장이라 1장 차이가 6.7%p다. 통계적 우열을 주장하지 않는다.
- 남은 실패: 인위적 흐림을 김(STEAM)으로 부르는 경향(blur-2), 큰 가림을 품질 문제로 보지 않는 경향(occluded-2), 볶는 중간 상태를 판단 불가로 두는 경향(public-12).
- **팀 실제 조리 사진 평가는 미실행**이다. 실제 주방 조명·각도·김에서의 성능은 미검증이다.

개발용 16장 기존 결과(PR #57, 판단 12/16·품질 12/16·재촬영 이유 5/9·잘못된 완료 0)는 개선 근거로만 썼고 이번에 다시 호출하지 않았다.

증거: [개선 전](../evidence/cooking_checks/heldout-v1-baseline.json), [개선 후](../evidence/cooking_checks/heldout-v1-after.json), [정답](../evidence/cooking_checks/heldout-v1-labels.json), [잠금](../evidence/cooking_checks/heldout-v1-lock.json), [체크 지점](../evidence/cooking_checks/heldout-v1-checkpoints.json), [동결 계획](../evidence/cooking_checks/heldout-v1-protocol.json). 이미지는 Git에 넣지 않는다(`backend/playground/samples/cooking_checks/heldout-v1/`, 로컬 전용).

## 3. 영상 기능 최종 확인

- 누적 실제 호출(변동 없음): YouTube search 4 / details 6, Gemini 영상 13(진단·실패 포함), models.list 1. 이번 작업의 영상 관련 외부 호출 0.
- 실제 브라우저(Streamlit :8540): FS-2958-v1 live Planning LIMITED. 메뉴 확정 후 영상 작업이 자동 시작돼 DONE 0.2초, 캐시 적중으로 search/details/Gemini 0회. Planning 결과 표시를 막지 않았다.
- Cooking: 실제 LIMITED 계획은 시작 버튼 비활성(PLAN_NOT_READY). TEST_FIXTURE F1 READY → 조리 시작 → 단계 시작 → Mock 매핑 iframe `youtube.com/embed/eIo2BaE6LxI?start=10&end=20`에서 공식 플레이어 **실제 재생**과 종료 화면 전환을 확인했다. 이 10~20초는 UI 시험값이며 실제 조리 장면 매핑이 아니다.
- 실제 Gemini 매핑(FS-2958-v1, 영상 -W9zpIxSi8M, 955초): 6단계 중 HIGH 1(step-5→0:12~0:14), UNCERTAIN 1(step-4→0:06~0:08), 나머지 4단계 null. 진단용 임시 iframe으로 0:12 구간을 재생해 사각 팬에서 계란을 마는 장면을 육안 확인했다(1구간 표본). 단, 두 구간이 영상 시작 직후의 예고 장면일 가능성이 있고 본편 시연 구간과의 대응은 확인하지 않았다.
- 실제 플레이어 재생은 페이지 내 iframe에서 성공했고, Referer 없이 embed URL을 직접 열면 오류 153이었다.
- **사람이 검수한 영상 정답이 없으므로 단계 매핑 정확도는 정량 주장하지 않는다.** 실제 READY 계획이 없어 실제 매핑 구간이 Cooking 화면에 STEP 모드로 표시되는 경로는 확인하지 못했다(인분·원문 일치 미확인 시 WHOLE_VIDEO로 제한되는 규칙은 단위 테스트로 검증).

## 4. 시나리오 검증

| 시나리오 | 결과 | 근거 |
| --- | --- | --- |
| A 재료 사진 → 인식 → 수정 → 추천 → Planning → 영상 → Cooking | 인식·추천·Planning 연결은 R1·R2 실제 검증(PR #41/#43), 이번 재호출 없음. 실제 READY 없음으로 Cooking 진입은 차단이 정상 | recognition 보고, 본 보고 §3 |
| B 메뉴 선택 → Planning → 자동 영상 → Cooking | 영상 자동 작업·캐시 재사용·Planning 비차단 브라우저 확인. Cooking은 LIMITED라 차단 | §3 |
| C 공유 URL → 메뉴 식별 → DB 레시피 승인 → Planning | 4b 실제 공유 URL 2건 식별 성공 재사용, 이번 재호출 없음 | reference-video-report |
| D 영상 실패 → Planning·Cooking 유지 | Mock 실패·지연·캐시 없음 AppTest 통과 | 회귀 |
| E LIMITED/BLOCKED → 시작 차단 | 브라우저에서 실제 LIMITED 시작 비활성 확인 | §3 |
| F TEST_FIXTURE READY Cooking | 브라우저 단계 시작·Mock 영상 재생 확인, 사진 확인~완료는 4c 브라우저 기록 재사용 | cooking-report, reference-video-report |

실제 레시피 Planning(모두 LIMITED)과 TEST_FIXTURE Cooking은 분리해 보고한다. 운영 데이터 조리 완료는 주장하지 않는다.

## 5. 코드 변경

- `agent/cooking/gemini_vision.py`: 관찰 프롬프트 3개 보강(동결 계획 그대로). 스키마·판단 규칙 불변.
- `agent/cooking/check_cli.py`: `--checkpoints`(평가셋별 체크 지점), `--resume`(요청별 JSONL 기록·재사용), 유형별·안전 지표(잘못된 완료, 과조리 놓침, 김·기포 재촬영, 정상 사진 POOR, 오류 수) 추가.
- 테스트 4개 추가(재개 로그, 안전 지표·체크 지점 경로, 재개 경로 제한, 프롬프트 내용).

## 6. 회귀

`APP_ENV=test DEMO_TOKEN_01=ci-token-01 DEMO_TOKEN_02=ci-token-02 PYTHONPATH=.local/planning-deps python -m pytest -q -p no:cacheprovider agent/tests tests` → **598 passed, 1 skipped, 26.98초**(당시 신규 테스트 4개 포함. TASK 2 보고 시점 593 passed). skip은 기존 Windows symlink 권한 시험. 외부 API 0. 이 명령은 당시 실행 기록이다. **현재는 임시 planning-deps를 사용하지 않는다**. 실제 DB 연결에서 드라이버 shadowing을 재현했으며, 선언된 의존성을 `.venv`에 설치하고 [개발 launcher](../../backend/playground/README.md)를 사용한다. [수정·재검증 보고](catalog-unavailable-fix-report.md).

## 7. 이번 작업 외부 호출

Gemini Cooking Vision 39회(개선 전 19, 개선 후 20). YouTube·Gemini 영상·OpenAI·Tavily 0회. DB는 읽기 전용 조회만.
