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
