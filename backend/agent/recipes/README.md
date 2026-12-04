# 공통 레시피 저장소

실제 팀/제조사 검수 JSON만 이 폴더에 추가한다. 현재 확보된 검수 레시피는 없다.
Cooking 전용 필드(예: `vision_check`)는 Planning에서 수정하지 않으며, 파일 원본은 출력에 보존한다.
Planning은 `recipe_id`, `recipe_version`, `schema_version`, `source`, `verification`, `planning`만 검증한다.
테스트용 JSON은 `agent/tests/fixtures/recipes/`에 분리되어 live 모드에서 검색하지 않는다.
