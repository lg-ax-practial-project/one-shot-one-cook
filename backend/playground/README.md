# Agent Playground 실행

Backend API/Worker와 별도로 사용하는 로컬 개발 화면이다. 운영 서버 연결·인증 설정을 변경하지 않는다.

저장소의 `backend` 폴더에서 PowerShell로 실행한다. 기존 `.venv`가 없다면 먼저 `uv venv .venv`로 만든다.

```powershell
uv pip install --python .venv/Scripts/python.exe -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe playground/launch.py --check
.\.venv\Scripts\python.exe playground/launch.py --port 18509 --vision-model gpt-6.1-terra
```

마지막 모델은 D-014 기준 모델(Recognition Vision·Planning LLM·Cooking Vision·Cooking Dialogue 공통)이다. 코드 기본값이 아니다. 호출이 실패해도 다른 모델로 바꾸지 않는다. 계정에서 확인한 다른 모델은 `--vision-model`로 지정하거나 `backend/.env`의 `RECOGNITION_VISION_MODEL`로 설정한다. 둘 다 없으면 UI가 빈 모델 입력과 안내를 표시한다. 참고 영상 모델은 별도 `--video-model` 또는 `REFERENCE_VIDEO_MODEL`이며 지정하지 않아도 메뉴 추천·Planning을 사용할 수 있다.

- 필요한 DB 변수: `DATABASE_URL` **또는** `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`(+ `DB_SSLMODE`). `DATABASE_URL`이 비어 있으면 Playground가 개별 변수로 접속 정보를 만들어 재료 추천·텍스트 인식·가전 조회·조리 계획이 모두 같은 DB에 같은 SSL 모드로 연결한다(프로세스 메모리에서만, `.env`는 바꾸지 않음). 실제 접근 정보는 출력하거나 커밋하지 않는다.
- **AWS RDS(12/16~)**: 로컬 PC는 AWS SSM 포트 포워딩으로 접속한다. 팀이 공유한 터널 스크립트(`rds-tunnel.bat`, 저장소 밖에 둔다)를 먼저 실행하고 창을 열어 둔다. 터널에는 해당 AWS 계정의 SSM 세션 시작 권한(포트 포워딩)이 필요하다. `.env` 예: `DB_HOST=localhost`, `DB_PORT=25432`, `DB_NAME=oneshotcook`, `DB_USER=<본인 계정>`, `DB_PASSWORD=<본인 비밀번호>`, `DB_SSLMODE=require`. 확인: PowerShell `Test-NetConnection -ComputerName localhost -Port 25432`가 `True`(TCP만 확인, 인증은 별도). `require`는 암호화를 요구하지만 서버 신원 검증을 보장하지 않는다(localhost 터널이라 `verify-full`은 호스트명이 맞지 않을 수 있음). RDS 계정은 쓰기 권한이 있으므로 Playground 밖에서 쓰기 SQL을 실행하지 않는다. 역할 라벨은 RDS에 적재하지 않는다.
- 실제 재료 사진: `OPENAI_API_KEY`, Provider `openai`, 확인한 Vision 모델 ID. 재료 텍스트 벡터 검색: `OPENAI_API_KEY` 및 기존 `text-embedding-3-large`/1536차원 카탈로그.
- 외부 Planning 근거 분석을 선택할 때만 기존 `PLANNING_LLM_MODEL`, `TAVILY_API_KEY` 등이 추가로 필요하다.
- `APP_ENV`는 local/development/dev/test만 허용한다. 개발 토큰 두 개가 없으면 **자식 개발 프로세스에만** 서로 다른 임의 값을 넣는다. 기존 값은 보존하고 `.env`를 쓰지 않는다. Backend 인증·API 실행에는 이 토큰을 전달하지 않는다.
- launcher는 `.local/planning-deps` **정확한 경로만** 자식 PYTHONPATH에서 제외한다. 해당 폴더나 다른 경로는 삭제하지 않는다. 임시 의존성 폴더는 필요하지 않다. 패키지는 위 선언 파일로 `.venv`에 설치한다.
- 이미 잘못된 드라이버를 읽은 Streamlit 프로세스는 종료 후 새로 실행한다. 브라우저 새로고침만으로 Python 네이티브 드라이버가 교체되지는 않는다.
- `--check`는 의존성·드라이버 구현·개발 설정만 점검한다. DB/외부 API 접속 성공을 뜻하지 않는다. `uv pip check --python .venv/Scripts/python.exe`로 의존성 호환성을 별도 확인할 수 있다.

브라우저: [로컬 Playground](http://127.0.0.1:18509). `LIMITED`/`BLOCKED`는 정상 제한 결과이며 조리 시작을 허용하지 않는다. [오류 분석과 실제 검증](../../docs/agent/catalog-unavailable-fix-report.md).

## 사용자 중심 테스트 (STEP 4)

- **사이드바 테스트 사용자**: A 인덕션(BEF3WBQT) · B 광파오븐(MLJ39KR) · C 둘 다 · D 등록 가전 없음. 로컬 fixture이며 DB·운영 계정이 아니다. 선택한 사용자의 보유 가전이 Planning 입력에 자동 적용된다(Backend `detailed_planning.run`처럼 `catalog:<모델>`). 사용자를 바꾸면 그 사용자의 입력·인식·계획·조리 상태를 지운다. 실행 기록은 남기되 선택한 사용자 것만 보인다.
- **탭**: 메뉴 인식(실제 호출, 버튼을 누를 때만) · 조리 계획(사용자 모드 기본, 재생 선택 가능) · 개발자 도구(fixture/live) · Cooking.
- **조리 계획 탭 실행 모드** (STEP 5-B B10):
  - `사용자 모드`(기본): 레시피 DB 제목 검색(읽기 전용) → 실제 Planning 그래프 + 실제 모델(`PLANNING_LLM_MODEL=gpt-6.1-terra`, Backend 상세 계획과 같은 예산: 모델 호출 최대 2회, 모델 응답은 시간 제한 없이 기다림·v3 TASK 5). 화면 로딩·사용자·인분·탭 변경으로는 호출하지 않고 "조리 계획 만들기" 버튼을 누를 때만 호출한다. DB에 접속하지 못하면 오류를 표시하고 재생으로 바꾸지 않는다.
  - `정확 매칭 재생`: 같은 모델 요청의 저장 응답만 쓴다(기본 기록 `step5-live-after-20261214.jsonl`, 카레·가라아게). 없으면 REPLAY_MISS로 끝나며 loose나 실제 호출로 넘어가지 않는다.
  - `느슨한 재생`: 개발자 디버깅용. 프롬프트가 바뀐 과거 응답(`final-20261211.jsonl` 등)을 레시피 기준으로 맞춘다. 검증 결과가 아니다.
  - 재생 모드의 메뉴는 평가용 스냅샷(2026-12-10)이며 사용자 메뉴 범위가 아니다. fixture는 개발자 도구 탭에 있다.
  - 결과 위에 실행 모드·코드 SHA(미커밋 변경 여부)·레시피·모델·실제 호출 수·응답 시간을 표시하고, 출처·재생 기록·매칭은 "실행 정보 (개발자)"에 둔다.
- **인덕션 단계 선택** (STEP 5-B B12, 12/15 승인 A안): 등록한 인덕션(`BEF3WBQT`)으로 하는 작업 중 공식 매뉴얼의 요리 종류별 참고 범위가 하나인 작업에만 "인덕션 단계 선택"이 나온다. 기본값은 "선택 안 함"이고 범위 밖 값은 고를 수 없다(Agent 코드도 다시 검증). "선택한 단계로 계획 다시 만들기"를 누르면 계획을 다시 만들며, 사용자 모드에서는 실제 모델 호출이다. 고른 단계는 사용자 선택값(제조사 권장값 아님)이고, Cooking 탭에서 승인한 뒤에만 단계 설정값이 Mock으로 전달된다. 다른 단계를 고르면 새 설정이라 다시 승인해야 한다. 앱 화면 연결과 Backend가 `context.registered_appliances`·`context.induction_levels`를 보내는 것은 STEP 6 항목이다.
- **메뉴 인식 탭**: 메뉴명·자연어·사진·영상 → 후보 → 레시피 선택 → 인분·취향 → 실제 Planning. Cooking 탭에서 "메뉴 인식 탭 계획"을 고르면 그 계획으로 조리를 시작한다.
- **Cooking 탭**: 입력에서 "선택 사용자 조리 계획"을 고르면 조리 계획 탭 결과로 시작한다(Backend와 같은 `context_for`). 가전 설정 전송은 항상 Mock이다. 완료 화면은 DB에 저장하지 않은 테스트 결과다.
- **ThinQ**: 실제 API를 쓰지 않는다(상태 조회·설정 전송 모두 Mock).

### 모델 스모크 (실제 유료 호출 · 사용자 PC에서 직접 실행)

자동 rerun으로 호출하지 않는다. 명령마다 최대 호출 수가 정해져 있다.

```powershell
# Recognition Vision 1회 (사진은 backend 아래 경로만 허용, 예시 경로에 직접 둔다)
.\.venv\Scripts\python.exe -m agent.recognition.cli --image playground\samples\recognition\curry.jpg --provider openai --model gpt-6.1-terra --output .local\smoke-recognition.json
# Planning LLM 최대 1회 (카레 D01, 실패해도 재시도·다른 모델 없음)
$env:PLANNING_LLM_MODEL = "gpt-6.1-terra"
.\.venv\Scripts\python.exe -m agent.planning.evaluation.runner --mode live --select D01 --max-calls 1 --record .local\smoke-planning.jsonl --out .local\smoke-planning.json
# Cooking Vision 1회 (TEST_FIXTURE 체크 지점 fixture-prep-a:wait 기준)
.\.venv\Scripts\python.exe -m agent.cooking.check_cli --image playground\samples\cooking_checks\pan.jpg --provider openai --model gpt-6.1-terra --output .local\smoke-cooking.json
```
