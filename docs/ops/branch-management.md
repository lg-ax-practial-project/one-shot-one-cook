# 원격 브랜치 관리 기준 (2026-12-14 점검)

## 현재 설정

| 항목 | 값 | 확인 방법 |
|---|---|---|
| `delete_branch_on_merge` (병합 시 head 브랜치 자동 삭제) | `true` | `GET /repos/{owner}/{repo}` |
| 허용 병합 방식 | Squash만 (`allow_squash_merge`) | 같은 API |
| `allow_auto_merge` | `true` | 같은 API |
| Ruleset `protect-main` | `~DEFAULT_BRANCH`(main)에만 적용: 삭제 금지, 강제 Push 금지, 선형 이력, PR 필수(Squash), `ci-pass` 필수, Merge Queue(SQUASH) | `GET /repos/{owner}/{repo}/rulesets/28543123` |
| Auto-merge | `.github/workflows/auto-merge.yml`이 Draft가 아닌 같은 저장소 PR에 GitHub App 토큰으로 `gh pr merge --auto --squash` 실행 → Merge Queue를 거쳐 Squash 병합 | 워크플로 파일 |

작업 브랜치에는 Ruleset이 걸려 있지 않아 삭제 제한이 없다.

## 브랜치가 남는 원인

병합된 PR 160건 중 head 브랜치가 남은 PR은 0건이다. 자동 삭제는 정상 동작한다.

남는 브랜치는 모두 **병합되지 않고 닫힌(closed) PR** 또는 **PR이 없는 브랜치**다. GitHub 자동 삭제는 "병합"일 때만 동작하고 "닫기"에는 동작하지 않는다. 이 저장소에서는 여러 PR을 통합 PR 하나로 합쳐 병합한 뒤(예: #134가 #129·#130 통합, #158이 #146~#153·#155·#156 통합) 원래 PR을 닫기만 해서 브랜치가 남았다.

## 정리 규칙

1. 통합 PR이 병합되면, 통합된 원래 PR을 닫으면서 그 head 브랜치도 함께 삭제한다(PR 화면의 "Delete branch"). 삭제 전 원래 브랜치 끝 커밋이 통합 PR에 조상으로 포함되었는지 확인한다: `git merge-base --is-ancestor <branch> <통합 PR head>`.
2. Squash 병합이라 `git branch --merged`로는 판단할 수 없다. PR 병합 상태와 위 조상 확인, 또는 파일 내용 비교로 판단한다.
3. 진행 중인 팀원 브랜치와 PR이 없는 작업 브랜치는 담당자 확인 없이 삭제하지 않는다.
4. 삭제한 브랜치는 닫힌 PR 화면의 "Restore branch"로 복구할 수 있다.
