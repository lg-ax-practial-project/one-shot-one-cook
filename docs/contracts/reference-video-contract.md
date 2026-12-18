# 참고 영상 계약

## TASK 4a — 검색

`agent.reference_video.search.SearchService(YouTubeClient(), cache=shared_cache).search(menu, synonyms=(), config=SearchConfig(), refresh=False)`.
Client는 요청별로 생성한다. HTTP 재시도 없음. 캐시 미스당 search.list 최대 1회, videos.list 일괄 최대 1회. 키는 backend/.env의 YOUTUBE_API_KEY를 환경 로더가 제공하며 헤더로만 보낸다. OAuth 없음.

검색 조건: 메뉴 + 만드는 법, video, relevance, 15개, embed 가능, ko/KR. 상세 조회에서 공개·업로드 완료·임베드·지역·연령·라이브·2~20분·메뉴 제목 및 조리 문맥을 검사한다. 통과 후보만 조회수 내림차순이다. 조회수는 조리 정확성이나 안전성의 근거가 아니다. SearchConfig 및 synonyms로 검색 필터를 조정할 수 있다.

결과는 menu, candidates, rejected, cache_hit, api_counts, elapsed_sec이다. 후보에는 video_id/url/title/channel/description/view_count/duration_sec/embeddable/menu_match/selection_reason/fetched_at/rank가 있다. 캐시 키는 정규화 메뉴·별칭·검색 설정이고 기본 TTL 24시간, refresh로 우회한다. 현재 캐시는 호출자가 공급하는 메모리 저장소이며 운영 공유 캐시가 아니다.

오류는 VideoError.code로만 외부에 노출한다. QUOTA_EXHAUSTED/API_DISABLED/KEY_INVALID/KEY_RESTRICTION 및 HTTP 상태를 구분한다. 원본 오류 응답·키·요청 URL은 기록하지 않는다. 실패 시 Cooking을 막지 않는 것은 호출자 계약이다. 검색 결과는 영상 내용 분석 성공을 뜻하지 않는다.

## 개발 명령

backend에서 `.venv/Scripts/python.exe -m agent.reference_video.cli search --menu 김치볶음밥 --output .local/search.json`. 출력은 새 .local 파일만 허용한다. 운영 캐시나 DB에 쓰지 않는다.

## 공식 규격

- [search.list](https://developers.google.com/youtube/v3/docs/search/list)
- [videos.list](https://developers.google.com/youtube/v3/docs/videos/list)
- [quota](https://developers.google.com/youtube/v3/determine_quota_cost)

할당량은 API 콘솔 및 최신 공식 표를 기준으로 확인한다. 보고에는 과거 고정 단위 추정 대신 실제 endpoint 호출 수를 기록한다.

## TASK 4b — 실제 미디어 및 단계 매핑

`reference_from_recipe(DB원본)`은 recipe_id, version, title, 실제 step_key/instruction, 재료명을 추출한다. 순번으로 임의 ID를 만들지 않는다. `analyze_candidates(candidates, reference, GeminiVideoProvider(), cache=LocalVideoCache())`는 검색과 독립된 영상 요청이다. 모델은 REFERENCE_VIDEO_MODEL 또는 명시적 인자로 지정하며 코드 기본값은 없다. 기존 GEMINI_API_KEY와 HTTPX REST generate_structured를 재사용한다. google-genai는 현재 환경에 설치되어 있지 않으며 새 SDK를 중복 도입하지 않았다.

공식 generateContent `contents.parts.fileData.fileUri`에 정규 YouTube URL을 넣는다. Static 기본 처리, tools/agentic 없음. 제목·설명은 분석 프롬프트 입력에서 제외하고 실제 DB 단계와 영상 길이를 제공한다. 영상 다운로드·재업로드·비공식 자막은 없다. [공식 미디어 예시](https://ai.google.dev/gemini-api/docs/video-understanding.md?generate-content=true), [REST Part](https://ai.google.dev/api/generate-content).

전송 JSON Schema는 required/type/enum/additionalProperties=false를 유지하되 복잡한 길이·배열 범위 제약을 제외한다. 응답은 제한을 유지한 Pydantic 모델로 재검증한다. 모델은 장면 시간을 MM:SS로 출력하고 Python이 초로 바꾼다. 음수/불량 형식/역전/영상 범위 초과/시간순서 오류/없는 DB 단계 ID/중복 ID는 거절한다. HIGH여도 원문 재료 누락이나 대체·상이 근거가 있으면 해당 step_map 시작·끝은 null이다. 미확인 단계는 null로 채운다. 전처리된 관찰 의미의 정확성까지 보증하지 않는다.

수치 value_text가 짧은 quote에 직접 나타나고 시각이 범위 안이어야 한다. 음성의 '다섯 개'를 모델이 '5개'로 바꾸면 직접 인용 일치가 아니므로 거절한다. 이를 실제 가전 설정이나 조리 시간으로 적용하는 경로는 없다. 영상 구간 길이는 재생 안내용이며 Planning 시간을 변경하지 않는다.

검색 search1/details1, 분석 후보 최대2. **분석 총 호출은 스키마 복구를 포함해 최대2회**이며 복구는 최대1회다. 시간 오류는 다음 후보를 시도하고, quota/auth/입력 거절은 중단한다. 자동 HTTP/SDK 재시도0. 영상 timeout 기본90초/전체180초(사진과 별도); 이미 전송된 호출은 취소/무료화가 보장되지 않는다. 성공 결과와 실패 예외 모두 api_counts를 제공한다. 실제 요청 usageMetadata를 받은 경우 token 목록을 남기고, 없는 값은 null이다.

## 캐시 및 Backend 연결 경계

LocalVideoCache 기본 경로는 backend/.local/video_cache/, TTL 7일, 임시 파일 후 원자적 교체다. 키: video_id + recipe_id/version + DB 단계/재료 fingerprint + prompt version + model + schema version. 버전·단계·모델 변경은 무효화한다. 오래되거나 손상된 캐시는 미스로 처리한다. Cooking은 결과를 읽기만 하며 재분석하지 않는다. 이 폴더는 Git 제외이고 EC2로 자동 전송되지 않는다.

운영에서는 Backend가 Redis 또는 기존 영속 구조의 cache adapter `get(key)->dict|None`, `put(key,value)`를 제공해야 한다. 값에는 위 결과, stored_at, TTL, provenance가 필요하다. TTL 정책은 공유 저장소에서 집행한다. 실제 서버용 Worker/DB 쓰기는 이 모듈에서 하지 않는다. Celery 요청은 recipe_id/version/단계 fingerprint, 선택 토큰, video 후보/검색 입력, model/prompt/schema, job_id와 idempotency key를 보존하고 상태 PENDING/RUNNING/DONE/FAILED/UNAVAILABLE 및 안전한 오류/호출량/경과를 저장한다. 같은 idempotency key는 lease/원자적 SET NX로 실행을 한 번만 예약하고, 완료 적용 시 현재 선택 토큰과 recipe version을 다시 비교해야 한다. 화면은 기존 Planning 결과를 계속 표시하고 Cooking 시작은 이 Job 완료에 의존하지 않는다.

운영 사전 분석은 **배포 환경 자체**에서 동일 입력·설정으로 실행해 운영 cache adapter에 저장하거나, Backend가 출처/버전/스키마를 검증한 명시적 import 작업으로 준비해야 한다. 로컬 캐시 존재를 운영 준비로 간주하지 않는다. 개발 warm CLI와 화면 Adapter는 TASK 4c에서 연결한다.

## 공유 URL 경로

`video_id_from_url`은 HTTPS YouTube watch/youtu.be만 받아 정규 ID를 만든다. 공식 상세 API로 접근 가능성을 확인한 뒤 `identify_shared_video(video, provider)`가 실제 fileData 미디어로 메뉴를 식별한다(최대2회, 스키마 복구 포함). 이후 기존 Recognition 메뉴 검색으로 **DB 후보를 제안하고 사용자 승인**을 받는다. 승인 전 Planning을 실행하거나 공유 영상 자체를 PRIMARY_RECIPE로 전달하지 않는다. 인기도 검색을 하지 않으며, 승인 뒤 DB와 영상의 차이를 안내해야 한다. 메뉴 식별 요청과 승인 후 DB 단계 매핑 요청은 별도 요청으로 각각 통계와 중복 방지 키를 기록한다.

## TASK 4c — 개발용 비동기 및 재생

`playground.video_adapter.DevelopmentVideoJobs.submit(key, operation)`은 daemon thread에서 실행하고 job_id를 즉시 반환한다. 작업 동시 실행2개/보관 최대100개/기본 만료240초, 상태 PENDING/RUNNING/DONE/FAILED/UNAVAILABLE. `snapshot(key)`는 대기하지 않는다. 같은 recipe_id/version/model/요청 유형/공유 URL/prompt/schema 키는 기존 job_id를 돌려주므로 화면 재렌더링이 API를 반복하지 않는다. 실패·시간초과 작업도 자동 재제출하지 않는다. 프로세스 재시작 시 작업 기록은 사라지며, 운영 분산 잠금/큐/영속 상태를 대체하지 않는다.

Streamlit `st.fragment(run_every=1)`는 상태만 확인하고, 네트워크·Gemini 실행은 worker에서 한다. 메뉴 선택 시 자동 예약하며 별도 첫 검색 버튼은 없다. 결과 적용 시 선택 토큰 및 recipe_id/version을 검사한다. 이전 메뉴 작업은 이미 전송된 요청을 취소하지 못할 수 있지만 새 메뉴에 적용하지 않는다. 공유 URL 요청과 메뉴 검색 요청의 키·범위를 구분하며 공유 URL은 Recognition 경로에만 적용한다. Worker에서 Streamlit API를 호출하지 않는다.

Cooking의 `render_task_video`는 세션에 확보된 결과를 읽기만 한다. task_source_refs의 recipe prefix를 확인하고 DB step_key에 연결한다. 인분/원문 지시/가전 변경이 있거나 동일성을 확인하지 못하면 전체 영상만 제공한다. 유효한 연결은 공식 `st.video(url,start_time=초,end_time=초)`로 표시한다. 영상 미확보/실패는 사진 확인·시작·완료 게이트를 추가하지 않는다. 실제 READY/안전/사용자 확인 게이트는 기존 Cooking 규칙을 따른다.

TEST_FIXTURE 전용 'Mock 영상 매핑 UI 시험'은 10~20초를 명시적 Mock 값으로 표시한다. 실제 Gemini 분석·실조리 단계 매핑이 아니며 캐시/운영 Agent에 전달하지 않는다. 실제 LIVE 계획에서는 제공하지 않는다.

## 개발 실행 및 예열

backend에서 `python -m streamlit run playground/main.py --server.address 127.0.0.1`. 기존 requirements-dev.txt를 사용한다. 사이드바의 '참고 영상 모델 ID' 또는 프로세스 REFERENCE_VIDEO_MODEL에 계정에서 검증한 모델을 지정한다. 키는 기존 backend/.env만 읽는다. 모델 미지정이면 UNAVAILABLE이며 기본 기능을 유지한다.

`python -m agent.reference_video.cli warm --recipe-id FS-2958-v1 --model gemini-3.5-flash-lite --output .local/warm-new.json`. 모델명은 이번 계정에서 확인한 실행 예시이며 코드 기본값이 아니다. 최초 캐시 미스는 실제 검색/분석을 실행한다. 재실행은 recipe fingerprint index를 먼저 조회해 외부 호출0으로 재사용한다. --refresh는 명시적으로 캐시를 우회하며 비용이 발생할 수 있다. --output은 새로운 .local 파일만 허용한다. request_elapsed_sec는 이번 요청, elapsed_sec는 캐시에 보존된 분석 시간이다. 로컬 .local/video_cache/의 예열이 EC2 운영 캐시를 준비하지는 않는다. 운영 사전 분석/Redis 계약은 위 항목을 따른다.

## 재생 조건 (v1.7 확인)

공식 iframe `https://www.youtube.com/embed/<video_id>?start=<s>&end=<e>`를 웹 페이지 안에 넣으면 재생된다(Streamlit에서 확인). Referer 없이 embed URL을 최상위로 열면 YouTube 오류 153이 난다. Flutter는 origin이 있는 WebView iframe 또는 공식 플레이어 SDK를 쓴다. start/end가 null이면 전체 영상만 제공한다.

## 최종 잔여 개선 TASK 5 — 레시피 기반 자동 선정 (Agent 전용, 선택 필드)

`agent.reference_video.selection.select_reference_video(recipe, GeminiVideoProvider(), plan=None, roles=None, shared_url=None, cache=..., selection_cache=...)`.
앱에서 `POST /v1/sessions/{session_id}/video-links`에 `recipe_id`만 보내면 Worker가 레시피 기반 자동 선정을 실행한다. `url`을 함께 보내면 지정한 영상에서 구간을 찾는다. 두 경우 모두 기존 인증과 `Idempotency-Key`를 사용한다.

`GET /v1/jobs/{job_id}`의 결과에서 영상 주소와 제목(`video_url`, `video_title`)을 확인한다. 맞는 후보가 없으면 `NO_MATCH`와 빈 영상 주소가 오며 기존 후보 목록에서 직접 고를 수 있다. 구간이 연결된 세션 Task는 기존 `video_url`, `video_start_sec`, `video_end_sec`를 사용한다. 영상 분석은 조리 진행을 막지 않는다.

순서: ① 사용자가 공유한 YouTube(항상 사용, 검색으로 대체하지 않음) 또는 레시피 원문 `source.url`의 YouTube(메뉴 관련성 확인 후 분석, 기준 통과 시 검색 생략). 공유 영상 레시피(`source.kind=shared_video`, `step_times`)는 추가 영상 호출 없이 그 장면을 쓴다. ② 검색어는 코드가 만든다: 정규화 메뉴명(웹 제목의 "레시피/만들기" 접미어 제거, 여러 메뉴 나열 시 첫 메뉴) + 핵심 재료 1~2개(`roles` = recipe_ingredient_roles의 MAIN/SUB 우선, 없으면 원문 group 주재료/부재료, 둘 다 없으면 첫 재료 1개; 기본 양념·밥·물·메뉴명에 이미 있는 재료 제외) + 메뉴명에 없는 특징 조리법(튀김/오븐/구이). 검색어 생성 LLM 호출 없음. YouTube search.list는 요청당 최대 1회. ③ 후보 점수: 제목 메뉴명(+5)/별칭(+3), 핵심 재료 제목(+2)·설명(+1), 주요 조리 행동(+1), 3~15분(+1), 레시피에 없는 주재료 계열이 제목에 있음(-4), 변형·비조리 표현(-2). 설명에 재료가 없다는 것은 감점하지 않는다. 같은 점수는 조회수로만 정렬. 점수는 분석 순서만 정한다. ④ 1순위 분석 → 유효 Task 매칭률이 `MATCH_RATE_THRESHOLD = 0.30` 미만이거나 주요 가열 Task(볶기·끓이기·튀기기·부치기·굽기)가 하나도 맞지 않으면 차순위를 한 번 더 분석. 기준을 넘는 영상 중 매칭률이 높은 것을 고르고, 모두 미달이면 영상 없이 진행(`status=NO_VIDEO`).

호출 상한: Gemini 영상 분석은 원문 영상과 스키마 복구를 포함해 요청당 최대 2회(`GEMINI_CALL_CAP`). 후보가 여럿이면 첫 후보는 1회만 쓰고(같은 영상 재시도보다 다음 후보 우선), 스키마 복구는 마지막으로 분석할 수 있는 후보에만 쓴다. 원문 영상(사용자 공유 제외)도 1회만 쓴다. 캐시된 분석은 호출 0이므로 상한과 관계없이 읽는다. 상한 초과는 코드에서 예외로 막는다.

유효 Task: 계획의 Task 중 원문 단계에 연결된 것. 위생·도구 준비(원문 단계 없음), 안전 확인(CHECK), 대기(PASSIVE·WAIT)는 분모에서 뺀다. 계획이 없으면 원문 단계 하나를 Task 하나로 센다. 원문 한 단계가 여러 Task로 나뉜 경우, 장면의 행동·화면 근거(`action`, `visual_evidence`)에 그 Task의 행동이 보일 때만 같은 구간을 연결한다. 음성 설명이나 모델의 매핑 근거 문구만으로는 연결하지 않는다.

결과(모두 선택 필드, 기존 필드 의미·타입 변경 없음):

| 필드 | 의미 |
|---|---|
| `schema_version` | `reference-video-selection/v1` |
| `status` | `SELECTED` 또는 `NO_VIDEO` |
| `selected_video` | `{video_id, url, title, channel, duration_sec, origin: SHARED\|SOURCE\|SEARCH\|SHARED_VIDEO_RECIPE}` 또는 null |
| `unselected_reason` | `NO_FIT_VIDEO`, `NO_CANDIDATES`, `SEARCH_FAILED`, `SHARED_VIDEO_UNUSABLE`, `ANALYSIS_BUDGET_SPENT` |
| `query` | `{text, menu, core_ingredients, method, basis}` |
| `candidates[]` | `video_id, url, title, channel, duration_sec, view_count, selection_rank, selection_score, score_reasons[]` |
| `analyzed[]` | 분석한 영상별 `video_id, origin, call_budget, cache_hit, video_tasks, matched_tasks, match_rate, threshold, main_cooking_tasks, main_cooking_matched, fit, unfit_reason, error, task_matches` |
| `task_matches[]` | 선택 영상의 Task별 `task_id, recipe_step_id, action, targets, video_start_sec, video_end_sec, match_status(MATCHED\|UNMATCHED\|NOT_VIDEO_TASK), match_basis(SOURCE_STEP_SCENE\|NEIGHBOR_SCENE\|VIDEO_SCENE), scene_id, shared_scene_with, unmatched_reason(NO_VISIBLE_ACTION\|NO_SCENE_WITH_TASK_FOOD_AND_ACTION\|NO_VALID_SCENE\|TASK_NOT_SHOWN_IN_SHARED_STEP_SCENE 또는 제외 사유), evidence`. G02: `MATCHED_STEP_SHARED` 폐지, 장면 스키마 `reference-video-map/v1.3`의 `ingredients·actions·confidence`로 Task별 검증 |
| `match` | 선택 영상의 매칭률 요약 |
| `analysis` | 선택 영상의 기존 `analyze_candidates` 결과(그대로 `link_result`에 사용) |
| `api_counts` | `youtube_search_calls, youtube_details_calls, gemini_calls, schema_recoveries` |

캐시: 영상 분석 캐시(`analysis_key`, 기존)와 선정 캐시(`selection_key` = 선정 버전·recipe_id/version·recipe fingerprint·모델·검색어·공유 URL·유효 Task 목록·기준값)를 분리했다. 인분 변경은 원문 단계·재료명이 같아 fingerprint가 같으므로 재분석하지 않는다. 다른 레시피의 선정 결과는 fingerprint가 달라 재사용하지 않는다. 실패(할당량·네트워크)는 캐시하지 않는다. 링크는 검증된 장면(HIGH, 영상 범위 안, 시작<끝)만 만들고, 영상 전체를 성공으로 연결하지 않으며, 영상에 맞추려고 레시피·계획을 바꾸지 않는다.

비교 실행: `python -m agent.reference_video.evaluation.compare_selection --input agent/reference_video/evaluation/inputs/curry.json --model gemini-3.5-flash-lite --output .local/video-compare-curry.json` (출력은 새 .local 파일, 분석은 `.local/video_cache`에 남아 재실행 비용 0).
