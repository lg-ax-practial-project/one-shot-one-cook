# G2 계약 전달 자료 (v1.1 최신 — 아래 v1 절은 기록용)

## v1.1 (2026-12-12 통합 작업) — 김아현 전달

- 계약 본문: `docs/contracts/planning-step-card-contract.md` (`planning-step-card/v1.1`) — 3-4절 화면 표시 규칙, 3-5절 분할 투입
- 실제 세션 응답: `docs/contracts/examples/g2-session-response-examples.json`(예시 5종 + 조리 완료·이력), `docs/contracts/examples/g2-session-full-actual.json`(전체 세션 응답 1건)
- 출처: 통합 브랜치 `claude/project-thread-l171q8`에서 Backend 테스트 경로(TestClient·가짜 LLM Planning)로 **실제 실행해 저장한 응답**이다. 값은 테스트 레시피(쇠고기 감자볶음)라 실제 LLM 품질 예시가 아니다
- 버전 판단: 필드 이름·자료형·필수 여부는 v1과 같다(필드 계약 변경 아님). 표시 정책 보완과 Planning 표시 값 보정 1건이라 v1.1로 올렸다

### 김아현님께 보낼 메시지

```text
[원샷원쿡] 아현님, G2 조리 카드 v1.1 정리됐어요(필드는 v1 그대로, 표시 규칙만 회신 내용대로 확정).
1) 위치: 세션 응답 최상위 tasks[] 각 원소에 title·ingredients가 있어요. label은 지금처럼 조리 설명(음성용)이에요.
2) 표시: title 있으면 제목=title, 본문=label / title이 null·빈 값이면 제목=label, 본문은 생략(같은 문장 두 번 금지)
   ingredients가 null·[]이면 재료 영역 숨김, amount_text null이면 재료명만, 같은 재료명+분량은 한 번만
3) 분량은 받은 문자열 그대로 보여 주세요(재계산·단위 변환 금지). 새 응답의 ingredients는 항상 배열이고, null 처리는 예전·비정상 응답 방어용이에요.
4) 확인 부탁: 자동 생성 설명 끝 "사용량: …"이 재료 영역과 겹쳐요. 음성 때문에 label에서는 안 빼니, 화면 본문에서 숨길지 정해 주세요.
실제 Backend 테스트 경로로 만든 응답 JSON 2개 첨부합니다(예시 5종 + 전체 세션 1건).
```

### Audit `standard/parts/agent.md` 반영 문안 (사용자가 audit에 커밋)

코드 작업 목록 1번 행:

```text
| 1 | **완료(v1.1, 필드 합의)**: `planning-step-card/v1.1`. `plan.cooking_tasks[]`·세션 `tasks[]`에 `title`(string\|null)·`ingredients`([{name, amount_text(string\|null)}]) 항상 포함. 김민 구현(PR #156)·김아현 표시 규칙 동의(12/12). v1.1 = 표시 규칙(title 없으면 세션 label 대체·본문 중복 금지, ingredients null/[] 숨김, 중복 1회) + 분할 투입 첫 단계 null. Flutter 구현 대기 | 코드 저장소 `docs/contracts/planning-step-card-contract.md`, 실제 응답 `docs/contracts/examples/` (브랜치 `claude/project-thread-l171q8`) | 실제 세션 응답 예시 있음 → **있음** | D-007 G2 |
```

"이 파트의 명세" G2 절 상태 줄:

```text
> 상태: v1.1(2026-12-12). 필드 계약은 김민·김아현 동의, 한부용 Cooking 수신 확인(#155). 표시 정책 보완만 v1.1로 올렸고 필드 스키마는 v1과 같다. 남은 확인: 김아현 — 설명 끝 "사용량: …" 화면 숨김 여부.
```

---

## v1 (2026-12-12 최초 초안 전달, 기록용)

- 계약 본문: `docs/contracts/planning-step-card-contract.md` (`planning-step-card/v1`, **초안·합의 전**)
- 코드 브랜치: `claude/project-thread-7g93z5` (기준 Planning WIP `77cf1ec`, main 병합 안 함)
- 2026-12-12 작성. 팀 회신 전까지 확정 계약으로 기록하지 않는다.

## 1. 기존 계약과 달라지는 점

| 구분 | 전 | v1 |
|---|---|---|
| `plan.cooking_tasks[]` | `title`·단계 재료 없음 | `title: string\|null`, `ingredients: [{name, amount_text\|null}]` 항상 포함 |
| 기존 필드 | — | `task_id`·`label`·`instruction`·실행 필드 이름·자료형·필수 여부 **변경 없음** |
| 단계별 분량 | `recipe_analysis…ingredient_amounts`(분석용, 없으면 "원문량 미기재") | 카드용 `amount_text`(없으면 `null`). 원문 단계에 분할 분량이 있으면 그 값 사용 |
| 예전 세션 | — | 키 없으면 `null`·`[]`. 키 없던 예전 계획의 Cooking 지문(`plan_hash`) 불변 |
| 실행 판정 | — | 표시 필드는 READY/LIMITED/BLOCKED에 영향 없음 |

## 2. audit `standard/parts/agent.md`에 넣을 문안

### 2-1. "코드 작업 목록" 표 1번 행 교체

```text
| 1 | **완료(초안 v1, 합의 대기)**: 단계 카드 필드 계약 `planning-step-card/v1`을 올렸다. `plan.cooking_tasks[]`에 `title`(string\|null)·`ingredients`([{name, amount_text(string\|null)}])를 항상 넣고 기존 `task_id`·`label`·`instruction`은 그대로 둔다. 예시 응답 3종(정상·null·빈 배열)과 세션 응답 위치 제안 포함. 김민·김아현·한부용 회신 대기 | 이 문서 "이 파트의 명세", 코드 저장소 `docs/contracts/planning-step-card-contract.md`(브랜치 `claude/project-thread-7g93z5`) | 예시 응답이 있다 → **있음** | D-007 G2 |
```

### 2-2. "이 파트의 명세" 절 본문(초안 표시)

```text
### G2 조리 카드 계약 `planning-step-card/v1` — 초안(합의 전, 2026-12-12 안지성)

> 상태: 초안. 김민(세션 전달)·김아현(화면)·한부용(Cooking 수신) 회신 전에는 확정 계약이 아니다. 합의되면 v1 확정 또는 v1.1로 올린다.

| 필드 | 자료형 | 필수 | 없을 때 | 화면 |
|---|---|---|---|---|
| task_id | string(`<recipe_id>:<local_id>`) | 필수 | — | 표시 안 함 |
| label | string(PREPARATION·SAFETY·PREP·COOK·WAIT·SERVE·OTHER, 검수 레시피는 검수 값) | 필수 | — | 표시 안 함(내부 분류) |
| instruction | string | 필수 | — | 상세 설명·음성 |
| title | string(1~30자)\|null | 항상 포함 | null | null이면 `N단계`(제안) |
| ingredients | array(최대 30) | 항상 포함 | [] | []이면 재료 영역 숨김(제안) |
| ingredients[].name | string | 필수 | — | 재료명 |
| ingredients[].amount_text | string\|null | 필수(키) | null | null이면 재료명만 |

- 분량: 원문 단계 분량(분할 투입) → 없으면 처음 쓰는 단계에 재료 목록 분량 → 재사용 단계는 null. 약간·적당량 등 원문 표현 유지. 근거 없으면 null. 인분 환산·표시 형식은 Planning `quantity.py` 한 곳. Backend·Frontend는 다시 계산하지 않는다.
- 제목: 기존 구조화 호출에서 함께 생성(추가 호출 없음). 원문·설명에 없는 조리 행동, 숫자·온도·시간, 안전 판정 표현이 있으면 null.
- 표시 필드는 READY/LIMITED/BLOCKED에 영향 없음. 예전 세션은 null·[]로 처리.
- 세션 응답: 기존 `tasks[]` 원소에 `title`·`ingredients` 추가 제안(세션 `label`은 지금처럼 Planning `instruction`). 상세 예시는 코드 저장소 `docs/contracts/planning-step-card-contract.md`.
```

## 3. 팀원 전달 메시지 (단톡 붙여 넣기용)

### 3-1. 전체 공지

```text
[원샷원쿡] G2 조리 카드 계약 v1 초안 올렸어요(안지성, 합의 전).
Planning 결과 plan.cooking_tasks[]에 title(string|null)·ingredients([{name, amount_text|null}])를 항상 넣고, 기존 task_id·label·instruction은 그대로 둡니다.
예시 JSON 3종(정상/null/빈 배열)과 세션 응답 위치 제안: https://github.com/lg-ax-practial-project/one-shot-one-cook/blob/claude/project-thread-7g93z5/docs/contracts/planning-step-card-contract.md
예시로 바로 개발 시작하셔도 되고, 아래 확인 사항 회신 부탁드려요.
```

### 3-2. 김민님

```text
[원샷원쿡] 김민님, G2 카드 계약 v1 초안 확인 부탁드려요.
1) 세션 tasks[] 원소(Task, extra=forbid)에 title(str|None)·ingredients(list[{name, amount_text|None}]) 추가 가능할까요? 지금 세션 label에는 Planning instruction이 들어가서 이름은 그대로 둘게요.
2) 같은 task_id로 저장·전달, 예전 세션은 title=null·ingredients=[]로 응답 부탁드려요. OpenAPI도 갱신이 필요해요.
3) Agent run_menu_request의 allow_external 기본값을 False로 바꿉니다. Backend에는 현재 호출부가 없고, POST /menu-plans 요청 기본값(True)은 건드리지 않았어요. 바꿀지 알려 주세요.
계약: https://github.com/lg-ax-practial-project/one-shot-one-cook/blob/claude/project-thread-7g93z5/docs/contracts/planning-step-card-contract.md
```

### 3-3. 김아현님

```text
[원샷원쿡] 아현님, G2 카드 계약 v1 초안 확인 부탁드려요.
1) 지금 카드가 세션 tasks[].label(=조리 설명)만 쓰는지 맞나요?
2) title이 null이면 "N단계", amount_text가 null이면 재료명만, ingredients가 []면 재료 영역 숨김으로 표시해도 될까요?
3) 자동 생성 설명 끝에 "사용량: …"이 붙어 있어 재료 영역과 겹쳐요. 음성 때문에 v1은 유지하는데, 화면에서 숨길지 다음 판에서 Planning이 뺄지 의견 주세요.
분량은 Planning이 환산·표시 형식까지 끝내서 줍니다. 화면에서 다시 계산하지 말아 주세요.
계약: https://github.com/lg-ax-practial-project/one-shot-one-cook/blob/claude/project-thread-7g93z5/docs/contracts/planning-step-card-contract.md
```

### 3-4. 한부용님

```text
[원샷원쿡] 부용님, G2 카드 계약 v1 초안과 D-001·D-002 Planning 반영 관련 확인 부탁드려요.
1) CookingTask에 title·ingredients가 추가돼요. 키가 없는 예전 계획은 지문(plan_hash)이 바뀌지 않게 직렬화했어요. 음성·단계 진행·완료 조건은 instruction·task_type·depends_on·정책을 그대로 씁니다.
2) D-001·D-002로 Planning 익힘 확인 단계가 측정 대신 사용자 확인(confirmation_code=DONENESS_CONFIRMED, SAFETY_REQUIRED)을 냅니다. 지금 Cooking validator.generated_policy는 이 단계에 측정(CORE_TEMPERATURE) 요구가 없으면 GENERATED_SAFETY_RULE_INVALID로 거부해서, Cooking 쪽 변경이 필요해요. 변경 요청서(docs/planning/d002-cooking-backend-change-request.md)에 바꿀 위치와 제안 코드를 정리했어요. Cooking 코드는 제가 직접 고치지 않았어요.
3) 사진 재촬영 한도(G15): check_rules.retake_limit()=3은 "사진 시도 횟수"라서 이미 "최초 촬영 + 재촬영 2회"(D3 TC-E2E-04)와 같아요. 코드는 바꾸지 않고 테스트로 고정만 했어요. 다만 설명 문구의 "재촬영 한도 3회"는 오해 소지가 있어 "사진 3장(재촬영 2회)"으로 고치는 걸 제안드려요.
```

## 4. 사용자 실행 안내 (audit 저장소 반영)

audit 저장소는 사용자가 직접 커밋·push한다(audit AGENTS.md 1-4절). 위 2-1·2-2 문안을 `standard/parts/agent.md`에 붙여 넣은 뒤 아래를 실행한다. audit 저장소 로컬 경로는 사용자 PC 기준으로 바꿔 쓴다(이 PC에서는 audit 저장소 clone 위치를 확인하지 못했다).

```powershell
# 1) 최신 받기 + 확인
cd C:\Users\admin\Documents\AJS\LG_AX_School\one-shot-one-cook-audit
git pull
git status --short
```

```powershell
# 2) 커밋과 push
cd C:\Users\admin\Documents\AJS\LG_AX_School\one-shot-one-cook-audit
git pull
git add standard/parts/agent.md
git commit -m "docs: agent G2 step card contract v1 draft"
git push
```
