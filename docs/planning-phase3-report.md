# Planning 3차 LLM 구조화 및 웹 근거 개발 결과

기준일: 2026-12-05 (Asia/Seoul). 작업 브랜치 `feat/agent-planning-3`, 기준 main `dccb8781ac076f66bf9c016728111a14c1469653`. **구조화·검색/추출·근거 검증·기존 엔진 연결을 구현하고 실제 API를 확인했다. 실제 운영 조리 READY는 검증하지 못했으며 자동 실행 차단을 유지한다.** 이 보고서는 PR 제출 기준이며 실제 병합·후속 CI/CD는 최종 응답에 별도 기록한다.

## 1. 구현 범위와 파일

- `planning/runtime.py`: 단일 요청 예산·캐시·통계·제한된 재시도와 deadline. 복수 레시피/문서에 같은 예산 사용.
- `planning/llm/{provider,prompts,recipe_parser}.py`: OpenAI strict JSON Schema, Pydantic 재검증, 원본/수치/단계/참조 검증, 기존 PlanningFacts와 SettingValues 재사용.
- `planning/evidence/{search,extractor,validator,schemas}.py`, `domains.json`: 저장 공식 URL 우선, Search/Extract SDK, 모델/인용/단위/범위/충돌 검사, 후보 사양/규칙과 계산 미리보기.
- `planning/enrichment.py`: 구조화·누락 판정·근거 수집 분기. `graph/state/schemas/nodes/repository/__init__`와 `agent/entrypoints.py`에 내부 상세 계약 및 연결 추가.
- `playground/phase3_panel.py`, `app.py`: DB 레시피 선택, 개발 원문 입력, 분석·원문 근거·검색·누락·API 통계 표시. 기존 가전 패널/인분/도구/DAG/Stage 유지.
- `requirements-agent.txt`: openai 3.63.0, tavily-python 0.8.5 추가. 운영 requirements 변경 없음.
- `scripts/check_planning_phase3.py`: 최대 5개 레시피, 3개 가전 근거, 3개 전체 Planning 실연동을 단계별 실행하는 스크립트. 전체 DB 일괄 분석 없음.
- 신규 `test_phase3.py`, `test_phase3_playground.py`, [최종 Backend 명세](planning-backend-integration.md), 입력/출력 JSON Schema, 실측 JSON과 6개 예시.

기존 Backend 공통 스키마·Job·Session·Worker·Fixture, 인증/체험자 토큰/사진/권한, 운영 Agent 선택, Docker/Compose/CI/CD를 수정하지 않았다. 기존 1·2차 테스트 파일과 계산 알고리즘을 보존했다. 기존 미추적 `docs/agent/`, `docs/planning-db-analysis.md`도 수정/커밋하지 않는다.

## 2. 실제 Graph와 안전 경계

기존 7개 핵심 노드를 유지한다. 검수 데이터가 충분하면 기존 customize→tools→appliances→DAG→validate 경로로 진행하며 외부 호출을 하지 않는다. 검수 데이터가 없고 원본이 있으면 structure_recipe를 실행해 검증한 미검증 데이터만 기존 엔진에 전달한다. 활용 불가/API 실패는 limited로 분기한다.

가전 근거가 부족하고 선택 사양이 있는 경우 adapt_appliances 뒤 gather_evidence로 분기한다. 저장 URL 추출, 필요 시 검색, 문서 batch 구조화/검증을 한 번의 유한 흐름으로 실행한다. 웹 후보를 얻어도 검수 저장소/DB를 갱신하거나 운영 검증 상태를 바꾸지 않는다. Graph는 stream updates 한 번으로 결과와 추적을 함께 확보한다.

원문 단계의 수와 seq/ID/instruction을 검증하여 삭제·요약·재작성하지 않는다. LLM의 PASSIVE/병행/수량 검수 플래그를 실행 근거로 쓰지 않고 ACTIVE·보수적인 선행 관계로 만든다. scale 제안은 계산 미리보기이며 실제 검수 scale로 채택하지 않는다. 원본의 정성·불명확 수량과 미확인 인분을 유지한다. 원본에 없는 수치와 잘못된 재료·도구·단계 참조는 거부한다.

LLM과 웹의 출처/확신/사용자 승인으로 verification을 true로 바꾸지 않는다. 원문 수치의 단위 환산은 Python에서 확인하며 밀도·개수 기반 환산을 추정하지 않는다. 실패한 구조화에서도 확보된 DB 원본 재료는 reference_only 표로 표시한다.

## 3. OpenAI Provider 및 모델

사용자 보완 28.1을 우선해 기본 Provider는 OpenAI다. 계정의 모델 목록을 실제 확인했고 `gpt-4.1-mini-2025-04-14`로 실연동했다. 초기 PLANNING_LLM_MODEL은 없었으며 검증 프로세스에만 환경변수로 지정했다. **코드의 모델 기본값은 없고 `.env`는 수정하지 않았다.** 설정이 없으면 실제 호출 없이 제한 결과를 반환한다.

JSON Schema strict=true와 Pydantic 재검증을 모두 사용한다. 모든 object의 추가 속성을 금지하고, LLM 출력에서 동적 자원/규칙 map은 비워 Python이 관리한다. nullable·숫자 문자열·분수 표기를 명확히 구분한다. SDK max_retries=0이다. Gemini 구현/실연동은 수행하지 않았으며 StructuredProvider 교체 인터페이스만 제공한다.

실제 첫 두 개발 진단에서는 API strict 응답은 받았지만 분수 문자열 등 Pydantic 형식 오류가 있어 제한했다. 숫자 스키마와 부분 조리 조건 표현을 보완했다. 이후 5개 표본 모두 Pydantic 형식 검증을 통과했다. batch source pointer는 동일 원본/동일 index를 확인해 정규화했으며 이미 받은 응답을 재검증해 불필요한 추가 API 호출을 하지 않았다. 수치/단계 검증을 완화한 것은 아니다.

## 4. Tavily와 보완 지시 28.2

1. appliance_specs.source의 src_manual_*, manual_power, model_url, src_homepage, homepage에서 문자열에 섞인 URL을 분리한다.
2. 허용된 저장 URL을 Search 없이 먼저 Extract한다. 알려진 공식 HTTP 참조는 HTTPS로 정규화하고 원문 URL을 따로 보존한다. fragment 중복을 제거한다.
3. 요청 문서 한도 안에서 매뉴얼·제품 URL을 먼저 다루고 본문/필요 정보가 부족할 때만 Search한다. 검색어에는 정확한 모델을 인용하고 적용 가능한 음식/모드/상태/분량 맥락만 사용한다. 공식 도메인이어도 모델 관련성이 없는 결과는 제외한다.
4. Search 최대 3개 결과에서 필요한 URL만 Extract한다. 도메인 점수나 Search 요약을 수치 근거로 쓰지 않는다. 본문과 인용·단위·정확한 모델/범위가 필요하다.

기본 허용 도메인은 lge.co.kr, lg.com, gscs-manual.lge.com이며 식품 제조사는 domains.json으로 추가한다. userinfo·비HTTPS·비공식/유사 도메인·임의 port·인증 query·로컬/사설 IP와 DNS 결과를 차단한다. 외부 문서의 명령/코드/URL/공식은 실행하지 않는다.

대표 모델이 다른 17건에 대한 자동 동등 모델 승인은 없다. 문서 모델 불일치 또는 해당 요청 모델의 인용 범위가 입증되지 않으면 근거 후보로만 남긴다. 문서가 접근됐다는 사실과 모드·음식·상태·분량·예열·용기 적용 가능성은 별개다. 여러 문서의 충돌도 표시하며 DB 값을 덮어쓰지 않는다.

## 5. 기존 계산 엔진 연결

기존 인분·계량·도구·DAG·자원 슬롯·Stage와 가전 DIRECT_MATCH/OFFICIAL_MAPPING/변환/설정 단위 검증을 재사용했다. 웹 사양은 DB 값/후보/출처를 분리하고 요청 내부 후보 복사본만 보완한다. 문서에서 명시한 공식이나 정확한 대응표의 후보만 기존 calculate_rule/apply_intervals에 전달한다. 표를 새 환산식으로 일반화하지 않는다.

웹 규칙은 source.kind=retrieved와 verification=false를 강제하며 운영 규칙 저장소에 쓰지 않는다. Python 계산 미리보기가 성공해도 final_setting=null이다. 실제 final_setting/전체 READY는 기존 검수 게이트를 모두 충족해야 한다. 실제 규칙/레시피 부족을 해결했다고 주장하지 않는다.

## 6. 호출 한도·오류·캐시

요청당 기본/상한은 레시피 batch 1회, 문서 batch 1회, 전체 LLM 3회(일시 오류 복구 최대 1회 포함), Search 2회(회당 결과 3개), Extract 2회, URL 제출 총 3개, 60초다. 복수 레시피에서도 공유한다. 키/모델 미설정·인증/한도·형식·본문 부재·시간 초과를 구분하며 API 일부 실패는 기존 원본을 참고 결과로 유지한다.

OpenAI SDK/HTTP 전송의 자동 재시도는 0이다. 실제 Provider 호출 시도와 재시도, 알려진 토큰 사용량, model·전체/노드 시간·실패/분기를 집계한다. 토큰 사용량을 모르는 실패는 token_usage_complete=false다. deadline을 넘긴 원격 응답은 계획에 적용하지 않는다. 이미 전송한 원격 요청의 처리·청구 취소를 보장하는 것은 아니다.

요청 내부에 content/version/model/prompt/schema/query/URL 해시와 문서 본문 캐시를 사용한다. UI 재렌더링은 실행하지 않는다. Worker delivery/Job 전체의 예산은 아직 Backend에 없으므로 재시도별 잔여 예산 예약/누적이 필요하다. [연동 명세](planning-backend-integration.md)에 구체적으로 요청했다.

## 7. 실제 API 및 DB 검증

[실측 요약 JSON](planning-phase3-api-validation.json)에 요청별 횟수·토큰·시간·분기·제한을 기록했다. 환경/키/인증·사용자 데이터는 포함하지 않았다. 원본은 식품안전나라/농정원 공개 카탈로그에서 소수만 선택했다.

### 레시피 5건

| ID | 유형 | strict/Pydantic | 활용 가능 여부 |
| --- | --- | --- | --- |
| MF-8-v1 | 카레라이스 | 통과 | 미검증 참고 계획 가능 |
| FS-1002-v1 | 오븐 원문 표본 | 통과 | 미검증 참고 계획 가능 |
| FS-1013-v1 | 오븐·수치 표본 | 통과 | 수치 근거 부족으로 제한 |
| FS-1001-v1 | 정성 계량 표본 | 통과 | 미검증 참고 계획 가능 |
| FS-1065-v1 | 누락/도구·작업 표본 | 통과 | 미검증 참고 계획 가능 |

5건 모두 모델 응답을 실제 받았고 Pydantic 형식은 통과했다. 활용 4건도 검수 완료가 아니다. 포인터 정규화 후 원본과 재검증한 결과이며 추가 API 호출을 하지 않았다. 원문에 없는 수치를 거부한 사례도 그대로 남겼다.

### 가전 근거 3건

| 모델 | 저장 URL 우선 Extract | Search | Extract 호출 | 본문 | 채택 가능한 운영 설정 |
| --- | --- | ---: | ---: | ---: | --- |
| MLJ28ERN | 매뉴얼+제품 URL | 1 | 2 | 2 | 없음 |
| MW22CAI | 매뉴얼+제품 URL | 1 | 2 | 2 | 없음 |
| BEF3ABWLE | 매뉴얼+제품 URL | 1 | 1 | 1 | 없음 |

gscs 매뉴얼 본문은 이번 Tavily 호출에서 3건 모두 실패했고 제품/지원 페이지 본문은 5건 확보했다. 문서 구조화는 3건 모두 실제 호출했다. 제안된 8개 finding은 원문 인용/수치/모델 일치 검증에서 모두 거부되어 검증된 조리 근거로 채택한 것은 0건이다. Search/Extract 성공을 실제 조리 조건 검증 성공으로 보고하지 않는다.

개발 초기에 일반 공식 지원 페이지가 검색되는 문제를 확인해 정확한 모델 인용과 URL 관련성 필터를 보완하고 같은 3개 표본으로 재검증했다. 이전 3개 개발 시나리오는 최종 표본 통계와 구분한다.

### 전체 Planning 실연동 3건

| 레시피 / 카탈로그 모델 | LLM / Search / Extract | 시간 | 상태 |
| --- | --- | ---: | --- |
| MF-8-v1 / MW22CAI | 1 / 0 / 0 | 30.282초 | LIMITED: 추출 근거 부족 |
| FS-3270-v1 / MLJ28ERN | 1 / 0 / 0 | 31.407초 | LIMITED: 추출 근거 부족 |
| FS-1065-v1 / BEF3ABWLE | 1 / 0 / 0 | 23.312초 | LIMITED: 미검증 구조화·인분/조리 조건 부족 |

마지막 사례는 structure_recipe→customize→prepare_tools→adapt_appliances→DAG→validate를 실제 실행했다. 앞의 두 사례는 분석을 보존하고 참고 경로로 제한했다. 필요한 가전 조건이 확정되지 않았으므로 전체 Planning에서 불필요한 검색을 강제로 실행하지 않았다. 가전 근거 실제 호출은 별도 3건으로 검증했고 전체 Graph의 근거 분기는 Mock 통합 테스트로 검증했다.

실제 전체 계획 분포는 READY 0 / LIMITED 3 / BLOCKED 0이다. 잘못된 입력 BLOCKED 및 정상 Fixture 계산은 별도 합성 예시다. 실제 운영 READY/장치 실행 성공 사례는 없다.

최종 선정 표본(5+3+3)의 LLM 호출은 11회, Search 3회, Extract 5회이며 보고된 토큰은 입력 52,950 / 출력 13,396이다. 별도로 초기 스키마 진단 LLM 2회와 이전 근거 시나리오 3회를 실행했다. 모델 목록 조회는 생성 호출과 별도다. 전체 DB 1,675건 일괄 분석은 하지 않았다.

최초 자동 승인 검토는 DB 레시피 외부 전달 범위를 이유로 거부했다. 외부 전송 없이 공공데이터 출처와 지시서 22.1/보완 28.1의 명시적 실연동 범위를 확인한 뒤 공개 재료·단계·출처만 전달하는 호출이 허용되었다. 인증/사용자/DB 접속 컨텍스트는 전송하지 않았다.

## 8. 테스트 결과

Python 3.12.13의 기존 `.venv`에서:

| 테스트 | 통과 | 실패/skip |
| --- | ---: | ---: |
| 기존 Planning 1차 | 104 | 0 |
| 기존 가전 2차 | 138 | 0 |
| 신규 3차 구조화·웹·예산·보안·Graph | 70 | 0 |
| 신규 3차 Streamlit | 4 | 0 |
| Backend 계약+체험자 토큰 | 20 | 0 |
| 합계 | **336** | **0** |

증거는 `.local/planning-phase3-tests.xml`이다. 기존 262건을 삭제/완화하지 않았다. 신규 단위 테스트는 Mock Provider로 외부 API 없이 실행한다. 원문 단계·수치·단위·모델·프롬프트 인젝션·URL/DNS·예산·중복·실제 deadline·사양 충돌·웹 규칙 계산·C0 차단과 UI 재렌더링을 검사한다. 테스트 중 타임아웃 표본을 호출 사전 제한보다 짧게 설정한 오류를 수정한 후 최종 통과했다.

운영·Agent·개발 requirements를 함께 설치해 92개 패키지의 호환성을 확인했다. 원격 CI는 기존 Backend/Frontend 중심이므로 신규 Agent 테스트를 실행한다고 주장하지 않는다. Docker/CI 수정은 이번 제외 범위다.

확장 Playground를 127.0.0.1:18503에 기동하여 health=ok와 페이지 HTTP 200을 확인한 뒤 종료했다. 브라우저 육안 검사는 수행하지 않았으며 화면 동작은 기존/신규 AppTest로 검증했다.

## 9. 실행 및 확인

```powershell
cd 'C:\Users\AnJiseong\Documents\AJS\Project\LGAX5팀_실전프젝\one-shot-one-cook\backend'
uv pip install --python .venv/Scripts/python.exe -r requirements.txt -r requirements-dev.txt
$env:PLANNING_LLM_MODEL = 'gpt-4.1-mini-2025-04-14' # 이번 계정에서 확인한 모델, 기본값 아님
.venv/Scripts/python.exe -m streamlit run playground/app.py --server.address 127.0.0.1
```

실제 모델 접근 권한은 계정마다 다르므로 운영 설정 전 다시 확인한다. 키는 기존 서버 환경 또는 개발 `.env`에서 읽으며 파일을 덮어쓰지 않는다. 실연동 재현은 다음 중 필요한 단계만 실행한다. 각 단계는 비용이 발생하므로 모든 레시피 일괄 실행용으로 사용하지 않는다.

```powershell
.venv/Scripts/python.exe scripts/check_planning_phase3.py recipes --model $env:PLANNING_LLM_MODEL
.venv/Scripts/python.exe scripts/check_planning_phase3.py evidence --model $env:PLANNING_LLM_MODEL
.venv/Scripts/python.exe scripts/check_planning_phase3.py graph --model $env:PLANNING_LLM_MODEL
.venv/Scripts/python.exe -m pytest -q agent/tests
```

Live Planning에서 외부 분석 checkbox를 선택하고 실행한다. Fixture에서는 자동 외부 분석을 꺼 두었다. 개발 원문 버튼도 live에서만 실행한다. Menu Recognition/Cooking 탭의 Fixture/미연결 안내는 유지했다. 원본/구조화·추론·누락·공식 URL/Search/Extract·검증 후보·계산·API 통계와 실제 노드 흐름을 표시한다.

## 10. 최종 연동 명세와 남은 제한

[planning-backend-integration.md](planning-backend-integration.md)에 현재 C0, 구현된 입력/출력, 서버 옵션, 상태별 Job/Session 처리, ID/DAG/자원 보존, 소유 접근 제어, Worker 전체 예산 및 파일별 수정 요청과 Frontend 활용을 작성했다. 실제 생성한 6개 JSON 예시는 planning-phase3-examples에 있으며 모두 출처와 실제/Fixture를 표시했다.

남은 핵심 데이터는 실제 검수 레시피, 기준 인분/scale·도구·안전/분량 참조, 정확한 모드별 사양·설정 간격·식품/예열/용기 조건, 원문 접근 가능한 공식 매뉴얼, 검수된 조리 변환 규칙이다. 2차의 76개 부분 정규화/17개 대표 모델 차이/실제 규칙 0건과 등록 기기 0건을 해소했다고 주장하지 않는다.

LLM은 형식상 맞는 응답에서도 잘못된 인용·추론 수치를 만들 수 있고, 일부 공식 매뉴얼은 JS/본문 접근 문제로 추출되지 않았다. 이런 경우를 참고·후보/거부 상태로 보존한다. 원문/추출 범위가 길어 출력/본문 한도를 넘으면 자동 축약을 신뢰하지 않고 제한한다.

Backend 상세 저장·세대·DAG 실행/소유 가전·Job 예산·배포 의존성 연결과 실제 조리 시험은 후속 작업이다. `PlanningContractNotSupported`와 기존 운영 Fixture를 유지했다. Cooking/이미지/공유 링크/영상 인식, ThinQ 조회·실제/Mock 전송·원격 시작·조리 중 일정 재계산은 구현하지 않았다.

## 11. 공식 기술 참고

구조화 출력과 오류/재검증은 [OpenAI 공식 문서](https://developers.openai.com/api/docs/guides/structured-outputs), SDK Search/Extract 인자·timeout은 [Tavily Python 공식 참조](https://docs.tavily.com/sdk/python/reference) 및 설치된 소스로 확인했다. API 성공·LLM 문서 구조화·수치 근거 채택·실제 조리 적합성을 구분해 검증했다.
