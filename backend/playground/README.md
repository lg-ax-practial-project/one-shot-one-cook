# Agent Playground 실행

Backend API/Worker와 별도로 사용하는 로컬 개발 화면이다. 운영 서버 연결·인증 설정을 변경하지 않는다.

저장소의 `backend` 폴더에서 PowerShell로 실행한다. 기존 `.venv`가 없다면 먼저 `uv venv .venv`로 만든다.

```powershell
uv pip install --python .venv/Scripts/python.exe -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe playground/launch.py --check
.\.venv\Scripts\python.exe playground/launch.py --port 18509 --vision-model gemini-3.5-flash-lite
```

마지막 모델은 2026-12-07 실제 사진 요청으로 확인한 실행 예시다. 코드 기본값이 아니다. 계정에서 확인한 다른 모델은 `--vision-model`로 지정하거나 `backend/.env`의 `RECOGNITION_VISION_MODEL`로 설정한다. 둘 다 없으면 UI가 빈 모델 입력과 안내를 표시한다. 참고 영상 모델은 별도 `--video-model` 또는 `REFERENCE_VIDEO_MODEL`이며 지정하지 않아도 메뉴 추천·Planning을 사용할 수 있다.

- 필요한 DB 변수: `DATABASE_URL` **또는** `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`. 개별 변수 경로는 DATABASE_URL 없이 지원한다. 실제 접근 정보는 출력하거나 커밋하지 않는다.
- 실제 재료 사진: `GEMINI_API_KEY`, Provider `gemini`, 확인한 Vision 모델 ID. 재료 텍스트 벡터 검색: `OPENAI_API_KEY` 및 기존 `text-embedding-3-large`/1536차원 카탈로그.
- 외부 Planning 근거 분석을 선택할 때만 기존 `PLANNING_LLM_MODEL`, `TAVILY_API_KEY` 등이 추가로 필요하다.
- `APP_ENV`는 local/development/dev/test만 허용한다. 개발 토큰 두 개가 없으면 **자식 개발 프로세스에만** 서로 다른 임의 값을 넣는다. 기존 값은 보존하고 `.env`를 쓰지 않는다. Backend 인증·API 실행에는 이 토큰을 전달하지 않는다.
- launcher는 `.local/planning-deps` **정확한 경로만** 자식 PYTHONPATH에서 제외한다. 해당 폴더나 다른 경로는 삭제하지 않는다. 임시 의존성 폴더는 필요하지 않다. 패키지는 위 선언 파일로 `.venv`에 설치한다.
- 이미 잘못된 드라이버를 읽은 Streamlit 프로세스는 종료 후 새로 실행한다. 브라우저 새로고침만으로 Python 네이티브 드라이버가 교체되지는 않는다.
- `--check`는 의존성·드라이버 구현·개발 설정만 점검한다. DB/외부 API 접속 성공을 뜻하지 않는다. `uv pip check --python .venv/Scripts/python.exe`로 의존성 호환성을 별도 확인할 수 있다.

브라우저: [로컬 Playground](http://127.0.0.1:18509). `LIMITED`/`BLOCKED`는 정상 제한 결과이며 조리 시작을 허용하지 않는다. [오류 분석과 실제 검증](../../docs/agent/catalog-unavailable-fix-report.md).
