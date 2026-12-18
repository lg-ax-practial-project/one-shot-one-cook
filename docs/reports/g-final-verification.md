# G01~G04 잔여 실동작 검증 최종 보고 (2026-12-18)

- 기준: origin/main `d703eac` (#308 G01 · #309 G02 · #310 G03 · #311 G04 모두 2026-12-18 06:47Z 병합, main CI `fix(agent): G03 …` run 성공)
- 작업 브랜치: `claude/g-final-images` (= d703eac + `8f542d6` 확인 Task 그림 명세 + 이번 작업 커밋 2개). 사용자 체크아웃·조리 세션·.env는 건드리지 않았고 별도 worktree에서 실행했습니다.
- 환경: 사용자 PC의 `backend/.env`(값은 출력하지 않음), RDS 터널 `localhost:25432`(읽기 전용 조회만), 모델 `gpt-6.1-terra`(.env 표시명을 ID로 변환), 영상 `gemini-3.5-flash-lite`.
- 이번 작업 커밋: `3c8114e` 행동 분류 결함 수정(코드+테스트), 다음 커밋 = 이미지 20장·명세·내용 검수·카탈로그·이 보고서.
- 실제 가전 제어 없음(Mock만). EC2·Backend·Flutter 변경 없음. PR은 만들지 않았습니다.

## 1. 실제 API 호출 횟수

| 제공자 | 용도 | 호출 수 |
|---|---|---|
| OpenAI LLM | Recognition 의도 판단(바보·사랑·자동차·게임 × 2회 실행) | 8 |
| OpenAI LLM | 의도 판단 강제 실패(잘못된 키, 401 거절) | 1 |
| OpenAI LLM | 실제 Planning(카레·가라아게·재패니즈 치킨 카레 5회 + 가전 등록 상태 재실행 3회) | 8 |
| OpenAI LLM | 그림 자동 검수(gpt-4.1-mini) | 21 |
| **OpenAI LLM 합계** | | **38** |
| OpenAI 이미지 | 단계 그림 생성(20장 + 자동 검수 FAIL 1장 재생성) | **21** |
| Gemini | 영상 분석(카레 1 · 가라아게 2 · 공유 영상 1, 상한 6) | **4** |
| YouTube Data API | search.list 2 · videos.list 3 | **5** |
| 기타 | Tavily 0 · 임베딩 0. 프레임 확인용 영상 내려받기(yt-dlp) 4편은 API가 아닌 공개 재생 경로 | 0 |

TASK 2 첫 실행은 HTTP 계수기가 openai SDK의 `httpx2`를 잡지 못해 Recognition 런타임 계수(4회)로 확인했습니다. 이후 실행은 HTTP 요청 단위로 셌습니다.

## 2. TASK 2 실제 비요리 입력 차단 (실제 DB + 실제 OpenAI)

경로: `run_menu_request` → `recognize_menu`(Recognition Graph). 웹 검색은 허용(`allow_external=True`)으로 두되, 호출되면 기록하는 차단용 stub을 넣었습니다.

| 입력 | route | status | issue 코드 | 후보 수 | 결정 | 웹 검색 | 레시피 생성/Planning 진행 | 의도 LLM |
|---|---|---|---|---|---|---|---|---|
| 카레 | inspect_text → validate_candidates (별칭 카레→카레라이스) | CANDIDATES | - | 3 (카레라이스·카레토마토달걀볶음밥·닭고기카레튀김) | DB_MATCH | 없음 | DB 레시피로 진행 가능 | 0 |
| 감자, 양파 | recommendation_prepare → … → recommendation_finalize | CANDIDATES | - | 3 (감자그라탕·채소수프·감자고추채볶음) | NO_FALLBACK(NOT_A_SPECIFIC_MENU, 재료 추천) | 없음 | 추천 후보 선택 후 진행 | 0 |
| 바보 | inspect_text → finalize | LIMITED | UNRELATED_OR_UNCLEAR_INPUT, UNRELATED_INPUT | 0 | NO_FALLBACK | 없음 | 진행 안 함 | 1 |
| 사랑 | inspect_text → finalize | LIMITED | UNRELATED_OR_UNCLEAR_INPUT, UNRELATED_INPUT | 0 | NO_FALLBACK | 없음 | 진행 안 함 | 1 |
| 자동차 | inspect_text → finalize | LIMITED | UNRELATED_OR_UNCLEAR_INPUT, UNRELATED_INPUT | 0 | NO_FALLBACK | 없음 | 진행 안 함 | 1 |
| 게임 | inspect_text → finalize | LIMITED | UNRELATED_OR_UNCLEAR_INPUT, UNRELATED_INPUT | 0 | NO_FALLBACK | 없음 | 진행 안 함 | 1 |
| 사랑 (의도 판단 강제 실패) | inspect_text → finalize | LIMITED | TEXT_INTENT_UNAVAILABLE, LLM_AUTHENTICATION | 0 | NO_FALLBACK | 없음 | 진행 안 함 | 1 (401) |

- 강제 실패는 이 프로세스 안에서만 `OPENAI_API_KEY`를 잘못된 값으로 바꿨습니다(.env는 바꾸지 않음). 제목 부분 일치 우회 없이 후보 0, 검색 0이었습니다.
- 인계(수정 안 함): Flutter `searchMenu`가 Agent Recognition을 거치지 않고 카탈로그 제목 부분 일치로 검색하는 경로는 그대로입니다. Backend·Flutter 담당 인계 항목입니다.

## 3. TASK 3 영상 타임라인 실제 검증 (gemini-3.5-flash-lite, 스키마 reference-video-map/v1.3)

- 기존 v1.3 캐시는 없었습니다(남아 있던 캐시는 모두 v1.2). 그래서 Gemini를 새로 호출했고, 레시피·요청당 최대 2회를 지켜 총 4회 썼습니다.
- Planning은 실제 모델로 1회씩 실행했습니다(servings 2, 인덕션 BEF3WBQT). 세 계획 모두 READY였습니다.

| 경로 | 선택 영상 | 길이 | Gemini | 결과 |
|---|---|---|---|---|
| (1) 카레라이스 MF-8-v3 자동 선정 | https://www.youtube.com/watch?v=cnuOYJDGceA (뚝딱Tooktak, 검색어 "카레라이스 쇠고기 감자 만드는 법") | 459초 | 1 | SELECTED, 매칭 3/8 = 0.375, 가열 Task 1/4 |
| (2) 치킨 가라아게 v2 자동 선정 | https://www.youtube.com/watch?v=CB65iFGgqhw (일식(食)예보). 1순위 r7-r_LZJDzo는 분석 실패(VIDEO_NUMERIC_EVIDENCE_INVALID)로 2순위 분석 | 315초 | 2 | SELECTED, 5/10 = 0.5, 튀기기 1/1 |
| (3a) 사용자가 실제로 공유한 영상(재패니즈 치킨 카레, RDS 외부 레시피 기록 ext-c83ecdc01d8b575e) | https://www.youtube.com/watch?v=s57Yi10AB08 (공유 영상 레시피 경로, 추출 시 받은 장면 재사용) | 550초 | 0 | SELECTED, 수정 후 11/18 = 0.611 |
| (3b) 사용자 공유 경로에 넣은 한국어 카레 영상(shared_url) | https://www.youtube.com/watch?v=AtGAVBl1vrQ (추추의 한끼식사, 70초) | 70초 | 1 | 사용자 공유 영상이라 유지, 2/8 = 0.25(fit=false) |

### 3.1 연결된 모든 구간의 프레임 확인 (AI 프레임 확인, 사람 검수 아님)

방법: 영상을 내려받아 구간마다 프레임 3장(시작+1초, 중간, 끝-1초)을 뽑고, 제가 직접 열어 확인했습니다. 프레임 파일은 저장소에 넣지 않았습니다.

| 영상 | Task(ID) | 시작~끝(초) | 기대 식재료·행동 | match_basis | 실제 화면(3프레임) | 판정 |
|---|---|---|---|---|---|---|
| cnuOYJDGceA | 카레 풀기 (MF-8-v3:task-3) | 113~143 | 카레가루 · dissolve | SOURCE_STEP_SCENE | 계량컵에 물을 붓고 카레가루를 넣은 뒤 숟가락으로 개는 모습 | 일치 |
| cnuOYJDGceA | 카레 넣고 끓이기 (task-5) | 325~350 | 카레가루 · boil | VIDEO_SCENE | 풀어 둔 카레를 냄비에 붓고("카레가 잘 풀어졌지요?") 나무 주걱으로 저으며 끓임 | 일치 |
| cnuOYJDGceA | 밥에 카레 얹기 (task-7) | 351~367 | 밥·카레 · plate | SOURCE_STEP_SCENE | 국자로 카레를 떠 밥 그릇에 얹음, 마지막은 완성 접시 | 일치 |
| CB65iFGgqhw | 닭다리살 손질 (karaage:t1) | 30~43 | 닭고기 · cut_meat | VIDEO_SCENE | 도마에서 닭다리살을 한입 크기로 자름 | 일치 |
| CB65iFGgqhw | 닭다리살 버무리기 (t3) | 72~118 | 닭고기 · marinate | SOURCE_STEP_SCENE | 유리 볼의 닭고기에 다진 마늘·생강, 청주·간장을 넣고 장갑 낀 손으로 주무름 | 일치 |
| CB65iFGgqhw | 닭에 가루 입히기 (t8) | 126~133 | 닭고기 · coat | VIDEO_SCENE | 재운 닭에 흰 가루를 붓고 손으로 묻힘 | 일치 |
| CB65iFGgqhw | 닭 튀기기 (t9) | 166~221 | 닭고기 · deep_fry | SOURCE_STEP_SCENE | 기름에 닭을 넣고 튀김, 마지막 프레임은 망에 건진 튀김 | 일치 |
| CB65iFGgqhw | 닭고기 담기 (t11) | 222~235 | 닭고기 · plate | SOURCE_STEP_SCENE | 접시에 담긴 가라아게, 단면, 레몬 즙 | 일치 |
| s57Yi10AB08 | 양파 자르기 (ext:t1) | 23~45 | 양파 · peel | SOURCE_STEP_SCENE | 양파 껍질을 벗기고 반으로 잘라 웨지로 썲 | 일치 |
| s57Yi10AB08 | 당근 썰기 (t2) | 46~72 | 당근 · peel | SOURCE_STEP_SCENE | 필러로 당근 껍질을 벗기고 돌려썰기 | 일치 |
| s57Yi10AB08 | 감자 썰기 (t3) | 73~94 | 감자 · peel | SOURCE_STEP_SCENE | 필러로 감자 껍질을 벗기고 썰기 | 일치 |
| s57Yi10AB08 | 생강 갈기 (t4, 수정 후 신규 연결) | 95~113 | 생강 · grate | SOURCE_STEP_SCENE | 생강 껍질을 벗기고 강판에 갈아 계량스푼에 담음 | 일치 |
| s57Yi10AB08 | 마늘 다지기 (t5) | 114~126 | 마늘 · mince | SOURCE_STEP_SCENE | 마늘을 마늘 프레스로 눌러 다짐 | 일치 |
| s57Yi10AB08 | 닭다리살 손질 (t7, 수정 후 신규 연결) | 166~217 | 닭고기 · cut_meat | SOURCE_STEP_SCENE | 닭다리살을 한입 크기로 썰고 끝에 후추를 뿌림 | 일치 |
| s57Yi10AB08 | 소금 후추 뿌리기 (t8, **수정 전** 연결) | 166~217 | (수정 전 cut_meat로 오분류) | SOURCE_STEP_SCENE | 장면 대부분이 닭고기 써는 모습이고, 후추 뿌리기는 끝 1초뿐 | **불일치 → 수정으로 연결 해제** |
| s57Yi10AB08 | 양파 볶기 (t9) | 218~270 | 양파 · stir_fry | SOURCE_STEP_SCENE | 중불 냄비에 양파를 넣고 갈색이 나게 볶음 | 일치 |
| s57Yi10AB08 | 가열 전 손질하기 (src-9-prep, **수정 전** 연결) | 271~291 | (수정 전 stir_fry로 오분류) | SOURCE_STEP_SCENE | 닭고기를 냄비에 넣고 볶는 가열 장면(손질 장면 아님) | **불일치 → 수정으로 연결 해제** |
| s57Yi10AB08 | 닭고기 볶기 (t10) | 271~291 | 닭고기·마늘·생강 · stir_fry | SOURCE_STEP_SCENE | 볶은 양파에 닭고기를 넣고 볶음 | 일치 |
| s57Yi10AB08 | 치킨 스톡 넣고 끓이기 (t11) | 292~325 | 사과·치킨스톡·케첩 · boil | SOURCE_STEP_SCENE | 스톡을 붓고 간 사과·케첩 등을 넣어 저음 | 일치 |
| s57Yi10AB08 | 감자 당근 끓이기 (t12) | 326~376 | 감자·당근 · boil | SOURCE_STEP_SCENE | 감자·당근을 넣고 끓이며 거품을 걷음 | 일치 |
| s57Yi10AB08 | 카레 끓이기 (t15) | 377~462 | boil | SOURCE_STEP_SCENE | 앞부분은 불을 끄고 루를 녹이는 장면(t13·t14 내용), 중간은 걸쭉하게 끓는 카레, 끝은 뚜껑 덮음 | 부분 일치 |
| AtGAVBl1vrQ | 카레 풀기 (MF-8-v3:task-3) | 53~56 | 카레가루 · dissolve(찬물에 따로 풀기) | VIDEO_SCENE | 끓는 냄비에 카레가루를 직접 넣고 저음(따로 찬물에 풀지 않음) | 부분 일치(방법 다름) |
| AtGAVBl1vrQ | 카레 넣고 끓이기 (task-5) | 53~56 | 카레가루 · boil | VIDEO_SCENE | 냄비에 카레를 넣고 저으며 끓임 | 일치 |

### 3.2 오매칭 원인과 수정 (커밋 3c8114e, 해당 결함만)

원인은 `planning/video_link.match_tasks`가 아니라, 매칭에 쓰는 Task 행동을 정하는 `step_images/actions.task_action`에 있었습니다. 같은 함수를 그림 연결에도 쓰므로 그림 누락도 함께 생겼습니다.

1. 소금 후추 뿌리기(ext:t8)가 썰기 장면에 연결됨: 끝의 `손질` 대체 규칙이 "손질한 닭다리살"의 과거 상태 단어를 원문 그대로 읽어 cut_meat로 분류했습니다. → 과거 상태 단어를 지운 문장(`clean`)으로만 판단하고, "소금·후추를 뿌리세요"는 season으로 분류합니다.
2. 가열 전 손질하기(src-9-prep)가 볶기 장면에 연결됨: Planning(recovery.py)이 만든 분리 Task가 원문 "…닭고기를 넣고 볶기"를 그대로 인용해 stir_fry로 분류됐습니다. → 이 표시가 있으면 `prep_ready`로 분류하고, 다음 Task의 가열 행동은 가져오지 않습니다.
3. 닭다리살 손질(ext:t7) 미매칭: "한 입 크기로 써세요"(ㄹ 탈락)를 썰기로 인식하지 못했습니다. → `써세요/써요`를 cut 계열로 인식합니다. 단, "칼을 써요"처럼 도구 목적어는 제외합니다.
4. 그림 누락 원인도 함께 보완했습니다. 갈기(grate), "카레 루를 … 녹이세요"(dissolve), 단독 "불을 끄세요"(turn_off_heat), ACTIVE 유형 "익었는지 확인해요"(check_doneness)입니다.

수정 후 기존 분석으로 다시 매칭했습니다(새 영상 호출 없음). 카레·가라아게·공유 카레 영상의 결과는 같고, 가라아게 t10만 미매칭 사유가 NO_VISIBLE_ACTION에서 NO_SCENE_WITH_TASK_FOOD_AND_ACTION으로 바뀌었습니다. 재패니즈 치킨 카레는 오매칭 2건이 해제되고 t4·t7이 새로 맞게 연결되어 매칭률이 11/18입니다.

수정하지 않은 항목(원인은 특정, 알고리즘·스키마 변경이 필요해 범위 밖):
- 공유 카레 영상 task-3: 장면의 행동(dissolve)과 식재료(카레가루)는 맞지만, "그릇에서 찬물로 따로 풀기"와 "냄비에 바로 풀기"를 구분할 용기·매개 정보가 v1.3 장면 스키마(`actions`·`ingredients`)에 없습니다. 이 영상은 사용자가 공유한 영상이라 fit=false여도 유지되는 경로입니다.
- 공유 영상 레시피 경로 t14(카레 루 녹이기) 미매칭: 장면 문장 검사 단어(`selection.ACTION_WORDS['dissolve']`)에 "녹인"이 없습니다. t15는 원문 12단계 전체 구간(루 녹이기 + 다시 끓이기)을 쓰므로 부분 일치입니다. 원문 한 단계를 여러 Task로 나눠도 구간이 나뉘지 않는 구조적 한계입니다.

## 4. TASK 4 단계별 이미지

### 4.1 생성 전 산출 (기존 31장 재사용 우선)

- `generate_step_images.py --dry-run`: 기존 명세 4장 MAKE(common-prepare-tools, common-check-doneness-beef, common-check-doneness-chicken, menu-MF-8-v3-s4-reduce-milk)를 확인했습니다.
- 재패니즈 치킨 카레(실제 Planning 20개 Task) image_report 결과 다시 쓸 수 있는 기존 그림은 common-peel(감자)·common-cut-meat(닭다리살)뿐이었습니다. 공통 9장(양파 껍질, 당근 껍질, 생강 갈기, 마늘 다지기, 사과 썰기, 사과 갈기, 닭고기 소금·후추, 양파 볶기, 불 끄기)과 이 메뉴 전용 7장(가열 전 준비, 닭고기 볶기, 스톡 끓이기, 감자·당근 끓이기, 루 녹이기, 다시 끓이기, 소금 간)을 추가했습니다.
- 생성 전 필요 수량: **20장**. 닭고기 익음 확인 명세는 "튀긴 가라아게"에서 "익힌 닭다리살 조각"으로 바꿨습니다. 카레에도 같은 그림이 쓰이기 때문입니다. 도구 준비 명세의 빈 category_tags는 기존 테스트 규칙에 맞게 `any`로 채웠습니다.
- 결과: 20장 생성. 자동 검수 19 PASS / 1 FAIL(common-season-chicken, 명세에 없는 소금·후추 그릇 지적)이었습니다. FAIL 1장은 명세의 도구를 보완해 1회 재생성했고 PASS입니다(총 생성 21회).
- 신규 20장은 모두 제가 파일을 직접 열어 확인하고 content_review.json에 기록했습니다(CHECKED, sha256). 글자·로고, 만화풍, 위험 장면, 다 익은 것처럼 보이는 분홍 생고기는 없었습니다. 생고기 그림 2장(소금·후추, 가열 전 준비)은 익히기 전 단계를 보여 주는 그림입니다.
- **human_review: 51장 모두 NOT_REVIEWED**(사람 검수 전). 아래 "AI 내용 확인"은 사람 검수가 아닙니다.

### 4.2 대표 메뉴 전체 Task별 그림 연결표 (준비·대기·확인 Task 포함, 제외 없음)

합계 43/43 Task에 그림 1장씩 연결됐습니다(카레 10/10, 가라아게 13/13, 재패니즈 치킨 카레 20/20). Task 목록은 이번 실제 Planning 결과 기준입니다. 모델 출력이 달라지면 Task 구성도 달라질 수 있습니다.

#### 카레라이스 MF-8-v3 — Task 10개, 그림 연결 10/10

| # | Task ID | 제목 | 유형 | 행동 | 대상 식재료 | 연결 그림(asset_id) | 사유 | 신규 |
|---|---|---|---|---|---|---|---|---|
| 1 | prepare-tools | 조리 도구 준비 | CHECK | prepare_tools | - | common-prepare-tools | MATCHED | 신규 |
| 2 | task-1-veg | 감자·양파·당근 손질하기 | ACTIVE | dice | 감자, 당근, 양파 | common-dice-potato-onion-carrot | MATCHED |  |
| 3 | task-1 | 쇠고기 손질하기 | ACTIVE | dice | 쇠고기 | common-dice-beef | MATCHED |  |
| 4 | task-2 | 쇠고기와 채소 볶기 | MONITORED | stir_fry | 버터, 쇠고기 | menu-MF-8-v3-s1-stir-fry | MATCHED |  |
| 5 | task-3 | 카레 풀기 | ACTIVE | dissolve | 카레가루 | menu-MF-8-v3-s2-dissolve | MATCHED |  |
| 6 | task-4 | 완두콩 넣고 끓이기 | MONITORED | boil | 완두콩 | menu-MF-8-v3-s3-add-peas | MATCHED |  |
| 7 | task-5 | 카레 넣고 끓이기 | MONITORED | boil | 카레가루 | menu-MF-8-v3-s3-pour-curry | MATCHED |  |
| 8 | task-6 | 간 맞추기 | MONITORED | boil | 우유 | menu-MF-8-v3-s4-reduce-milk | MATCHED | 신규 |
| 9 | safety-core-temperature | 속까지 익었는지 확인 | CHECK | check_doneness | 쇠고기 | common-check-doneness-beef | MATCHED | 신규 |
| 10 | task-7 | 밥에 카레 얹기 | ACTIVE | plate | 밥, 카레가루 | menu-MF-8-v3-s5-plate | MATCHED |  |

#### 치킨 가라아게 maff-chicken-karaage-v2 — Task 13개, 그림 연결 13/13

| # | Task ID | 제목 | 유형 | 행동 | 대상 식재료 | 연결 그림(asset_id) | 사유 | 신규 |
|---|---|---|---|---|---|---|---|---|
| 1 | prepare-tools | 조리 도구 준비 | CHECK | prepare_tools | - | common-prepare-tools | MATCHED | 신규 |
| 2 | t2 | 양념 준비 | ACTIVE | mix | 마늘, 생강 | menu-maff-chicken-karaage-v2-s1-seasoning | MATCHED |  |
| 3 | t1 | 닭다리살 손질 | ACTIVE | cut_meat | 닭고기 | common-cut-meat | MATCHED |  |
| 4 | t3 | 닭다리살 버무리기 | ACTIVE | marinate | 닭고기 | menu-maff-chicken-karaage-v2-s1-marinate | MATCHED |  |
| 5 | t4 | 닭다리살 두기 | PASSIVE | marinate | 닭고기 | menu-maff-chicken-karaage-v2-s1-marinate | MATCHED |  |
| 6 | t5 | 달걀 풀기 | ACTIVE | beat_egg | 달걀 | common-beat-egg | MATCHED |  |
| 7 | t7 | 박력분과 감자전분 섞기 | ACTIVE | mix | 감자전분, 밀가루 | menu-maff-chicken-karaage-v2-s3-mix-flour | MATCHED |  |
| 8 | t6 | 닭과 달걀 섞기 | ACTIVE | mix | 달걀, 닭고기 | menu-maff-chicken-karaage-v2-s2-mix-egg | MATCHED |  |
| 9 | t8 | 닭에 가루 입히기 | ACTIVE | coat | 닭고기 | common-coat | MATCHED |  |
| 10 | t9 | 닭 튀기기 | MONITORED | deep_fry | 닭고기 | common-deep-fry | MATCHED |  |
| 11 | t10 | 닭고기 확인 | ACTIVE | check_doneness | 닭고기 | common-check-doneness-chicken | MATCHED | 신규 |
| 12 | safety-core-temperature | 속까지 익었는지 확인 | CHECK | check_doneness | 닭고기 | common-check-doneness-chicken | MATCHED | 신규 |
| 13 | t11 | 닭고기 담기 | ACTIVE | plate | 닭고기 | menu-maff-chicken-karaage-v2-s5-plate | MATCHED |  |

#### 재패니즈 치킨 카레 ext-c83ecdc01d8b575e — Task 20개, 그림 연결 20/20

| # | Task ID | 제목 | 유형 | 행동 | 대상 식재료 | 연결 그림(asset_id) | 사유 | 신규 |
|---|---|---|---|---|---|---|---|---|
| 1 | prepare-tools | 조리 도구 준비 | CHECK | prepare_tools | - | common-prepare-tools | MATCHED | 신규 |
| 2 | t1 | 양파 자르기 | ACTIVE | peel | 양파 | common-peel-onion | MATCHED | 신규 |
| 3 | t2 | 당근 썰기 | ACTIVE | peel | 당근 | common-peel-carrot | MATCHED | 신규 |
| 4 | t3 | 감자 썰기 | ACTIVE | peel | 감자 | common-peel | MATCHED |  |
| 5 | t4 | 생강 갈기 | ACTIVE | grate | 생강 | common-grate-ginger | MATCHED | 신규 |
| 6 | t5 | 마늘 다지기 | ACTIVE | mince | 마늘 | common-mince-garlic | MATCHED | 신규 |
| 7 | t6 | 사과 썰기 | ACTIVE | cut | 사과 | common-cut-apple | MATCHED | 신규 |
| 8 | t6a | 사과 갈기 | ACTIVE | grate | 사과 | common-grate-apple | MATCHED | 신규 |
| 9 | t7 | 닭다리살 손질 | ACTIVE | cut_meat | 닭고기 | common-cut-meat | MATCHED |  |
| 10 | t8 | 소금 후추 뿌리기 | ACTIVE | season | 닭고기 | common-season-chicken | MATCHED | 신규 |
| 11 | t9 | 양파 볶기 | MONITORED | stir_fry | 양파 | common-stir-fry-onion | MATCHED | 신규 |
| 12 | src-9-prep | 가열 전 손질하기 | ACTIVE | prep_ready | 닭고기, 마늘, 생강 | menu-ext-c83ecdc01d8b575e-s9-prep-ready | MATCHED | 신규 |
| 13 | t10 | 닭고기 볶기 | MONITORED | stir_fry | 닭고기, 마늘, 생강 | menu-ext-c83ecdc01d8b575e-s9-stir-fry | MATCHED | 신규 |
| 14 | t11 | 치킨 스톡 넣고 끓이기 | MONITORED | boil | 사과, 치킨스톡, 케첩 | menu-ext-c83ecdc01d8b575e-s10-boil-stock | MATCHED | 신규 |
| 15 | t12 | 감자 당근 끓이기 | MONITORED | boil | 감자, 당근 | menu-ext-c83ecdc01d8b575e-s11-boil-vegetables | MATCHED | 신규 |
| 16 | t13 | 불 끄기 | ACTIVE | turn_off_heat | - | common-turn-off-heat | MATCHED | 신규 |
| 17 | t14 | 카레 루 녹이기 | ACTIVE | dissolve | 카레루 | menu-ext-c83ecdc01d8b575e-s12-dissolve-roux | MATCHED | 신규 |
| 18 | t15 | 카레 끓이기 | MONITORED | boil | - | menu-ext-c83ecdc01d8b575e-s12-simmer | MATCHED | 신규 |
| 19 | t16 | 소금으로 간 맞추기 | ACTIVE | season | - | menu-ext-c83ecdc01d8b575e-s12-season | MATCHED | 신규 |
| 20 | safety-core-temperature | 속까지 익었는지 확인 | CHECK | check_doneness | 닭고기 | common-check-doneness-chicken | MATCHED | 신규 |

### 4.3 전체 그림 비교 검수표 (기존 31장 + 신규 20장 = 51장)

| # | 구분 | asset_id | 파일 | 행동 | 화면에 보이는 식재료 | 자동 검수(gpt-4.1-mini) | AI 내용 확인(Claude) | human_review | 메모 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 기존 | common-dice | common/dice.jpg | dice | 감자, 당근 | PASS | CHECKED | NOT_REVIEWED | 도마 위 깍둑썬 감자와 당근, 칼. 양파 없음. |
| 2 | 기존 | common-julienne | common/julienne.jpg | julienne | 당근 | PASS | CHECKED | NOT_REVIEWED | 도마 위 통당근과 가늘게 채썬 당근, 칼. |
| 3 | 기존 | common-mince | common/mince.jpg | mince | 마늘, 생강 | PASS | CHECKED | NOT_REVIEWED | 통마늘·생강과 잘게 다진 마늘·생강, 칼. |
| 4 | 기존 | common-slice | common/slice.jpg | half_moon | 무 | PASS | CHECKED | NOT_REVIEWED | 연녹색 무(윗동) 반 토막을 반달 모양으로 썬 모습. 특정 채소가 보이므로 중립 아님, 반달썰기이며 편썰기·어슷썰기 아님. |
| 5 | 기존 | common-wash | common/wash.jpg | wash | 상추 | PASS | CHECKED | NOT_REVIEWED | 싱크대에서 흐르는 물로 초록·적상추를 볼과 체에 씻는 모습. |
| 6 | 기존 | common-peel | common/peel.jpg | peel | 감자 | PASS | CHECKED | NOT_REVIEWED | 필러, 껍질 벗긴 감자와 벗기기 전 감자, 껍질. |
| 7 | 기존 | common-cut-meat | common/cut-meat.jpg | cut_meat | 닭다리살 | PASS | CHECKED | NOT_REVIEWED | 빨간 도마 위 통 닭다리살과 한입 크기로 자른 닭다리살, 칼. |
| 8 | 기존 | common-dice-beef | common/dice-beef.jpg | dice | 쇠고기 | PASS | CHECKED | NOT_REVIEWED | 빨간 도마 위 덩어리 쇠고기와 깍둑썬 쇠고기, 칼. |
| 9 | 기존 | common-beat-egg | common/beat-egg.jpg | beat_egg | 달걀 | PASS | CHECKED | NOT_REVIEWED | 유리 볼에 젓가락으로 푼 달걀, 옆에 달걀 3개. |
| 10 | 기존 | common-mix | common/mix.jpg | mix | 다진 고기(종류 확인 불가), 당근, 양파, 부추 또는 파 | PASS | CHECKED | NOT_REVIEWED | 다진 고기와 채소를 섞은 소. 특정 재료가 보이므로 중립 아님, 고기 종류를 확인할 수 없어 매칭 제외. |
| 11 | 기존 | common-marinate | common/marinate.jpg | marinate | 고기(돼지고기 또는 쇠고기, 구분 불가) | PASS | CHECKED | NOT_REVIEWED | 갈색 양념에 버무린 붉은 고기 조각. 고기 종류를 확인할 수 없어 매칭 제외(닭고기 아님). |
| 12 | 기존 | common-coat | common/coat.jpg | coat | 닭고기 | PASS | CHECKED | NOT_REVIEWED | 밑간한 닭고기 조각과 흰 가루, 가루를 입힌 닭고기, 젓가락. 가루는 옷(부재료). |
| 13 | 기존 | common-stir-fry | common/stir-fry.jpg | stir_fry | 고기(종류 확인 불가), 양파, 당근, 피망, 양배추 | PASS | CHECKED | NOT_REVIEWED | 팬에 채 썬 고기·양파·당근·피망 볶음. 중립 아님, 고기 종류 확인 불가로 매칭 제외. |
| 14 | 기존 | common-boil | common/boil.jpg | boil | 감자, 당근, 고기(종류 확인 불가) | PASS | CHECKED | NOT_REVIEWED | 맑은 국물에 감자·당근·고기 덩어리가 끓는 냄비. 중립 아님, 고기 종류 확인 불가로 매칭 제외. |
| 15 | 기존 | common-pan-fry | common/pan-fry.jpg | pan_fry | 채소 부침개 반죽(애호박·당근·부추류, 일부 확인 불가) | PASS | CHECKED | NOT_REVIEWED | 팬에서 채소전 두 장을 지지는 모습. 특정 반죽이라 중립 아님, 재료 일부 확인 불가로 매칭 제외. |
| 16 | 기존 | common-deep-fry | common/deep-fry.jpg | deep_fry | 닭고기 | PASS | CHECKED | NOT_REVIEWED | 기름 냄비에 가루 입힌 닭고기를 튀기고 건지개로 건지는 모습, 옆에 가루 입힌 닭과 망 위 튀긴 닭. |
| 17 | 기존 | common-bake | common/bake.jpg | bake | 모닝빵 모양 빵 반죽 | PASS | CHECKED | NOT_REVIEWED | 오븐 장갑으로 둥근 빵 반죽 팬을 오븐에 넣는 모습. 특정 빵 모양이라 중립 아님, 다른 빵·요리에는 맞지 않아 매칭 제외. |
| 18 | 기존 | common-knead | common/knead.jpg | knead | 밀가루 | PASS | CHECKED | NOT_REVIEWED | 밀가루 뿌린 나무판 위 거친 반죽과 매끈한 흰 반죽. 첨가 재료 없는 흰 밀가루 반죽. |
| 19 | 기존 | common-dice-potato-onion-carrot | common/dice-potato-onion-carrot.jpg | dice | 감자, 양파, 당근 | PASS | CHECKED | NOT_REVIEWED | 도마 위 깍둑썬 감자·양파·당근이 재료별로 나뉘어 있고 칼은 옆에 놓임. 세 재료 모두 분명함. |
| 20 | 기존 | menu-MF-8-v3-s3-add-peas | menu/MF-8-v3-s3-add-peas.jpg | boil | 쇠고기, 감자, 양파, 당근, 완두콩 | PASS | CHECKED | NOT_REVIEWED | 냄비 속 맑은 국물(카레색 없음)에 쇠고기·감자·양파·당근·완두콩이 끓고 나무 주걱. |
| 21 | 기존 | menu-MF-8-v3-s4-reduce | menu/MF-8-v3-s4-reduce.jpg | boil | 카레, 쇠고기, 감자, 양파, 당근, 완두콩 | PASS | CHECKED | NOT_REVIEWED | 걸쭉하게 졸인 카레(쇠고기·감자·당근·완두콩·양파)를 나무 주걱으로 뜬 모습. |
| 22 | 기존 | menu-MF-8-v3-s4-season | menu/MF-8-v3-s4-season.jpg | season | 카레, 우유, 쇠고기, 감자, 양파, 당근, 완두콩 | PASS | CHECKED | NOT_REVIEWED | 되직한 카레 냄비에 우유를 붓는 모습, 옆에 소금병과 통후추 그라인더. |
| 23 | 기존 | menu-maff-chicken-karaage-v2-s1-seasoning | menu/maff-chicken-karaage-v2-s1-seasoning.jpg | mix | 생강, 마늘 | PASS | CHECKED | NOT_REVIEWED | 간장·참기름 그릇, 다진 마늘·간 생강 그릇, 양념을 섞은 볼과 숟가락. 통마늘·통생강·고기 없음(재생성본). |
| 24 | 기존 | menu-maff-chicken-karaage-v2-s1-marinate | menu/maff-chicken-karaage-v2-s1-marinate.jpg | marinate | 닭다리살 | PASS | CHECKED | NOT_REVIEWED | 유리 볼에 간장·생강·마늘 양념을 버무린 생 닭다리살 조각과 젓가락, 옆에 간장·간 생강·다진 마늘 그릇. |
| 25 | 기존 | menu-maff-chicken-karaage-v2-s3-mix-flour | menu/maff-chicken-karaage-v2-s3-mix-flour.jpg | mix | 박력분, 감자전분 | PASS | CHECKED | NOT_REVIEWED | 넓은 그릇의 흰 가루 두 종류를 젓가락으로 섞는 모습. 고기 없음. |
| 26 | 기존 | menu-MF-8-v3-s1-stir-fry | menu/MF-8-v3-s1-stir-fry.jpg | stir_fry | 쇠고기, 감자, 양파, 당근, 버터 | PASS | CHECKED | NOT_REVIEWED | 냄비에서 깍둑썬 쇠고기·감자·양파·당근을 나무 주걱으로 볶음, 옆 도마에 썬 재료와 버터. |
| 27 | 기존 | menu-MF-8-v3-s2-dissolve | menu/MF-8-v3-s2-dissolve.jpg | dissolve | 카레, 물 | PASS | CHECKED | NOT_REVIEWED | 유리 볼에 카레 가루를 물에 푼 모습, 카레 가루 그릇과 물컵. |
| 28 | 기존 | menu-MF-8-v3-s3-pour-curry | menu/MF-8-v3-s3-pour-curry.jpg | boil | 쇠고기, 감자, 당근, 양파, 완두콩, 카레 | PASS | CHECKED | NOT_REVIEWED | 쇠고기·감자·당근·양파·완두콩이 끓는 냄비에 풀어 둔 카레를 붓는 모습. |
| 29 | 기존 | menu-MF-8-v3-s5-plate | menu/MF-8-v3-s5-plate.jpg | plate | 밥, 카레, 쇠고기, 감자, 당근, 완두콩 | PASS | CHECKED | NOT_REVIEWED | 접시의 흰 밥 옆에 국자로 쇠고기·감자·당근·완두콩 카레를 얹는 모습. |
| 30 | 기존 | menu-maff-chicken-karaage-v2-s2-mix-egg | menu/maff-chicken-karaage-v2-s2-mix-egg.jpg | mix | 닭다리살, 달걀 | PASS | CHECKED | NOT_REVIEWED | 유리 볼에서 생 닭다리살 조각에 푼 달걀을 젓가락으로 섞음, 옆에 달걀물 그릇. |
| 31 | 기존 | menu-maff-chicken-karaage-v2-s5-plate | menu/maff-chicken-karaage-v2-s5-plate.jpg | plate | 닭고기 | PASS | CHECKED | NOT_REVIEWED | 망 위 가라아게를 집게로 접시에 담는 모습. |
| 32 | 신규 | common-prepare-tools | common/prepare-tools.jpg | prepare_tools | (식재료 없음) | PASS | CHECKED | NOT_REVIEWED | 조리대 위에 유리 볼 3개, 흰 그릇·사각 접시, 빈 스테인리스 냄비, 빨강·초록 도마 2개, 칼(눕혀 둠), 집게, 젓가락. 식재료·글자 없음. |
| 33 | 신규 | common-check-doneness-beef | common/check-doneness-beef.jpg | check_doneness | 쇠고기 | PASS | CHECKED | NOT_REVIEWED | 접시 위 카레 소스가 묻은 쇠고기 조각을 반으로 가른 단면(속까지 갈색, 분홍빛 없음), 옆에 카레 냄비와 칼(눕혀 둠). |
| 34 | 신규 | common-check-doneness-chicken | common/check-doneness-chicken.jpg | check_doneness | 닭고기 | PASS | CHECKED | NOT_REVIEWED | 접시 위 겉이 노릇하게 익은 닭다리살 조각을 반으로 가른 단면(속 불투명한 흰색, 분홍빛 없음), 칼은 옆에 눕혀 둠. 튀김옷·소스 없음. |
| 35 | 신규 | menu-MF-8-v3-s4-reduce-milk | menu/MF-8-v3-s4-reduce-milk.jpg | boil | 카레, 우유, 쇠고기, 감자, 양파, 당근, 완두콩 | PASS | CHECKED | NOT_REVIEWED | 되직한 카레(쇠고기·감자·양파·당근·완두콩)에 우유를 붓는 모습, 나무 주걱, 옆에 소금 그릇과 통후추 그라인더. |
| 36 | 신규 | common-peel-onion | common/peel-onion.jpg | peel | 양파 | PASS | CHECKED | NOT_REVIEWED | 도마 위 껍질 있는 양파 1개, 껍질 벗긴 양파 반쪽 2개, 벗겨 낸 갈색 껍질, 칼은 도마 옆에 눕혀 둠. |
| 37 | 신규 | common-peel-carrot | common/peel-carrot.jpg | peel | 당근 | PASS | CHECKED | NOT_REVIEWED | 도마 위 껍질 있는 당근, 껍질 벗긴 당근, 벗겨진 당근 껍질, 필러. |
| 38 | 신규 | common-grate-ginger | common/grate-ginger.jpg | grate | 생강 | PASS | CHECKED | NOT_REVIEWED | 강판 위 간 생강, 유리 그릇에 모은 간 생강, 껍질 벗긴 생강 한 조각. 생강 조각은 매끈해 감자처럼 보일 여지가 있으나 간 생강 섬유질로 생강임을 알 수 있음. |
| 39 | 신규 | common-mince-garlic | common/mince-garlic.jpg | mince | 마늘 | PASS | CHECKED | NOT_REVIEWED | 도마 위 깐 마늘 두 쪽과 잘게 다진 마늘, 칼은 옆에 눕혀 둠. 생강 없음. |
| 40 | 신규 | common-cut-apple | common/cut-apple.jpg | cut | 사과 | PASS | CHECKED | NOT_REVIEWED | 도마 위 통사과 1개와 씨를 뺀 사과 조각들, 칼은 도마 옆에 눕혀 둠. |
| 41 | 신규 | common-grate-apple | common/grate-apple.jpg | grate | 사과 | PASS | CHECKED | NOT_REVIEWED | 강판(간 흔적), 유리 그릇에 간 사과, 도마 위 껍질 벗긴 사과 조각. |
| 42 | 신규 | common-season-chicken | common/season-chicken.jpg | season | 닭고기 | PASS | CHECKED | NOT_REVIEWED | 생고기용 빨간 도마 위 한 입 크기 생 닭다리살에 소금·후추가 뿌려진 모습(익히기 전 생고기, 익은 것으로 보이지 않음), 소금·후추 그릇과 그라인더. 1차 생성본은 자동 검수 FAIL(도구 목록 불일치)로 명세의 도구를 보완해 1회 재생성. |
| 43 | 신규 | common-stir-fry-onion | common/stir-fry-onion.jpg | stir_fry | 양파 | PASS | CHECKED | NOT_REVIEWED | 가스레인지 위 냄비에서 노릇하게 볶아진 양파와 나무 주걱, 옆에 생 양파 그릇과 식용유 그릇. |
| 44 | 신규 | common-turn-off-heat | common/turn-off-heat.jpg | turn_off_heat | (식재료 없음) | PASS | CHECKED | NOT_REVIEWED | 가스레인지 화구 위 뚜껑 덮은 스테인리스 냄비, 불꽃 없음, 조절 손잡이. 식재료가 보이지 않음. |
| 45 | 신규 | menu-ext-c83ecdc01d8b575e-s9-prep-ready | menu/ext-c83ecdc01d8b575e-s9-prep-ready.jpg | prep_ready | 마늘, 생강, 닭고기 | PASS | CHECKED | NOT_REVIEWED | 인덕션 위 빈 냄비 옆에 다진 마늘 그릇, 간 생강 그릇, 소금·후추로 밑간한 생 닭다리살 그릇. 가열 전 상태. |
| 46 | 신규 | menu-ext-c83ecdc01d8b575e-s9-stir-fry | menu/ext-c83ecdc01d8b575e-s9-stir-fry.jpg | stir_fry | 닭고기, 마늘, 생강, 양파 | PASS | CHECKED | NOT_REVIEWED | 무쇠 냄비에서 볶은 양파와 닭다리살 조각, 다진 마늘·생강 알갱이를 나무 주걱으로 볶는 모습. 마늘과 생강 알갱이는 화면에서 서로 구분하기 어려움. |
| 47 | 신규 | menu-ext-c83ecdc01d8b575e-s10-boil-stock | menu/ext-c83ecdc01d8b575e-s10-boil-stock.jpg | boil | 닭고기, 양파, 치킨스톡, 사과, 케첩 | PASS | CHECKED | NOT_REVIEWED | 닭고기·양파가 든 냄비 국물에 간 사과와 케첩이 올라가 끓는 모습, 옆에 치킨 스톡·간 사과·케첩·꿀·간장 그릇. |
| 48 | 신규 | menu-ext-c83ecdc01d8b575e-s11-boil-vegetables | menu/ext-c83ecdc01d8b575e-s11-boil-vegetables.jpg | boil | 감자, 당근, 닭고기, 양파 | PASS | CHECKED | NOT_REVIEWED | 맑은 국물에 큼직한 감자·당근, 닭고기, 양파가 보글보글 끓는 무쇠 냄비. 카레 루 넣기 전. |
| 49 | 신규 | menu-ext-c83ecdc01d8b575e-s12-dissolve-roux | menu/ext-c83ecdc01d8b575e-s12-dissolve-roux.jpg | dissolve | 카레 루, 감자, 당근, 닭고기 | PASS | CHECKED | NOT_REVIEWED | 도마 위 고형 카레 루 블록 3개, 국물(감자·당근·닭고기) 속 국자 안에서 녹아 풀리는 카레 루, 나무 주걱. 양파는 뚜렷하지 않음. |
| 50 | 신규 | menu-ext-c83ecdc01d8b575e-s12-simmer | menu/ext-c83ecdc01d8b575e-s12-simmer.jpg | boil | 카레 루, 감자, 당근, 닭고기, 양파 | PASS | CHECKED | NOT_REVIEWED | 걸쭉한 갈색 카레에 감자·당근·닭고기·양파가 보이며 보글보글 끓는 무쇠 냄비, 나무 주걱. |
| 51 | 신규 | menu-ext-c83ecdc01d8b575e-s12-season | menu/ext-c83ecdc01d8b575e-s12-season.jpg | season | 카레 루, 감자, 당근, 닭고기 | PASS | CHECKED | NOT_REVIEWED | 걸쭉한 치킨 카레 냄비를 나무 주걱으로 젓는 모습, 옆에 소금 그릇과 계량스푼. |

## 5. TASK 5 가전·기존 기능 회귀

실제 Planning(가전 BEF3WBQT 등록 상태)을 쓰고, 개발용 Cooking 어댑터와 Mock 전송기로 조리 세션 전체를 처음부터 끝까지 진행했습니다. 실제 기기·ThinQ 호출은 0건입니다(HTTP 계수 0).

| 메뉴 | Task | 화면 표시값(display_text) | 결정값 | Mock 전송값(Command.settings) | 일치 |
|---|---|---|---|---|---|
| 카레 MF-8-v3 | 쇠고기와 채소 볶기 | 인덕션 6단 | heat_level 6 (공식 범위 6~8 시작값) | heat_level 6, transport MOCK, remote_start false | 예 |
| 카레 MF-8-v3 | 카레 넣고 끓이기 | 인덕션 4단 | heat_level 4 (승인된 유사 규칙 induction-thick-simmer) | heat_level 4, MOCK | 예 |
| 카레 MF-8-v3 | 간 맞추기(졸이기) | 인덕션 4단 | heat_level 4 (같은 규칙) | heat_level 4, MOCK | 예 |
| 가라아게 v2 | 닭 튀기기 | 인덕션 8단 | heat_level 8 (공식 범위 8~9 시작값) | heat_level 8, MOCK | 예 |

- 가열 Task마다 값은 하나이고, 범위나 "권장" 문구는 표시값에 없습니다. 완두콩 넣고 끓이기는 근거 규칙이 없어 설정값 없이 수동 안내입니다(기존 설계).
- 회귀 테스트(인분 환산·타이머·병행 조리·조리 질문·예상 시간 제거·위생 단계 간소화·G01~G03·그림): 관련 12개 파일 296 passed, 3 xfailed.

## 6. 테스트

- `cd backend; DEMO_TOKEN_01=t1 DEMO_TOKEN_02=t2 APP_ENV=test python -m pytest -q -p no:cacheprovider -n 4` → **2097 passed, 18 skipped, 3 xfailed** (Windows, Python 3.12.10)
- `ruff check backend --select E9,F63,F7,F82` → All checks passed
- `test_every_pictured_step_of_the_representative_menus_has_one_fitting_picture`(카레 11·가라아게 12, 기록된 실제 모델 계획 재생) 통과
- 테스트 변경: 실제 계획 문장 11개의 행동 분류 테스트를 추가했습니다. `test_bundled_pictures_fit_the_representative_menus`는 이제 안전 확인 Task에 익음 확인 그림이 붙는다고 기대합니다(그림이 없을 때 작성된 단언).

## 7. 검증하지 못한 항목

- 사람 검수: 51장 모두 `human_review=NOT_REVIEWED`입니다. 위 비교표로 사람이 확인해야 합니다.
- 영상 구간 판정은 AI 프레임 확인(구간당 3장)입니다. 실제 재생 전체를 사람이 본 검수가 아닙니다.
- 재패니즈 치킨 카레 전용 그림 7장은 외부 레시피 스냅샷 `ext-c83ecdc01d8b575e`(version 1) 기준입니다. 같은 영상을 다시 추출해 id나 원문 단계 번호가 바뀌면 연결되지 않고, 공통 그림이나 글로만 표시됩니다.
- Gemini 분석 결과는 이 PC의 로컬 개발 캐시(`backend/.local/video_cache`)에만 있습니다. 운영 캐시에는 들어가지 않았습니다.

## 8. Backend·Flutter 인계 항목

1. Flutter `searchMenu`가 Agent Recognition을 거치지 않는 경로(카탈로그 제목 부분 일치)는 그대로입니다. 비요리 입력 차단은 Agent 경로(`run_menu_request`)에서만 보장됩니다.
2. 그림 행동이 추가됐습니다(grate, prep_ready, turn_off_heat, Active check_doneness). Backend는 `step_images(plan)`의 image_url을 그대로 쓰면 되며, 새 정적 파일 20장의 배포가 필요합니다.
3. 관찰(수정 안 함, Planning 표시): 영어 분량이 들어간 공유 영상 레시피는 "사용량(추정 기준 인분으로 환산): 양파 2 ONIONS / 1 ½ LB (680 g)"처럼 원문 분량이 줄바꿈과 함께 그대로 표시됩니다.
