# Planning 1차 GitHub 반영 및 2차 가전 설정 엔진 개발 결과

작성일: 2026-12-04 (Asia/Seoul). **가전 매핑·계산·검증 엔진과 Playground 확장을 구현하고 테스트했다. 실제 검증된 조리 변환 규칙은 0건이므로 운영 자동 세팅 검증은 미완료다.** 수학 검증 성공을 실제 조리 검증으로 보고하지 않는다. 이 보고서는 2차 PR 제출 시점의 구현·검증 기록이며 최종 PR 병합과 후속 CI/CD 결과는 작업 최종 응답에 기록한다.

## 1. Planning 1차 GitHub 반영

| 항목 | 실제 확인 결과 |
| --- | --- |
| 1차 개발 commit | `ee13febb64653e2f7fcc4093c64f33c23caa05a0` |
| 1차 PR | [#30: Planning Graph Phase 1 and Streamlit Playground](https://github.com/lg-ax-practial-project/one-shot-one-cook/pull/30) |
| 실제 병합 | MERGED, 2026-12-04 20:14:04 KST |
| 병합 주체 | `app/one-shot-one-cook-automation`, 기존 GitHub App |
| 병합 방식/commit | Squash, `443e70c25dcff23e3ced55c1447d8f89cd800cc4` |
| PR 필수 검사 | repository-check, backend-test, frontend-test, ci-pass 통과 |
| 후속 main CI | [47323343704](https://github.com/lg-ax-practial-project/one-shot-one-cook/actions/runs/47323343704), 전체 success, ECR push success |
| 2차 작업 브랜치 | 실제 1차 병합 후 최신 main에서 생성한 `feat/agent-planning-2` |

main을 직접 push하거나 강제 push하지 않았다. 기존 main Ruleset의 PR/Squash/필수 ci-pass 및 GitHub App 자동 머지를 사용했고 원격 1차 브랜치 자동 삭제를 확인했다. CI/CD 정책은 변경하지 않았다. main 후속 결과는 기존 이미지 빌드·테스트·ECR push 성공을 뜻하며 실제 가전 제어 검증이 아니다.

최신 main의 PR #27(체험자 토큰), #28(공유 링크), #29(EC2 compose smoke)을 먼저 반영했다. 기존 미추적 `docs/agent/`와 `docs/planning-db-analysis.md`는 원래 상태를 보존하고 커밋에서 제외했다.

## 2. 개발 환경과 1차 재검증

Docker의 Python 3.12와 맞춘 CPython 3.12.13을 `backend/.venv`에 구축했다. 운영·Agent·개발 requirements를 함께 설치하고 87개 패키지에 대한 `uv pip check`를 통과했다. 기존 Anaconda 환경은 변경하지 않았다.

기존 개발 Streamlit 1.51.0은 운영 `pillow==13.0.0`과 의존성 충돌이 있어 **개발용 Streamlit만 1.68.0으로 변경하여 1차 PR에 포함**했다. 운영 requirements는 변경하지 않았다. 검증 버전은 Pydantic 2.14.4, pytest 9.2.0, LangGraph 1.2.11, psycopg 3.3.9다.

1차 PR 제출 전 Agent 104건, Backend 계약 19건, 체험자 토큰 1건을 재실행하여 **124건 통과**했다. 새 환경에서 실제 레시피 25건의 읽기 전용 상세 조회와 Graph 실행도 재확인했고 모두 LIMITED였다.

## 3. 생성·수정 파일

| 경로 | 구현 책임 |
| --- | --- |
| `backend/agent/planning/appliance/{__init__,models}.py` | 조리 요구, 사양, 설정 영역, 출처, 규칙 및 수치 모델 |
| `backend/agent/planning/appliance/normalize.py` | 실제 capabilities 파싱, 정확한 모드 별칭, 3상태 지원 여부, 부분 정규화 |
| `backend/agent/planning/appliance/rules.py` | live/fixture 규칙 저장소, 검증 근거·적용 조건·범위 우선순위·충돌 검사 |
| `backend/agent/planning/appliance/calculate.py` | Decimal 계산, 공식 표 선택, 단위 환산, 하위/상위 설정 후보 및 검수 반올림 |
| `backend/agent/planning/appliance/validate.py` | 음식·모델·모드·분량·예열·용기·설정 조합 검증 |
| `backend/agent/planning/appliances.py` | 공통 계산 엔진, 등록/카탈로그/Fixture Provider 및 Planning Adapter |
| `backend/agent/planning/{schemas,repository,nodes,validator}.py` | 내부 모델 확장, DB 조회, 인분/가전/DAG 연결, 최종 참조 검증 |
| `backend/agent/appliance_rules/README.md` | 실제 규칙 확보 조건과 저장 정책. 실제 규칙 JSON은 없음 |
| `backend/agent/tests/fixtures/{appliances,appliance_conditions,appliance_rules}/` | 3종 합성 사양, 조리 요구 및 6종 규칙 |
| `backend/agent/tests/fixtures/recipes/fixture-oven-plan.json` | 합성 가전 Graph 통합용 레시피 |
| `backend/agent/tests/test_appliance_{engine,integration,playground}.py` | 신규 138건 테스트 |
| `backend/playground/app.py`, `appliance_panel.py` | 기존 Planning 유지, 실제 목록/사양 표시, 독립 엔진 및 비교표 |
| `backend/scripts/check_planning_appliances.py` | 실제 76개 가전의 읽기 전용 정규화 실측 |
| `docs/planning-phase2-db-validation.json` | 실제 조회 통계, 모델별 부분 정규화 상태, 3유형 제한 결과 |
| `docs/planning-backend-contract-proposal.md` | 내부 확장 필드와 운영 연결 선행 조건 추가 |

기존 1차 테스트 파일 5개를 삭제하거나 수정하지 않았다. Backend 공통 스키마, Job/Session/Worker, Fixture, 인증·체험자 토큰·권한·사진 기능, Docker/Compose, CI/CD, frontend 및 운영 requirements도 수정하지 않았다.

## 4. Graph 및 데이터 경계

7개 핵심 노드 및 기존 조건부 분기를 유지했다. 변경은 `customize_recipes`의 검수된 가전 분량 참조, `adapt_appliances`의 실제 엔진 호출, 최종 가전 참조 검증에 집중했다. 레시피·인분·도구·Stage·단일 실행 추적은 기존 구현을 재사용했다.

가전 분량은 검수된 `weight_ingredient_keys`의 변경 수량을 g/kg에서 g으로 정확히 환산하여 계산한다. 인분 변경 후 분량 참조가 없으면 원본 시간/분량을 추정하지 않고 제한한다. 이 경우 조리 요구의 검증을 해제하여 운영 final_setting도 생성하지 않는다.

가전 조회는 세 경로로 나뉜다.

- `ApplianceRepository.list_models/get_model`: 공개 카탈로그 목록/정확한 모델 상세 SELECT. 파라미터 바인딩 사용.
- `RegisteredApplianceProvider`: 신뢰할 수 있는 owner_id를 생성자에서 받고 `user_id`, 요청 appliance ID, `removed_at IS NULL`로 조회. 계정 컨텍스트가 없는 기본 C0 경로는 등록 기기를 임의 조회하지 않는다.
- `CatalogSelectionProvider`: Playground에서 선택한 `catalog:MODEL`을 개발용으로 조회. 실제 계정 등록과 구분한다. Fixture는 별도 Provider와 파일 경로만 사용한다.

DB 연결 실패는 시스템 이슈로 반환하며 live를 Fixture로 대체하지 않는다. SQL은 기존 읽기 전용 연결 방식을 재사용하고 DB 쓰기·마이그레이션은 수행하지 않았다. `.env` 전후 해시 일치를 확인했고 값과 접속 정보는 출력하지 않았다.

## 5. 정규화 및 계산 알고리즘

### 사양과 모드

온도 범위 문자열, 전자레인지 조리 출력 배열/문자열, 명시된 모드, O/X/미확인을 파싱한다. 7개 표준 모드(OVEN_BAKE, AIR_FRY, MICROWAVE, GRILL, STIR_FRY, BOIL, SIMMER)의 정확한 별칭만 매핑한다. 해동/자동요리/인공지능 쿡 또는 제품 유형을 다른 모드의 지원 근거로 사용하지 않는다.

제품 전체 `oven_temp_c`는 관찰값으로 보존하며 AIR_FRY 등의 모드별 범위로 복사하지 않는다. `mw_power_levels_w/mw_power_range_w`는 명확한 전자레인지 조리 출력만 표현한다. rated_power_w, capacity_l, quick_cook_max_time, heat_level_max를 조리 출력·음식 중량·전체 모드 시간·약/중/강불 계산에 사용하지 않는다. 대표 모델이 다르면 정확한 모델 적용을 확정하지 않는다.

### 규칙 선택

규칙 ID/버전, verified, 출처 문서·발췌·확인일·확인자, 원본/대상 모델·모드, 음식·초기 상태·분량, 원본 수치, 예열, 용기를 검사한다. 원본 수치는 검수 규칙의 required_source_setting과 정확히 일치해야 한다. retrieved 문서는 검증 규칙으로 승격하지 않는다. live 규칙 저장소에서 Fixture JSON을 발견하면 차단한다.

적용 가능한 규칙 중 직접 일치 → 공식 대응표 → 수치 변환 순으로 검토한다. 같은 유형에서는 적용 모델/음식/상태/분량 범위가 좁은 규칙을 우선한다. 동일 우선순위 규칙이 충돌하면 RULE_CONFLICT로 제한하며 ID 순서로 임의 선택하지 않는다.

### 계산과 설정 단위

| 방식 | 실제 구현 |
| --- | --- |
| 직접 일치 | 정확한 동일 모델·모드와 검수 근거가 있을 때 원본 수치 유지 |
| 공식 대응표 | 정확한 분량 및 원본 출력 행을 선택. 보간 없음 |
| 온도 오프셋 | `T_target = T_source + offset` |
| 시간 배율 | `t_target = t_source × multiplier` |
| 출력·시간 | `t_target = P_source × t_source / P_target` |
| 분량표 | 검수된 분량별 설정 행을 정확히 선택 |
| 화력표 | 검수된 모델별 조리 행동→화력 단계 조회 |
| 정확한 단위 | min↔s, kg↔g, kW↔W. 조리 성능 변환과 구분 |

계산에는 Decimal을 사용한다. 0/음수/NaN/Infinity, 잘못된 영역과 규칙을 거부한다. 연속 범위는 명시된 최소값 기준 간격, 이산 값은 실제 목록으로 하위/상위 후보를 만든다. 검수된 rounding policy와 허용 편차가 없으면 최종 후보를 선택하지 않는다. 범위 밖 값을 clamp하지 않는다. 복수 수치를 반올림하거나 출력 변경 후 다른 출력으로 계산한 시간을 유지하려면 검수된 최종 조합이 필요하다.

### 최종 설정과 실행 가능성

수학 정확성, 가전 설정 가능성, 음식별 조리 근거를 따로 검증한다. 모델·모드별 범위/간격·출력·화력·분량·초기 상태·예열·용기와 허용 설정 조합을 통과해야 한다. 거부된 값은 계산 이력에만 보존하며 final_setting으로 노출하지 않는다.

Fixture 계산 성공은 `FIXTURE_VALIDATED`, candidate_setting만 반환하고 final_setting=null이다. live의 모든 근거를 통과하면 VERIFIED/final_setting을 반환할 수 있으나 실행 유형은 manual, 승인 필요 상태다. ThinQ 제어 가능성은 검증하지 않았으며 실제/Mock 설정 전송과 원격 작동은 없다.

## 6. DAG 및 최종 Planning 연결

가전 설정 ID와 task ID를 namespace하여 기존 appliance_setting_ref를 유지한다. 선택된 물리 기기 전체 자원과 화구 자원을 작업에 연결한다. 광파오븐은 전체 기기 1개 점유, 인덕션은 검수된 동시 화구 수와 개별 화구 1개 제한을 함께 사용한다. 화구 수만으로 전체 동시 사용을 허용하지 않는다. 사용자가 높은 수량을 입력하더라도 기기/화구의 검수 상한을 초과하지 않는다.

검증된 live 최종 시간만 task.duration_sec에 반영한다. Fixture의 후보 시간은 실제 작업 시간을 덮어쓰지 않는다. 작업 유형 및 감독 요구를 유지하고 기존 자원 슬롯/DAG/Stage 검증과 가전 역참조·점유 자원 검증을 수행한다. 조리 시작 후 일정 재계산은 없다.

가전 계산만 성공해도 전체 레시피/인분/도구 검증이 부족하면 READY가 아니다. Fixture는 항상 LIMITED다. C0 PlanOutput과 `PlanningContractNotSupported` 차단은 유지했으며 Backend 운영 통합을 완료했다고 주장하지 않는다.

1차의 구조화되지 않은 appliance_requirements는 기존 회귀 계약을 위해 NOT_IMPLEMENTED/APPLIANCE_NOT_IMPLEMENTED를 유지한다. 이 상태는 **새 cooking_condition 연결이 없는 기존 형식**을 뜻하며, 구조화된 요구에서는 새 엔진이 동작한다.

## 7. 실제 DB 실측 결과

[기계 판독 가능한 실측 결과](planning-phase2-db-validation.json)에 76개 모델별 상태와 실제 출처 참조를 기록했다.

| 항목 | 실측 |
| --- | ---: |
| 읽기 전용 조회 성공 | 76 |
| 가전 유형 | induction 33 / microwave 23 / oven 13 / hybrid 7 |
| 완전 정규화 COMPLETE | 0 |
| 부분 정규화 PARTIAL | 76 |
| 정규화 실패 FAILED | 0 |
| 원본 지원 모드 필드 존재 | 35 |
| 7개 표준 모드 중 명시 지원 확인 | 22 |
| 온도 범위 관찰 | 4 |
| 전자레인지 출력 목록 관찰 | 30 |
| 모드별 연속 설정 간격 확인 | 0 |
| 출처 대표 모델 일치/모순 없음 | 59 |
| 출처 대표 모델 불일치 | 17 |
| 충분한 사양 검증 근거 | 0 |
| 실제 등록 가전 | 0 |
| 실제 검증된 변환 규칙 | 0 |
| transaction_read_only | on |

원본 모드 필드 35건에는 해동/자동요리 등도 포함된다. 이들을 MICROWAVE 같은 다른 표준 모드로 추정하지 않아 명시적 표준 지원 확인은 22건이다. 76개 모델 코드는 조회됐지만 17건의 대표 모델 불일치를 동등 모델로 승인하지 않았다. 관찰/부분 정규화 성공은 자동 조리 설정 지원이 아니다.

실제 광파오븐 `MLJ28ERN`, 전자레인지 `MW22CAI`, 인덕션 `BEF3ABWLE`의 사양을 공통 엔진에 입력했다. 검증 규칙·사양 근거가 없어 앞의 두 모델은 UNKNOWN, 인덕션은 수치 없는 MANUAL_GUIDANCE이며 세 모델 모두 final_setting=null이었다. **실제 모델 + 합성 요구의 제한 경로 확인이며 실제 음식 조리 검증은 아니다.**

## 8. 계산 예시와 지원 범위

다음은 모두 합성 Fixture다.

| 사례 | 수학/대응표 결과 | 설정 검증 후보 | 운영 final |
| --- | --- | --- | --- |
| 오븐→에어프라이 | 200℃ - 20℃ = 180℃, 600초 × 0.9 = 540초 | 180℃ / 540초 | null |
| 출력·시간 | 700W × 180초 / 1000W = 126초 | 합성 검수 ceil 정책으로 130초 / 1000W | null |
| 공식 표 선택 형태 | 합성 300g / 원본 700W 행 | 1000W / 120초 | null |
| 분량표 형태 | 합성 400g 행 | 180℃ / 900초 | null |
| 인덕션 화력표 | 합성 BOIL 행동 | 5단 / 300초 | null |

광파오븐은 직접/공식표/온도·시간 변환, 전자레인지는 실제 출력 목록·공식표·출력 시간 환산, 인덕션은 검수 화력표·화구 및 전체 자원을 공통 엔진에서 처리한다. 다른 모델도 데이터/규칙으로 확장할 수 있으며 모든 76개 모델의 실제 자동 설정을 지원한다고 주장하지 않는다.

실제 규칙 1건 이상 확보 목표는 **미달성**이다. DB와 레포지토리에 음식별 공식 대응표·변환 계수의 검수 데이터가 없고 실시간 Tavily/LLM 수집은 3차 제외 범위여서 임의의 계수를 verified로 생성하지 않았다. 엔진 구현과 운영 적용 근거 검증을 분리한다.

## 9. 테스트 및 실행 결과

Python 3.12.13 가상환경에서 최종 실제 실행:

| 묶음 | 통과 | 실패 | skip |
| --- | ---: | ---: | ---: |
| 신규 정규화·규칙·수치·설정 단위·검증 | 115 | 0 | 0 |
| 신규 Graph·저장소·자원 통합 | 18 | 0 | 0 |
| 신규 Streamlit | 5 | 0 | 0 |
| 신규 합계 | **138** | **0** | **0** |
| 기존 Planning 1차 104건 유지 | **104** | **0** | **0** |
| Agent 합계 | **242** | **0** | **0** |
| 최신 Backend 계약 | 19 | 0 | 0 |
| 체험자 토큰 | 1 | 0 | 0 |
| 전체 | **262** | **0** | **0** |

증거: `backend/.local/planning-phase2-tests.xml`. 기존 테스트의 검증을 완화하지 않았다. Windows의 로컬 소켓 제한 때문에 AppTest/Backend TestClient는 허용된 실행 환경에서 실행했다. 단위 테스트는 실제 DB·LLM·Tavily 없이 결정적으로 실행된다.

추가 실제 연동 확인은 위 자동 테스트 건수와 구분한다.

- 실제 DB 76개 정규화 및 세 유형의 제한 경로 확인, `.env` 해시 불변 확인.
- 실제 DB에 연결한 Streamlit AppTest에서 76개 모델 목록, MLJ28ERN 원본/정규화 사양 표시, UNKNOWN/final_setting=null 확인. UI 오류 0건.
- localhost `127.0.0.1:18502`의 `/_stcore/health=ok`, 페이지 HTTP 200 확인 후 서버 종료.
- 기존 1차 새 환경 재검증에서 실제 레시피 25건은 모두 LIMITED.

브라우저 육안 검사, 실제 음식 조리 시험, 사용자 등록 기기/ThinQ 상태·제어, 실운영 자동 설정은 미실행이다. 기존 GitHub CI는 Agent가 아닌 기존 Backend/Frontend/저장소 검사를 수행하며 이번 작업에서 CI 정책을 수정하지 않았다. 신규 Agent 검증 결과는 로컬 실행 결과다.

## 10. 재현 명령과 Playground

```powershell
cd 'C:\Users\AnJiseong\Documents\AJS\Project\LGAX5팀_실전프젝\one-shot-one-cook\backend'
uv venv .venv --python 3.12
uv pip install --python .venv/Scripts/python.exe -r requirements.txt -r requirements-dev.txt
uv pip check --python .venv/Scripts/python.exe
.venv/Scripts/python.exe -m pytest -q agent/tests
.venv/Scripts/python.exe scripts/check_planning_appliances.py
.venv/Scripts/python.exe -m streamlit run playground/app.py --server.address 127.0.0.1
```

Backend 테스트는 기존 환경/CI의 설정을 사용하거나 다음처럼 프로세스 한정 비실제 테스트 토큰을 주입한다. `.env`는 수정하지 않는다.

```powershell
.venv/Scripts/python.exe -c "import os,pytest; os.environ.update(APP_ENV='test',DEMO_TOKEN_01='planning-test-one',DEMO_TOKEN_02='planning-test-two'); raise SystemExit(pytest.main(['-q','agent/tests','tests/test_contract.py','tests/test_guest_tokens.py']))"
```

Planning에서 Fixture/live와 레시피를 고른다. 아래 가전 영역에서 합성 기기 또는 실제 DB 카탈로그를 복수 선택한 뒤 Planning을 실행하면 같은 엔진을 호출한다. 독립 계산은 모델, 요구 조건 JSON, 고정 규칙 후보를 선택해 실행한다. 임의 변환 계수를 입력받아 검증 규칙으로 저장하는 기능은 없다. 원본·계산·설정 단위 후보·운영 최종 비교표, 사양·규칙 출처·제한·최종 JSON을 표시한다. Graph/엔진은 실행 버튼에서 한 번만 호출하며 UI 재렌더링만으로 재실행하지 않는다.

## 11. 남은 작업

1. 실제 시연 레시피의 인분·계량·분량 참조·도구·안전·가전 요구 조건과 출처 검수를 확보한다. 실제 검수 레시피는 여전히 0건이다.
2. 정확한 모델/모드별 온도·시간·설정 간격, 용기·예열·식품 중량, 기기 전체/화구 동시 사용 제한의 공식 근거를 확보한다. 17개 대표 모델 차이의 적용 범위를 확인한다.
3. 최소 1건의 실제 음식·상태·분량·원본 조건에 대한 공식 대응표 또는 검수 변환 규칙을 수집하고 조리 시험으로 검증한다. 현재의 합성 규칙으로 대신하지 않는다.
4. 3차 LLM/Tavily 수집 결과는 이 구조화된 조건·규칙 모델에 전달하되 retrieved 상태에서 human 검수를 거친다. 검색 문서만으로 verified나 READY로 승격하지 않는다. 이번에는 해당 API/수집 코드를 구현하지 않았다.
5. Planning 3차 완료 후 Backend에 최종 계약을 전달한다. 소유자 컨텍스트·등록 기기·상태와 DAG 보존·실행 차단 계약이 필요하며 기존 C0는 계속 차단한다.
6. 운영 이미지/Agent 선택·배포와 ThinQ 조회·승인/전송·권한·실제 장치 시험은 별도 작업이다. Cooking Graph와 조리 중 일정 재계산도 이번에 구현하지 않았다.
