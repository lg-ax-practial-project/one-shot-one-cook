# 모델별 공식 가전 가이드

`appliance-guide/v1` 파일은 제조사 공식 매뉴얼을 개발 시점에 한 번 열람해 손으로 대조한 사실만 담는다. 서비스 실행 중 가전 자료를 검색하지 않고 이 파일만 읽는다(`agent/planning/appliance/guidance.py`).

- `lg-induction-bef3w-qt.json`: LG BEF3WWQT·BEF3WBQT, 매뉴얼 MFL71922906/05.
- `lg-lightwave-oven-mlj39.json`: LG MLJ39KR·ER·PR·HW, 매뉴얼 MFL69641709/01. 오븐 최저·최고 온도와 시간 단위는 미확인으로 표시한다.
- `csv-normalized.json`: 팀 CSV(`burner_specs.csv`, `heat_level_guide.csv`) 정규화 결과. 감사·비교용이며 런타임에 쓰지 않는다.

규칙: 확인하지 못한 값은 `*_confirmed: false`로 남기고 채워 넣지 않는다. 팀 실습 관찰은 `team_observations`에만 두고 설정 계산에 쓰지 않는다. 출력(W)으로 조리 시간을 환산하지 않는다. 검수 변환 규칙 저장소 `agent/appliance_rules/`와는 별개다.
