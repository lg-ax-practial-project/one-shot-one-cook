# Agent 최종 잔여 결함 수정 보고서

기준 main `e1991f6` (#301). 작업 기간 중 main 변경·열린 PR 없음(작업 시작과 PR 생성 직전 두 번 확인). 이번 작업으로 새 Agent 기능 개발은 끝낸다. Streamlit·Backend·Flutter·EC2에서는 검증하지 않았으므로 아래 결과는 **Agent 단위 결과**이며 서비스 완료가 아니다.

## 1. PR

| PR | 브랜치 | 내용 |
|---|---|---|
| #302 | claude/final-step-image-match | 단계 그림 카탈로그 검수·매칭 재작성, 그림 7장 사전 생성 |
| #303 | claude/final-hygiene-time | 반복 위생 안내 제거, AI 추정 시간 사용자 노출 제거 |
| #304 | claude/final-cooking-timers | 서버 기준 전체 경과 시간, Task별 타이머 상태 |
| #305 | claude/final-reference-video | 레시피 기반 참고 영상 자동 선정 |

4개 브랜치를 main 위에 합친 통합 회귀: `pytest agent/tests tests` **2026 passed, 17 skipped, 3 xfailed, 실패 0**, `ruff --select E9,F63,F7,F82` 통과.

## 2. 원인과 수정 파일

| 결함 | 원인 | 수정 |
|---|---|---|
| 그림 불일치 | 카탈로그 태그가 그림 내용과 달랐고(예: common-slice는 무 반달썰기인데 태그 없음), 매칭이 "같은 범주"면 대체를 허용. 공통 볶기·끓이기·섞기 그림은 재료를 알 수 없는데도 붙음 | `step_images/match.py`, `actions.py`, `content_review.json`(신규), `catalog.json`, `specs.json`, `scripts/generate_step_images.py` |
| 위생 문구 반복 | 손 씻기 Task 병합 후 `HANDWASH_MERGED` 안내와 손질 Task의 "생고기·생선과 닿지 않게"가 매 Task에 붙음 | `planning/autogen.py` |
| AI 예상 시간 노출 | 원문에 시간이 없을 때 LLM 추정치가 `time`/`duration_sec`가 되어 타이머·합계·예상 종료에 쓰임 | `planning/autogen.py`, `planning/parallel.py` |
| 타이머 불안정 | ① 가전 단계는 기기 시작 확인 전까지 시간이 없는데 `elapsed_sec=None` 외 구분 신호 없음 ② AI 추정 시간이 일부 실행에서 타이머가 됨 ③ 응답에 서버 기준 전체 경과가 없어 앱 재진입 시 초기화 | `cooking/engine.py`, `cooking/schemas.py`, `cooking/dialogue.py` |
| 참고 영상 부적합 | 검색어가 "메뉴 + 만드는 법"뿐이고 후보를 조회수로만 정렬, 분석 성공이면 매칭률과 관계없이 채택 | `reference_video/selection.py`(신규), `search.py`·`analysis.py`(선택 인자만) |

## 3. 카탈로그 검수 (31장, AI 육안 검수, 사람 검수 미완)

사람 검수 상태는 모두 `NOT_REVIEWED`다. 검수 기록은 이미지 sha256이 같을 때만 적용된다. 기존 24장 중 재료 무관(neutral)로 쓸 수 있는 그림은 없었다.

| asset | 행동 | 실제로 보이는 재료 | 메뉴 전용 | 이전 태그 |
|---|---|---|---|---|
| common-dice | dice | 감자, 당근 | | 같음 |
| common-julienne | julienne | 당근 | | 같음 |
| common-mince | mince | 마늘, 생강 | | 같음 |
| common-slice | half_moon | 무 | | slice, 재료 없음 → **수정** |
| common-wash | wash | 상추 | | 잎채소 → 상추 |
| common-peel | peel | 감자 | | 같음 |
| common-cut-meat | cut_meat | 닭다리살 | | 같음 |
| common-dice-beef | dice | 쇠고기 | | 같음 |
| common-beat-egg | beat_egg | 달걀 | | 같음 |
| common-mix | mix | 다진 고기(종류 불명)·당근·양파·부추 | | any → 재료 확인 불가 |
| common-marinate | marinate | 붉은 고기(돼지/소 구분 불가) | | meat → 재료 확인 불가 |
| common-coat | coat | 닭고기 | | 재료 없음 → 닭고기 |
| common-stir-fry | stir_fry | 고기(불명)·양파·당근·피망·양배추 | | any → 확인 불가 |
| common-boil | boil | 감자·당근·고기(불명) | | any → 확인 불가 |
| common-pan-fry | pan_fry | 채소 부침개 반죽 | | 확인 불가 |
| common-deep-fry | deep_fry | 닭고기 | | any → 닭고기 |
| common-bake | bake | 모닝빵 반죽 | | 확인 불가 |
| common-knead | knead | 밀가루 | | 재료 없음 → 밀가루 |
| menu-MF-8-v3-s1-stir-fry | stir_fry | 쇠고기·감자·양파·당근·버터 | 카레 | 같음 |
| menu-MF-8-v3-s2-dissolve | dissolve | 카레·물 | 카레 | 같음 |
| menu-MF-8-v3-s3-pour-curry | boil | 쇠고기·감자·당근·양파·완두콩·카레 | 카레 | 같음 |
| menu-MF-8-v3-s5-plate | plate | 밥·카레·쇠고기·감자·당근·완두콩 | 카레 | 같음 |
| menu-…karaage-v2-s2-mix-egg | mix | 닭다리살·달걀 | 가라아게 | 같음 |
| menu-…karaage-v2-s5-plate | plate | 닭고기 | 가라아게 | 같음 |
| **신규** common-dice-potato-onion-carrot | dice | 감자·양파·당근 | | |
| **신규** menu-MF-8-v3-s3-add-peas | boil | 쇠고기·감자·양파·당근·완두콩 | 카레 | |
| **신규** menu-MF-8-v3-s4-reduce | boil | 카레·쇠고기·감자·양파·당근·완두콩 | 카레 | |
| **신규** menu-MF-8-v3-s4-season | season | 카레·우유·쇠고기·감자·양파·당근·완두콩 | 카레 | |
| **신규** menu-…karaage-v2-s1-seasoning | mix | 생강·마늘 | 가라아게 | (1차 생성본은 통마늘·통생강이 보여 재생성) |
| **신규** menu-…karaage-v2-s1-marinate | marinate | 닭다리살 | 가라아게 | |
| **신규** menu-…karaage-v2-s3-mix-flour | mix | 박력분·감자전분 | 가라아게 | |

새 그림: gpt-image 9회(생성 7, 재시도 1, 재생성 1), 자동 검수(gpt-4.1-mini) 9회, 약 336초, 오류 0. 요청 시 실시간 생성 없음.

## 4. 대표 메뉴 Task별 그림 (live 레시피 ID로 바꾼 기록 재생 계획, 2인분)

카레라이스 (MF-8-v3): 그림 대상 9/9 매칭

| Task | 행동 | 대상 재료 | 그림 | 매칭 |
|---|---|---|---|---|
| t1-veg 감자·양파·당근 손질 | dice | 감자·당근·양파 | common-dice-potato-onion-carrot | 재료+행동 |
| t1 쇠고기 손질 | dice | 쇠고기 | common-dice-beef | 재료+행동 |
| t2 쇠고기와 채소 볶기 | stir_fry | 버터·쇠고기 | menu s1-stir-fry | 메뉴 |
| t3 카레 풀기 | dissolve | 카레 | menu s2-dissolve | 메뉴 |
| t4 완두콩 넣고 끓이기 | boil | 완두콩 | menu s3-add-peas | 메뉴 |
| t5 카레 붓고 끓이기 | boil | 카레 | menu s3-pour-curry | 메뉴 |
| t6 국물 졸이기 | boil | - | menu s4-reduce | 메뉴 |
| t7 간 맞추기 | season | 우유·카레 | menu s4-season | 메뉴 |
| t8 밥 위에 카레 얹기 | plate | 밥·카레 | menu s5-plate | 메뉴 |

치킨 가라아게 (maff-chicken-karaage-v2): 10/10 매칭

| Task | 행동 | 대상 재료 | 그림 | 매칭 |
|---|---|---|---|---|
| task-2 양념 준비 | mix | 마늘·생강 | menu s1-seasoning | 메뉴 |
| task-1 닭다리살 손질 | cut_meat | 닭고기 | common-cut-meat | 재료+행동 |
| task-3 버무리기 | marinate | 닭고기 | menu s1-marinate | 메뉴 |
| task-4 재워 두기 | marinate | 닭고기 | menu s1-marinate | 메뉴 |
| task-5 달걀 풀기 | beat_egg | 달걀 | common-beat-egg | 재료+행동 |
| task-7 박력분·감자전분 섞기 | mix | 감자전분·밀가루 | menu s3-mix-flour | 메뉴 |
| task-6 달걀 섞기 | mix | 달걀·닭고기 | menu s2-mix-egg | 메뉴 |
| task-8 가루 옷 입히기 | coat | 닭고기 | common-coat | 재료+행동 |
| task-9 튀기기 | deep_fry | 닭고기 | common-deep-fry | 재료+행동 |
| task-10 담기 | plate | 닭고기 | menu s5-plate | 메뉴 |

수정 전(main 매칭): 두 메뉴 15개 매칭 중 5개 불일치(양파 없는 깍둑 그림, 재료 불명 공통 끓이기 2, 공통 섞기 2), 4개 미매칭. 수정 후 불일치 0. 다른 13개 스냅샷 레시피는 대부분 `NO_MATCHING_ASSET`이 된다(틀린 그림 대신 그림 없음).

## 5. 위생 안내 제거 결과

카레·가라아게·연어오븐구이·도미 샐러드(FS-1042) 계획: 위생 전용 Task 0, 반복 손 씻기·도구 세척 문구 0, `HANDWASH_MERGED` 0. 카레 반복 위생 문구 1→0. 원문 재료 세척 문구 수는 그대로, 위생 순서·`cleaning_required`·`hygiene_violations`는 그대로. 가라아게 담기 단계의 "생고기에 쓴 집게는 세척한 뒤" 예외 안내와 익힘 확인 게이트는 유지. 신규 테스트 14개(수정 전 3 실패 → 14 통과).

## 6. 원문 시간 vs AI 시간

| 메뉴 | 원문 시간 | 수정 전 AI 시간 | 수정 후 |
|---|---|---|---|
| 카레 | 없음 | 기록 재생에서는 0개(전체 기록 515 Task 중 12개만 추정치 보유) | 타이머 0 |
| 가라아게 | 재우기 10분(600초, SOURCE) | 0개 | 600초 SOURCE 유지 |

AI 추정치는 `internal_time_estimate`(`INTERNAL_ORDERING_ONLY`)로만 남아 병렬 순서 계산에 쓰이고, 사용자 출력의 Task 시간·총 예상 시간·예상 종료 시각은 없다(단위 테스트로 확인).

## 7. 타이머 원인과 재현

신규 테스트 8개(가짜 시계 T0=2026-12-18 03:00 UTC)로 재현·고정: 시작 전 `NOT_STARTED`, 시작 후 `RUNNING`, 시간 도달 `ELAPSED`(중복 알림은 기존 `TIMER_ALREADY_NOTIFIED`), 시간 없는 단계 `NO_TIMER`, Mock 가전 단계는 기기 시작 전 `WAITING_APPLIANCE_START` → 시작 확인 후 `RUNNING`(540초), 병렬 2개 독립, 완료·중단 후 경과 고정(40초/25초), 질문은 LLM 0회·상태 불변. 엔진 이벤트 의미는 바꾸지 않았다. 가전 시작 대기가 "멈춘 타이머"로 보이던 것이 주원인이었고, 상태 출력으로 구분했다.

## 8. 참고 영상 선정 전후 (실제 API, gemini-3.5-flash-lite)

before = 기존 경로("메뉴 + 만드는 법" 검색, 조회수 순, 첫 분석 성공 채택). after = `select_reference_video`. 1차 after에서 결함 3개를 찾아 고친 뒤 after만 다시 실행했다(2차).

| | 카레라이스 | 치킨 가라아게 | 외부 웹(간장치킨, ext-7c6df7c85da61b4a) |
|---|---|---|---|
| before 검색어 | 카레라이스 만드는 법 | 치킨 가라아게 만드는 법 | 간장치킨, 양념치킨 레시피 만드는 법 |
| before 후보/선택 | 6개 / AtGAVBl1vrQ(70초, 돼지고기 카레, 조회수 1위) | 7개 / CB65iFGgqhw | 0개(MENU_MISMATCH 11, DURATION 4) |
| before 유효 매칭 | 1/9 (11%), 가열 장면 0/4 → 그래도 채택 | 4/9 (44%) | 영상 없음 |
| after 검색어 | 카레라이스 쇠고기 감자 만드는 법 | 치킨 가라아게 닭다리살 만드는 법 | 간장치킨 닭봉 튀김 만드는 법 |
| after 후보 | 6개, 돼지고기 카레는 -4로 최하위 | 4개 | 0개(MENU_MISMATCH 7, DURATION 6, EXCLUDED 1) |
| after 선택(2차) | -St8k-p6Fh4 (8점, 392초) | CB65iFGgqhw (8점) | 영상 없이 진행 |
| after 유효 매칭(2차) | 3/9 (33%), 가열 2/4 | 5/9 (56%), 가열 1/1 | - |
| 호출(2차) | YT 1+1, Gemini 1 | YT 1+1, Gemini 1 | YT 1+1, Gemini 0 |

1차에서 찾아 고친 결함: ① 카레 깍둑썰기 Task 2개가 볶기 장면(93~144초)에 붙음. 음성 "썰어 넣어 주세요"가 근거였다 → 화면 행동만으로 판단. ② 가라아게 1순위가 수치 근거 검증 실패 후 스키마 복구로 상한 2회를 다 써서 캐시에 있던 적합 후보를 못 봄 → 캐시는 호출 0으로 읽고, 후보가 여럿이면 첫 후보는 1회만. ③ 웹 제목 "간장치킨, 양념치킨 레시피"가 그대로 메뉴명이 됨 → "간장치킨"으로 정규화.

남은 한계(정직하게): 웹 1건은 정규화 후에도 후보 0개다. 메뉴 필터 자체는 "간장치킨" 표기를 정상 인식하므로(오프라인 확인), 검색어의 "닭봉 튀김"이 다른 요리 영상을 끌어온 것으로 보이지만 확정하지 못했다. 같은 영상(-St8k-p6Fh4)도 Gemini 단계 판정이 실행마다 달랐다(1차 step-1 연결·step-3 미연결, 2차 반대). 분석은 7일 캐시되므로 한 세션 안에서는 같은 결과를 쓴다. ②의 수정은 2차 실행에서 검색 결과가 바뀌어 실제로 타지 않았고 오프라인 테스트로만 확인했다. 30% 기준은 카레 33%가 간신히 넘는 수준이라 데이터가 더 쌓이면 다시 판단해야 한다.

유료 호출 합계(영상): YouTube search 9, videos 9, Gemini 6(재시도 실행 0). Tavily·OpenAI 0(웹 레시피는 PC에 저장된 기존 결과 재사용).

## 9. 영상별 유효 매칭·장면 검토 (2차)

카레 -St8k-p6Fh4: t4·t5 끓이기 168~213초(물·카레 넣고 끓임, 원문 단계 3 공유), t8 담기 227~243초. 미연결: t1-veg·t1 깍둑썰기·t2 볶기(모델이 "도톰한 깍둑썰기 대신 불고기용 소고기"로 단계 전체 불일치 판정), t3 카레 풀기(가루 직접 투입), t6·t7(우유 대신 버터).

가라아게 CB65iFGgqhw: task-2 양념·task-1 손질·task-3 버무리기 30~124초(원문 단계 1 공유, 화면에 손질·양념·주무르기 모두 보임), task-9 튀기기 156~221초, task-10 담기 222~236초. 미연결: 달걀 관련 2개(영상은 달걀 없음), 가루 섞기·입히기(영상은 밀가루와 전분을 따로 씀, 박력분 없음).

화면 장면 텍스트 기준 오매칭 0. **사람이 직접 재생한 검증은 아직 없다.** 확인 링크: 카레 https://www.youtube.com/watch?v=-St8k-p6Fh4&t=168s , &t=227s / 가라아게 https://www.youtube.com/watch?v=CB65iFGgqhw&t=30s , &t=156s , &t=222s

## 10. 인분·가전·병렬 회귀

- 인분 2→4→1→2(카레·가라아게 기록 재생): Task 수, Task별 분량, 의존성, 가열 안내가 main과 완전히 같고 2인분 왕복 결과도 동일. 기록 재생 스냅샷(v1)은 분량을 "원문 분량, 인분 환산 안 함"으로 표시하므로 실제 환산은 기존 인분 테스트(test_planning_servings 등, 통과)로만 확인했다.
- 가전: 카레 볶기 권장 시작 6단(공식 6~8), 카레 졸이기 승인 유사 규칙 induction-thick-simmer 시작 4단(4~7, 김민 승인), 물 붓고 끓이기는 대응 없음 → 수동 안내, 가라아게 튀기기 8단(8~9). 미승인 규칙 induction-soup-stew-boil·induction-braise-reduce는 PENDING이라 적용 안 됨. 승인·거절·Mock 전송 테스트 통과, `device_contacted=False`, `heating_started=False`. LLM이 만든 값 없음.
- 질문: 고정 의도·안전 질문은 LLM 0회, 자유 질문 1회, 상태 불변(test_cooking_dialogue 통과).
- 안전: 두 메뉴 모두 속 익힘 확인 Task 유지.

## 11. 인계 계약 (모두 선택 필드, 기존 필드 의미 불변)

- 단계 그림 picture: `match`(menu|source|ingredient|neutral), `depicted_ingredients`, `task_targets`, `human_review`. 그림이 없으면 `None`, 사유 `NO_MATCHING_ASSET`/`ASSET_FILE_MISSING`.
- 계획 details: `internal_time_estimate{min_sec,max_sec,origin:AI_ESTIMATED,use:INTERNAL_ORDERING_ONLY}` — 화면에 쓰지 말 것.
- Cooking 응답: `session_started_at`, `session_ended_at`, `session_elapsed_sec`, `task_timers[]`(`docs/contracts/cooking-session-contract.md` §5.1).
- 참고 영상 선정 결과: `docs/contracts/reference-video-contract.md` "최종 잔여 개선 TASK 5". Backend가 Worker에서 `select_reference_video`를 호출하고 `analysis`를 기존 `link_result`에 넘기면 된다. 앱 UI 변경은 인계 사항이다.

## 12. 전체 회귀·CI

통합 브랜치 2026 passed / 17 skipped / 3 xfailed / 실패 0. ruff 통과. PR별 CI 결과는 각 PR에서 확인.

## 13. 남은 제약·미검증

- 그림 31장 사람 검수 미완(`NOT_REVIEWED`). 다른 메뉴는 그림이 적게 붙는다.
- 영상 구간 사람 재생 검증 미완. Gemini 판정이 실행마다 흔들림. 웹 레시피 1건은 영상 후보 0개.
- 영상 자동 선정은 Agent 함수까지만. Backend·Flutter 연동, Streamlit 화면, EC2 배포는 하지 않았고 검증하지 않았다.
- 타이머·경과 필드는 Backend `_view`와 앱에서 아직 읽지 않는다.
- 인분 환산은 기록 재생 스냅샷에서 실제 환산값으로 확인하지 못했다(단위 테스트로만 확인).
