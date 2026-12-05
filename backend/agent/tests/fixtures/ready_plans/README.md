# TEST_FIXTURE Planning → Cooking 통합 계획

factory.py는 기존 합성 레시피·가전·규칙을 메모리에서 복사하고 명시적인 TestRepository/Provider를 주입해 **실제 run_plan_detailed**를 실행한다. 직접 작성한 READY CookingPlan으로 대체하지 않는다.

기존 Planning의 data_mode=fixture는 여전히 LIMITED다. 양성 계약 시험에만 live 모양의 합성 검수 메타데이터를 사용하며 출처에 TEST_FIXTURE를 명시하고 바깥 context.data_origin=TEST_FIXTURE로 감싼다. 테스트 계획은 APP_ENV=local/dev/development/test와 서버 인자 allow_test_fixture=True가 모두 필요하다. 운영 Repository는 이 폴더를 로드하지 않는다.

F1 수동 화구, F2 오븐, F3 두 레시피, F4 오븐+전자레인지, F5 가상 안전 최소시간, F6 선택적 Vision/필수 사용자 확인, F7 실제 Fixture LIMITED, F8 잘못된 입력 BLOCKED. 수치·설정·안전 확인은 소프트웨어 시험용이며 실제 조리법이 아니다.
