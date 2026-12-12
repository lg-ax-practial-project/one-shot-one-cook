# 최종 통합 PR 초안과 실행 명령

## 1. PR 기본값

| 항목 | 값 |
|---|---|
| base | `main` |
| head | `claude/project-thread-l171q8` |
| 형태 | **Draft로 연다** — `auto-merge.yml`이 main 대상 Draft 아닌 PR에 자동으로 squash auto-merge를 켠다 |
| 병합 방식 | squash(저장소 규칙), merge queue |
| 리뷰 요청 | 김민(Backend·#156·#153 범위), 한부용(Cooking·#155 범위), 코드 오너 |
| 포함 | #146~#152, `claude/project-thread-7g93z5`, #155, #156, #153 |
| 미포함 | #154(별도 PR 유지) |

## 2. PR 제목

```text
feat: Agent·Cooking·Backend 최종 통합 — Planning 1차 스택, D-001·D-002 익힘 확인, G2 조리 카드 v1.1
```

## 3. PR 본문

`docs/planning/agent-integration-pr-body.md` 그대로 사용(`--body-file`).

## 4. 사용자 실행 명령 (승인 후)

```powershell
gh pr create --repo lg-ax-practial-project/one-shot-one-cook --base main --head claude/project-thread-l171q8 --draft --title "feat: Agent·Cooking·Backend 최종 통합 — Planning 1차 스택, D-001·D-002 익힘 확인, G2 조리 카드 v1.1" --body-file docs/planning/agent-integration-pr-body.md
```

```powershell
gh pr edit <PR번호> --repo lg-ax-practial-project/one-shot-one-cook --add-reviewer alsdldhkdwk3-commits,HBy-cloud
```

CI 통과·리뷰 승인·팀 병합 승인 뒤:

```powershell
gh pr ready <PR번호> --repo lg-ax-practial-project/one-shot-one-cook
```

(Ready 전환 시 auto-merge 워크플로가 squash auto-merge를 켠다.) 병합 확인 후 포함된 PR 종료(브랜치 삭제 없이):

```powershell
foreach ($n in 146,147,148,149,150,151,152,155,156) { gh pr close $n --repo lg-ax-practial-project/one-shot-one-cook --comment "통합 PR에 포함되어 main에 반영됨. 브랜치는 보존합니다." }
```

Audit 반영(사용자 커밋): `docs/planning/g2-contract-v1-delivery.md` 맨 위 "Audit 반영 문안"을 `standard/parts/agent.md`에 붙인 뒤

```powershell
cd <audit 저장소 경로>; git pull; git add standard/parts/agent.md; git commit -m "docs: agent G2 step card contract v1.1"; git push
```
