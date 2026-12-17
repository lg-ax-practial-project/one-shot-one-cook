# 조리 음성 명령 판단 개선 (12/17)

요청: 김민(다음으로 → 이전 이동 오작동), 김아현 작업 지시(음성 명령 최적화 8개 결과물).
범위: 서버 `app/services/cooking_voice.py`, 앱 `lib/voice/cooking_voice_command.dart`, `navigation.js`(영상·확인 팝업).
측정은 전부 오프라인이다. 실제 GPT 응답 정확도, STT 원문 로그, 실제 지연(P95)은 측정하지 않았다.

## 1. 기존 구조

| 단계 | 위치 | 하는 일 |
|---|---|---|
| 호출어·STT | `android_wake_word.dart`, `web/cooking_wake_word.js` | "원쿡" 뒤 문장을 `oneCookWakeEvent(command)`로 전달 |
| 팝업 | `navigation.js handleSafetyVoice` | 안전 확인 팝업이 열려 있으면 "확인했어"만 처리 |
| 영상 | `navigation.js handleVideoVoice` | "영상 켜 줘/꺼 줘" 정확한 문장만 처리. 영상이 열려 있으면 다른 말은 무시 |
| 앱 1차 | `cooking_voice_command.dart` | "다음", "다음으로넘어가자", 이전·다시·사진 고정 문장 |
| 서버 2차 | `POST /v1/sessions/{id}/voice-intent` → `cooking_voice.classify` | 규칙 → 안 걸리면 GPT(`interpret_context`) → 질문이면 cooking_question |
| 실행 | `prototype_flow.dart _handleCookingVoice` | next → `_next()`(서버에서 안전 확인 강제), previous → `_previous()` |

## 2. 오류 원인과 재현 조건 (코드 기준)

1. 앱 1차 규칙의 '다음' 목록에 "다음으로"가 없어 서버로 감.
2. 서버 규칙은 `다음` 단독이거나 `다음(으로)+넘어가/가/진행해` 전체 일치만 next_step. "다음으로"는 동사가 없어 통과.
3. GPT 분류 보기(`MODEL_INTENTS`)에 next_step이 없었음(단계 완료를 모델에 맡기지 않으려고 뺀 것). 보기 중 가장 가까운 previous_step을 고를 수 있었고, 서버는 GPT 답을 검증 없이 그대로 반환.
4. 앱은 previous_step을 받아 `_previous()` 실행.

재현 조건: 조리 중, OPENAI 키가 있는 서버, 발화 "다음으로". GPT 실제 출력 로그는 확보하지 못했다. 같은 상황을 GPT 대신 previous_step을 답하는 가짜 모델로 재현해 테스트로 고정했다(`test_next_never_reaches_the_model_and_a_wrong_previous_guess_is_dropped`).

## 3. 개선한 1차 판단 (코드)

- 정규화: NFKC, 공백·문장부호 제거, 맨 앞 추임새 단어(음, 어, 그, 저기, 원쿡 등) 제거.
- 정정: "A 말고 B", "아니 B"는 마지막 절만 판단.
- 부정·보류("지 마", "아직", "잠깐", "안 했")와 안전 상황(불, 가스)은 먼저 no_action.
- 짧은 '다음'("다음으로", "다음 단계", "다음 거", "넘어가자", "다 했어")과 짧은 '이전'("이전으로", "앞 단계로")은 질문이 아닐 때만 이동.
- 영상: "영상 … 켜/틀어/재생" → open_video, "영상 … 꺼/멈춰/정지/그만/닫" → close_video. "멈추지 마"는 부정 규칙에 먼저 걸려 실행하지 않음.
- 질문 단어(뭐, 어떻게, 몇 분 …)가 있으면 GPT 없이 cooking_question.
- 복합 명령("다음으로 넘어가고 영상 꺼 줘")은 첫 명령만 실행. 한 요청에 하나의 행동만 돌려주는 기존 API 계약을 지키기 위해서다.

## 4. 개선한 GPT 2차 판단 (프롬프트·검증)

- 프롬프트를 한 문단으로 줄이고 보기를 9개로 정리: next_step, previous_step, repeat_step, photo_check, open_video, close_video, open_preparation_help, cooking_question, no_action.
- 입력: 발화 300자, 현재 단계 제목 200자로 제한.
- 코드 검증(`checked_model_intent`):
  - previous_step은 말에 이전·전·앞·뒤로·돌아가 있을 때만 인정한다.
  - 영상 행동은 말에 영상·비디오·유튜브가 있을 때만 인정한다.
  - next_step은 말에 다음·넘어·진행·끝났 등이 있을 때만 인정하고, 그래도 바로 넘기지 않는다. `confirm_next_step`으로 바꿔 앱이 "다음 단계로 넘어갈까요?"를 묻는다(버튼 또는 "원쿡! 응").
- 안전 확인(confirm_safety)은 GPT 보기에 없다. 기존처럼 "확인했어" 고정 문장과 버튼으로만 처리한다(안전 기준 변경 없음).

## 5. 테스트셋과 결과

`backend/tests/data/voice_intents.json`:
- dev 45문장: 규칙을 고치며 사용.
- holdout 36문장: 규칙 수정 후 한 번 작성. 단, 복합 명령 1건은 holdout을 본 뒤 규칙을 추가했으므로 holdout 결과에서 이 건은 '본 뒤 수정'이다.

실행: `python scripts/evaluate_voice_intents.py` (현재), `--module <이전 cooking_voice.py>` (이전 버전). GPT는 항상 no_action을 답하는 가짜로 바꾸고 호출 수만 센다.

| 항목 | 이전 dev | 이후 dev | 이전 holdout | 이후 holdout |
|---|---|---|---|---|
| 규칙만으로 결정 | 26/45 | 43/45 | 15/36 | 33/36 |
| 규칙 결정 중 정답 | 24/26 | 43/43 | 14/15 | 33/33 |
| GPT 호출 비율 | 42.2% | 4.4% | 58.3% | 8.3% |
| 반대 행동 오분류 | 1 | 0 | 0 | 0 |
| 잘못된 행동 결정 | 1 | 0 | 0 | 0 |
| 규칙 판단 시간 평균 / P95 (ms) | 0.095 / 0.133 | 0.073 / 0.064 | 0.031 / 0.053 | 0.037 / 0.057 |

- 이전 버전의 '반대 행동' 1건: "이전 말고 다음으로 가"를 이전으로 판단.
- 이전 버전은 영상 명령을 서버에서 다루지 않았다(앱 정규식만). 그래서 영상 항목은 이전 버전에 불리하게 집계된다.
- 질문 문장은 이전 버전에서 GPT로 먼저 갔다. 가짜 GPT 때문에 no_action으로 집계됐고, 실제 GPT였다면 맞혔을 수 있다.
- 이후 holdout에서 남은 2건("이제 다음으로 가볼까", "다음 거 해도 될 것 같아")은 GPT 판단 대상이다. 실제 GPT가 next_step을 주면 확인 질문으로 이어진다. 이 결과는 측정하지 않았다.
- 판단 시간은 규칙만의 시간이다. STT·GPT·네트워크를 포함한 실제 응답 시간과 중복 실행 건수는 기기에서 재야 한다.

## 6. 남은 문제

- 실제 GPT 정확도, STT 원문 로그, 기기 응답 시간(평균·P95)은 DEV에서 따로 측정해야 한다.
- 영상이 열려 있으면 영상 명령 외 말은 무시된다(기존 동작 유지). 영상 보며 "다음"을 허용할지는 김아현 결정이 필요하다.
- 복합 명령은 첫 행동만 실행한다.
- STT 오인식("다 음", "담으로")은 띄어쓰기 수준만 대응한다.
- TTS 재인식 방지는 기존 장치(명령 처리 중 호출어 일시정지, 음성 재생 중 재개 안 함)를 그대로 쓴다. 이번에 바꾸지 않았다.
