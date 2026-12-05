# Planning 1~3차 개발 결과

기준: 2026-12-05, main `6ad8321`. 담당: 안지성(Agent). 계산·구조화·근거 수집 엔진은 구현했고, **운영 READY 및 실제 가전 자동 세팅은 미검증**이다. Backend 상세 계약 연결은 후속 작업이다.

## 구현과 Graph

Planning은 최대 두 레시피의 인분·취향·도구·가전 조건을 검증하고 DAG와 참고/실행 가능 상태를 만든다. 공통 진입점은 `agent.planning.run_planning`, 상세 연동은 `agent.entrypoints.run_plan_detailed`다.

정상 경로: `load_context → resolve_recipes → customize_recipes → prepare_tools → adapt_appliances → build_cooking_plan → validate_plan`. 입력 오류는 blocked, 검수 부족은 limited로 분기한다. 3차는 resolve 뒤 structure_recipe, 가전 근거 부족 시 adapt 뒤 gather_evidence를 선택한다. Graph stream을 한 번 실행해 결과와 실제 노드 추적을 함께 얻는다.

- **1차:** Decimal 정수/소수/분수와 정성 수량 구분, 명시적 scale·취향 규칙, g↔kg/mL↔L만 계산한다. 자유 문장 숫자·기준 인분·밀도를 추정하지 않는다. 도구 사용·세척·안전 선행 참조, 결정적 위상 정렬, 자원 슬롯과 DAG 의존성을 만든다. 병행 안전 검수 없는 PASSIVE도 보수적으로 직렬화한다. Stage는 표시 묶음이며 전체 완료 장벽을 추가하지 않는다.
- **2차:** raw/정규화 사양 분리, DIRECT_MATCH/OFFICIAL_MAPPING 및 검수 변환 규칙 선택, Decimal 계산·설정 간격/범위 검증, 원본/계산/후보/최종 설정을 구분한다. 음식·상태·분량·예열·용기 조건과 정확한 모델의 검수 근거가 필요하다. Fixture는 final_setting=null이며 실제/Mock 기기 전송은 없다.
- **3차:** OpenAI strict JSON Schema + Pydantic, 원문 단계/재료/수치/인용 재검증을 구현했다. LLM 추출은 미검증이며 실행 병행·scale 검수로 승격하지 않는다. 저장된 공식 URL을 먼저 정규화해 Tavily Extract, 정보 부족 때만 Search한다. 공식 도메인은 lge.co.kr/lg.com/gscs-manual.lge.com, 제조사는 설정 파일로 추가한다. 정확한 모델·본문 인용·단위·범위·충돌을 검사하며 웹 후보도 final_setting=null이다.

호출 예산은 **단일 Agent invocation**당 LLM 3(레시피 batch 1/문서 batch 1/일시 오류 복구 최대 1 포함), Search 2(결과 최대 3), Extract 2, URL 제출 총 3, 60초다. SDK 재시도는 0이며 실패도 예산에 포함한다. 요청 내부 캐시만 있고 Worker Job 전체 예산은 미구현이다. 늦은 응답은 적용하지 않지만 원격 처리·청구 취소는 보장하지 않는다. Gemini는 인터페이스 교체 지점만 있고 실연동하지 않았다.

## 실제 검증과 테스트 시점

| 실행 시점 | 그 실행에서의 통과 | 증거(로컬, Git 제외) |
| --- | --- | --- |
| 1차 최종 재실행 | Agent 104 + Backend 20 = 124 | backend/.local/planning-phase1-recheck.xml |
| 2차 최종 | 기존 104 + 신규 가전 138 + Backend 20 = 262 | backend/.local/planning-phase2-tests.xml |
| 3차 최종 | 기존 Agent 242 + 신규 74 + Backend 20 = **336** | backend/.local/planning-phase3-tests.xml |

각 실행 실패/skip 0. 336은 3차에서 함께 재실행한 결과이며 과거 실행 건수를 합산한 값이 아니다. 이번 문서 정리에서 기능 테스트/API를 재실행하지 않았다. 신규 단위 테스트는 Mock Provider다. Python 3.12.13, 운영·Agent·개발 의존성 92개 호환 확인. Streamlit AppTest 및 localhost health/HTTP 200을 확인했으나 브라우저 육안 검사는 하지 않았다. 기존 CI는 Backend/Frontend 중심이며 Agent 316건을 실행하지 않는다.

**DB(2026-12-04 실측):** 메뉴/레시피 각각 1,675, 가전 76, 임베딩 1,751. 레시피 기준 인분 전부 NULL, imported 1,675/검수 0, 등록 기기 0. 1차 제목 검색 25건 모두 LIMITED. [DB 분석](planning-db-analysis.md).

**2차 가전:** induction 33/microwave 23/oven 13/hybrid 7; 정규화 COMPLETE 0/PARTIAL 76/FAILED 0. 원문 모드 35건, 표준 모드 인식 모델 22건(7종), 온도 4/출력 목록 30/설정 간격 0. 대표 모델 일치 59/불일치 17. 검수 사양·운영 규칙 0건. [모델별 원본 증거](../evidence/planning/phase2-db-validation.json).

**3차 실제 API:** 계정 모델 목록 확인 후 검증 프로세스에만 모델을 지정했다. 공개 DB 레시피 5건 strict/Pydantic 통과, 미검증 활용 가능 4/수치 근거 거부 1. 가전 3건(MLJ28ERN/MW22CAI/BEF3ABWLE) 저장 URL 우선, Search 각 1/Extract 2·2·1; 본문 5, finding 8 모두 인용·수치·모델 검증에서 거부. 매뉴얼 3건 Extract 실패, 운영 근거 채택 0. 전체 Graph 실연동 3건은 LLM 각 1/Search·Extract 0, 30.282/31.407/23.312초, READY 0/LIMITED 3/BLOCKED 0. 가전 근거 경로는 별도 실제 호출과 Mock Graph로 구분 검증했다.

최종 표본(5+3+3)은 LLM 11/Search 3/Extract 5, 입력 52,950/출력 13,396토큰. 초기 형식 진단 LLM 2회·이전 근거 시나리오 3회는 별도 개발 호출이다. 전체 DB 일괄 분석은 하지 않았다. 공개 재료·단계·출처만 전달했고 사용자/인증/DB 접속 컨텍스트는 제외했다. 초기 자동 승인 거부 후 공공데이터 출처와 명시적 실연동 지시를 확인해 승인받았다. [요청별 API 증거](../evidence/planning/phase3-api-validation.json), [실제/합성 6개 예시](../evidence/planning/examples/).

## 실행과 환경

backend에서 Python 3.12 가상환경을 사용한다.

```powershell
uv pip install --python .venv/Scripts/python.exe -r requirements.txt -r requirements-dev.txt
# 계정에서 사용 가능한 strict 출력 지원 모델 ID를 프로세스에 설정한다.
$env:PLANNING_LLM_MODEL = '<확인한 모델 ID>'
.venv/Scripts/python.exe -m streamlit run playground/main.py --server.address 127.0.0.1
```

필수 이름: OPENAI_API_KEY, TAVILY_API_KEY, PLANNING_LLM_MODEL, DATABASE_URL 또는 DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD. 키는 서버 환경 또는 개발 backend/.env에서 읽는다. 모델 기본값은 없다. 문서 정리 당시 키·개별 DB 항목은 .env에 있고 모델은 .env/프로세스 모두 미설정이다. `.env`는 수정하지 않았다. Live 외부 분석은 checkbox와 실행 버튼에서만 수행한다. Fixture와 개발용 catalog 선택은 사용자 등록 기기가 아니다.

## 운영 제한과 후속 작업

현재 `run_plan`은 C0에 상태/DAG를 손실 변환하지 않고 PlanningContractNotSupported로 차단한다. 운영 기본값은 app.services.fixture_agent이며 Docker는 Agent를 포함하지 않는다. 상세 저장·조회/소유권·레시피 허용·ID 매핑·DAG 실행·Job 예산·배포를 함께 연결해야 한다. [Backend 최종 명세](../contracts/planning-backend-integration.md).

운영 검증에는 기준 인분/scale·도구·안전 참조가 있는 검수 레시피, 정확한 모델별 모드/범위/간격·공식 매뉴얼, 식품/중량/상태/예열/용기별 검수 규칙, 사용자 등록 가전과 실제 조리 시험이 필요하다. LLM/웹/사용자 승인은 운영 verification을 대신하지 않는다. Cooking·이미지 관찰·실가전/Mock 전송·조리 중 일정 재계산은 미구현이다.

## 병합·원본 이력

| PR | Squash main 커밋 | 병합 후 CI |
| --- | --- | --- |
| #30 | 443e70c | 47323343704 성공 |
| #31 | dccb878 | 47327053077 성공 |
| #32 | 6ad8321 | 47370512108 성공(ECR 포함) |

원본 보고서는 [6ad8321의 docs](https://github.com/lg-ax-practial-project/one-shot-one-cook/tree/6ad83218caf3ebf3de4227ad5cff309d7b26f6da/docs)의 planning-phase1/2/3-report.md다. `git show 6ad8321:docs/planning-phase3-report.md` 등으로 복원 가능하다. 이전 계약 제안의 유효 요구사항은 최종 명세에 통합했으며 planning-1.0 제안은 구현된 planning-3.0으로 대체한다.
