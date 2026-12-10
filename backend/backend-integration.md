# 원샷원쿡 백엔드 연결 규약

팀 README의 디렉터리와 노션 D3 v1.1 제안안을 기준으로 만든 **로컬 통합용 부분 구현**이야. 팀 승인 전이며 노션에서 참조한 원본 `schemas.py`와 `agent_contract.py`는 확인한 팀 main에 없었어. 앱과 Agent가 이 모델을 팀 최종 타입으로 채택하기 전에 필드와 이벤트 범위를 함께 대조해. [D3 API](https://app.notion.com/p/9ae666688b2f83c49ca6816406c7b94a) · [Agent 계약](https://app.notion.com/p/c0b666688b2f8388848e8179456e81d5)

### 앱이 호출하는 순서

현재 실행 형식은 [OpenAPI](openapi.json)에 있어. 아래는 접수와 결과가 어떤 요청으로 이어지는지 보는 표야.

| 순서 | 경로 | 동작 |
| --- | --- | --- |
| 시작 | GET /v1/me | 테스트 사용자와 진행 중인 세션, 보유 가전 ID 조회 |
| 메뉴 | POST /v1/menu-recognitions | multipart의 kind=ingredients_photo 또는 dish_photo와 photo 파일, 링크는 JSON kind=link와 url. 세션 없이 작업 번호 반환 |
| 참고 영상 | GET /v1/reference-video?q=메뉴명 | 선택 메뉴의 YouTube 영상 목록. 인증 토큰을 보내고, 후보가 없으면 `{"videos":[]}` |
| 선택 | POST /v1/recipe-recommendations · GET /v1/recipes?q= | 확정 재료와 시드 레시피 비교 또는 메뉴명 검색 |
| 기준 레시피 선택 | GET /v1/catalog/recipes?ingredient=감자&ingredient=양파 | 확정 재료 이름과 기준 레시피 재료 이름을 비교해 일치하는 재료가 많은 순서로 반환. 각 항목에 조리 순서와 부족한 재료(`missing`) 포함 |
| 조리 안내 (음성) | POST /v1/cooking-speech | 인증 토큰과 `{"text":"감자를 썰어요."}`를 보내면 서버에서 Gemini Enya 음성을 생성해 `audio/wav`로 반환. 서버의 `GEMINI_API_KEY` 사용 |
| 계획 | POST /v1/sessions → GET /v1/jobs/{job_id} → GET /v1/sessions/{session_id} | 두 메뉴까지 접수. 작업이 completed가 되면 세션에서 단계 확인 |
| 재계획·시작 | POST /v1/sessions/{id}/replan · /start | 최신 버전을 보내 계획 다시 만들기 또는 조리 시작 |
| 상태 사진 | POST /v1/sessions/{id}/photos → GET /v1/jobs/{job_id} | 현재 단계 ID, 버전, 파일. 재촬영 시 앞선 작업 번호와 새 요청 키 |
| 사용자 행동 | POST /v1/sessions/{id}/events | task_completed, answer_submitted, photo_result_acknowledged 지원. 이벤트 처리 후 최신 세션 반환 |
| 마무리 | POST /v1/sessions/{id}/finish → /save → GET /v1/sessions?state=saved | 테스트 단계 완료 후 저장. 같은 세션은 한 번만 목록에 표시 |
| 중단 | POST /v1/sessions/{id}/cancel | 취소 뒤 도착한 일반 작업 결과 무시 |

**실행 예시**. 테스트 사용자 1이 보낼 첫 요청 본문이야.

```json
{"recipe_ids":["rcp_curry_v1","rcp_karaage_v1"],"servings":2,"preferences":{},"appliance_ids":["app_ind_01","app_oven_01"]}
```

인증에는 `Authorization: Bearer <토큰>`을 보내. `DEMO_TOKEN_01`은 기본 테스트 사용자, `DEMO_TOKEN_02`는 소유권 테스트용 사용자야. 상태를 변경하는 POST에는 UUID v4인 `Idempotency-Key`가 필요해. 같은 키와 같은 요청이면 최초 응답을 돌려주고, 내용이 바뀌면 409야. 세션 변경에는 마지막 조회의 `plan_version`이 필요해. 같은 이벤트는 다른 요청 키로 다시 와도 한 번만 반영해.

메뉴 인식 및 조리 사진 처리 전에 `POST /v1/me/consents`에 동의 버전과 `items.privacy`를 제출해. 조리 이력을 새로 저장하려면 `items.history_storage` 동의도 필요해. 두 동의는 `GET /v1/me` 응답에서 확인할 수 있어. `items.test_photo_storage`는 별도로 기록해.

참고 영상 응답은 `{"videos":[{"title":"영상 제목","url":"https://www.youtube.com/watch?v=VIDEO_ID"}]}` 형식이야. 메뉴와 관련 있고 한국에서 공개 임베드 가능한 후보를 조회수, 좋아요 순서로 최대 3개 돌려줘. API 서버에 `YOUTUBE_API_KEY`를 주입해야 해. 유튜브 키나 할당량 문제는 503, 외부 요청 오류는 502이며 조리는 계속 진행할 수 있어.

### 안지성의 코드를 꽂는 곳

1. 기존 시연 워커의 기본값은 `AGENT_MODULE=app.services.fixture_agent`야. 이 경로는 `run_plan`의 결과를 단계 목록인 `PlanOutput`으로 검증해.
2. 실제 Planning 코드는 `backend/agent/`에 있어. `agent.entrypoints.run_plan`은 기존 형식에서 단계 간 선후 관계와 계획 상태가 사라지는 것을 막기 위해 예외를 발생시켜. 상세 계획은 별도 함수 `run_plan_detailed`에서 받아. 이 브랜치에서는 로컬·테스트 환경에서 지정한 샘플로만 이 함수를 호출해. 결과와 제한 사유는 작업 번호로 조회해. [상세 연동 명세](../docs/contracts/planning-backend-integration.md)
3. 작업 ID를 그래프의 thread_id로 사용해. 사진은 원본 바이트 대신 서버가 발급한 `image_ref`로 받아. 현재 공용 볼륨에서 `DATA_DIR / image_ref`로 열 수 있어. DB에 결과를 쓰는 주체는 서버야.

| 함수 | 입력 | 출력 |
| --- | --- | --- |
| run_plan | job_id, session_id, 메뉴, 가전, 인원, 취향 | PlanOutput. 로컬 예제는 메뉴마다 확인용 초안 단계 하나 |
| run_photo_check | job_id, session_id, task_id, task_revision, image_ref | PhotoOutput. 완료 결과 또는 waiting_input과 질문 |
| resume_photo_check | 같은 job_id, question_id, answer 및 사진 입력 | PhotoOutput. 멈췄던 작업을 이어서 처리 |
| run_menu_recognition | kind, URL 또는 image_ref, 세션 없는 job_id | MenuResult. 재료 확인 또는 메뉴 선택으로 연결. 이 함수는 메뉴 입력용 임시 연결 규약이야. |

운영 전환에는 실행 가능한 계획의 단계·선후 관계, 사용자 소유 가전, 작업 전체 AI 호출 한도 검증과 배포 이미지에 Agent를 포함한 통합 시험이 남아 있어. 현재 `agent.entrypoints`의 사진·메뉴 함수는 시연용 고정 응답 함수를 사용해.

예제는 `backend/app/services/fixture_agent.py`, 실제 타입은 `backend/app/schemas/contracts.py`에 있어. 개발용 사진은 파일명 `ask_`면 추가 질문, `normal_`이면 정상, 기본값이면 재촬영으로 동작해. 재촬영을 두 번 이어가면 추가 확인으로 넘어가. 이미지 내용으로 판단하는 기능은 안지성의 Agent를 연결한 뒤 검증해야 해.

### 장애 처리와 검증 경계

- SQLite 트랜잭션이 세션·작업·발행 대기·최초 응답을 함께 기록해. 발행 실패 시 같은 번호로 재발행해. 결과 적용은 작업 번호와 답변 회차를 확인해 한 번만 커밋해. 워커의 외부 호출 자체가 반드시 한 번만 실행된다는 보장은 없어.
- 워커는 일시적인 연결 오류와 시간 초과에 최대 두 번 재시도해. 이 로컬 구현의 작업 만료는 접수부터 계획 300초·사진 90초이며, 질문 대기는 제외하고 답변 접수 시 새 기한을 둬. D3의 실행 시간 기준 및 운영 정책은 팀 통합 때 조정할 부분이야.
- 실제 통합 테스트는 Redis 메시지, 별도 Celery 프로세스, 파일 공유, 사용자별 DB 저장, 응답 복원까지 다뤄. 실행 서버의 /openapi.json으로 이 폴더의 생성본을 검증할 수 있어.
- 이 브랜치에서 합칠 수 있는 단위는 서버와 워커의 연결이야. 최종 D3 전체 29개 API, 전체 이벤트·안전 조건, 검증된 병행 일정과 시간 보정, 실가전, 운영 인증·DB·배포는 이번 통합 결과에 포함되지 않아. 합성 단계의 완료는 실제 요리의 완료나 안전 판정을 뜻하지 않아.

### DB 가전 모델 선택과 사용자 등록

- `GET /v1/appliance-models?category=induction`으로 모델 목록을 조회한다. `category`는 생략할 수 있으며, 결과는 `items`에 `model_code`, `display_name`, `appliance_type`을 담는다.
- `POST /v1/user-appliances`에 `{"model_code":"BEF3WBQT","source":"catalog"}`와 새 UUID v4 `Idempotency-Key`를 보낸다. 신규 등록은 201, 이미 등록된 모델을 새 키로 요청하면 동일한 ID와 200을 반환한다. 같은 키로 동일 요청을 재전송하면 이전 응답을 반환한다.
- `GET /v1/user-appliances`의 `items`에 사용자 등록 가전과 모델 정보가 들어 있다. 신규 등록은 기기 연결 없이 `connection: "not_connected"`를 반환한다. `GET /v1/me`의 `appliance_ids`는 등록 ID 목록이며 첫 이용자는 빈 배열을 받는다. 목록 조회 실패는 전용 조회 API의 오류로 표시한다.
- 상세 계획의 `appliance_ids`에는 등록 응답의 `appliance_id`를 보낸다. 모델 코드와 등록 ID는 용도가 다르다. 화력 안내는 공식 가이드가 있는 모델에 제공된다.
