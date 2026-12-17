import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/plan/cooking_plan_api.dart';

void main() {
  test('단계 예시 사진 주소는 API의 step-images 경로로만 만든다', () {
    final card = CookingTaskCard.fromJson({
      'task_id': 't1',
      'image_url': 'step-images/common/boil.jpg',
      'image_alt': '냄비에 물이 끓는 모습',
    });
    expect(card.imageUrl, endsWith('/v1/step-images/common/boil.jpg'));
    expect(card.imageAlt, '냄비에 물이 끓는 모습');
    for (final bad in [
      'https://example.com/x.jpg',
      'step-images/../catalog.json',
      'step-images/',
      42,
    ]) {
      expect(CookingTaskCard.stepImageUri(bad), isNull, reason: '$bad');
    }
  });

  test('손질 도움말을 현재 단계 문장과 인증으로 조회한다', () async {
    const instruction = '감자 & 당근을 깍둑썰어 주세요.';
    var calls = 0;
    final client = MockClient((request) async {
      expect(request.method, 'GET');
      expect(request.url.path, '/v1/preparation-help');
      expect(request.url.queryParameters['q'], instruction);
      expect(request.headers['Authorization'], 'Bearer test-token');
      if (++calls == 1) {
        expect(request.url.queryParameters['include_draft'], 'true');
        return http.Response(
          '{"error":{"code":"PREPARATION_PREVIEW_DISABLED"}}',
          403,
        );
      }
      expect(request.url.queryParameters['include_draft'], isNull);
      return http.Response(
        '{"items":[],"common":[{"help_id":"knife_parts"}]}',
        200,
      );
    });
    addTearDown(client.close);
    final api = CookingPlanApi(client: client, token: 'test-token');
    final response = await api.preparationHelp(instruction);
    expect(response['items'], isEmpty);
    expect(response['common'], [
      {'help_id': 'knife_parts'},
    ]);
    expect(calls, 2);
  });

  test('최종 STT 문장으로 서버 조리 의도를 조회한다', () async {
    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/v1/sessions/ses_test/voice-intent');
      expect(request.headers['Authorization'], 'Bearer test-token');
      expect(request.headers['Idempotency-Key'], isNull);
      expect(jsonDecode(request.body), {'text': '다음으로 넘어가자'});
      return http.Response('{"intent":"next_step"}', 200);
    });
    addTearDown(client.close);
    final api = CookingPlanApi(client: client, token: 'test-token');

    expect(
      await api.getVoiceIntent(sessionId: 'ses_test', text: '다음으로 넘어가자'),
      'next_step',
    );
  });

  test('조리 질문에서 현재 단계와 음성 인식 문장만 보내고 답변을 받는다', () async {
    var count = 0;
    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/v1/sessions/ses_test/questions');
      expect(request.headers['Authorization'], 'Bearer test-token');
      expect(request.headers['Idempotency-Key'], isNull);
      expect(jsonDecode(request.body), {
        'question': '다음엔 뭐 해야 해?',
        if (count == 0) 'task_id': 'task_current',
      });
      count++;
      return http.Response.bytes(
        utf8.encode(jsonEncode({'answer': '다음 단계', 'state_changed': false})),
        200,
      );
    });
    addTearDown(client.close);
    final api = CookingPlanApi(client: client, token: 'test-token');

    expect(
      await api.askQuestion(
        sessionId: 'ses_test',
        question: '다음엔 뭐 해야 해?',
        taskId: 'task_current',
      ),
      '다음 단계',
    );
    expect(
      await api.askQuestion(sessionId: 'ses_test', question: '다음엔 뭐 해야 해?'),
      '다음 단계',
    );
    expect(count, 2);
  });

  const requestKey = '12345678-1234-4abc-8abc-123456789abc';

  test('조리 상태 재촬영에 현재 단계, 계획 버전, 이전 작업을 보낸다', () async {
    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/v1/sessions/ses_test/photos');
      expect(request.headers['Authorization'], 'Bearer test-token');
      expect(request.headers['Idempotency-Key'], requestKey);
      final multipart = latin1.decode(request.bodyBytes);
      expect(multipart, contains('name="task_id"\r\n\r\ntask_1'));
      expect(multipart, contains('name="plan_version"\r\n\r\n4'));
      expect(multipart, contains('name="retake_of_job_id"\r\n\r\njob_before'));
      expect(multipart, contains('name="photo"; filename="meal.png"'));
      return http.Response('{"job_id":"job_after"}', 202);
    });
    addTearDown(client.close);

    final api = CookingPlanApi(client: client, token: 'test-token');
    expect(
      await api.submitPhoto(
        sessionId: 'ses_test',
        planVersion: 4,
        taskId: 'task_1',
        requestKey: requestKey,
        bytes: Uint8List.fromList([0x89, 0x50]),
        name: 'meal.png',
        mime: 'image/png',
        retakeOf: 'job_before',
      ),
      'job_after',
    );
  });

  test('선택한 메뉴와 취향을 전송하고 작업 번호를 읽는다', () async {
    const recipeId = 'rcp_curry_v1';

    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/v1/sessions');
      expect(request.headers['Authorization'], 'Bearer test-token');
      expect(request.headers['Idempotency-Key'], requestKey);
      expect(jsonDecode(request.body), {
        'recipe_ids': [recipeId],
        'servings': 2,
        'preferences': {
          recipeId: {'spicy': 'low', 'salt': 'normal'},
        },
        'appliance_ids': [],
      });

      return http.Response(
        '{"session_id":"ses_test","job_id":"job_test","state":"planning"}',
        202,
      );
    });
    addTearDown(client.close);

    final api = CookingPlanApi(client: client, token: 'test-token');
    final result = await api.createSession(
      recipeId: recipeId,
      servings: 2,
      spicy: 'low',
      salt: 'normal',
      requestKey: requestKey,
    );

    expect(result.sessionId, 'ses_test');
    expect(result.jobId, 'job_test');
  });

  test('맞춤 조리 계획 요청에 원본 인분을 함께 보낸다', () async {
    final client = MockClient((request) async {
      expect(jsonDecode(request.body), {
        'recipe_ids': ['rcp_curry'],
        'servings': 2,
        'guide_mode': 'detailed',
        'auto_generate': true,
        'base_servings': {'rcp_curry': 4},
        'preferences': {
          'rcp_curry': {'spicy': 'low', 'salt': 'normal'},
        },
        'appliance_ids': [],
      });
      return http.Response('{"session_id":"ses_d","job_id":"job_d"}', 202);
    });
    addTearDown(client.close);

    final api = CookingPlanApi(client: client, token: 'test-token');
    final result = await api.createMeal(
      recipeIds: ['rcp_curry'],
      servings: 2,
      spicy: 'low',
      salt: 'normal',
      requestKey: requestKey,
      applianceIds: const [],
      detailed: true,
      baseServings: const {'rcp_curry': 4},
    );
    expect(result.jobId, 'job_d');
  });

  test('중심온도 단계 완료에 측정값을 보내고 다음 확인 방식을 읽는다', () async {
    final client = MockClient((request) async {
      expect(request.url.path, '/v1/sessions/ses_d/events');
      expect(jsonDecode(request.body), {
        'type': 'task_completed',
        'plan_version': 2,
        'task_id': 'task_core',
        'event_id': 'evt_1',
        'measurement': {
          'temperature_c': 78.0,
          'held_sec': 65,
          'method': 'FOOD_THERMOMETER',
        },
      });
      return http.Response.bytes(
        utf8.encode(
          jsonEncode({
            'state': 'cooking',
            'plan_version': 2,
            'cooking_engine': 'agent',
            'tasks': [
              {'task_id': 'task_core', 'label': '중심온도 확인', 'state': 'done'},
              {'task_id': 'task_plate', 'label': '담기', 'state': 'active'},
            ],
            'cooking': {
              'current_actions': [
                {
                  'task_id': 'task_plate',
                  'required_confirmations': [
                    {'requires': 'TAP', 'instruction': '담기'},
                  ],
                },
              ],
            },
          }),
        ),
        200,
      );
    });
    addTearDown(client.close);

    final api = CookingPlanApi(client: client, token: 'test-token');
    final session = await api.completeTask(
      sessionId: 'ses_d',
      planVersion: 2,
      taskId: 'task_core',
      eventId: 'evt_1',
      requestKey: requestKey,
      measurement: (temperatureC: 78, heldSec: 65),
    );

    expect(session.requiredConfirmations.single['requires'], 'TAP');
  });

  test('완료된 작업을 확인하고 세션에서 조리 단계 정보를 읽는다', () async {
    final client = MockClient((request) async {
      expect(request.method, 'GET');
      expect(request.headers['Authorization'], 'Bearer test-token');

      switch (request.url.path) {
        case '/v1/jobs/job_test':
          return http.Response('{"status":"completed"}', 200);
        case '/v1/sessions/ses_test':
          return http.Response.bytes(
            utf8.encode(
              jsonEncode({
                'state': 'ready',
                'plan_version': 1,
                'tasks': [
                  {
                    'task_id': 'task_test',
                    'label': '연결 테스트용 확인 단계',
                    'state': 'pending',
                  },
                ],
              }),
            ),
            200,
          );
        default:
          throw StateError('예상하지 않은 요청 경로 ${request.url.path}');
      }
    });
    addTearDown(client.close);

    final api = CookingPlanApi(client: client, token: 'test-token');

    expect(await api.getJobStatus('job_test'), 'completed');

    final session = await api.getSession('ses_test');
    expect(session.state, 'ready');
    expect(session.planVersion, 1);
    expect(session.taskLabels, ['연결 테스트용 확인 단계']);
    expect(session.tasks.single.id, 'task_test');
    expect(session.tasks.single.state, 'pending');
  });

  test('조리 시작에 계획 버전을 보내고 진행 중인 단계를 읽는다', () async {
    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/v1/sessions/ses_test/start');
      expect(request.headers['Authorization'], 'Bearer test-token');
      expect(request.headers['Idempotency-Key'], requestKey);
      expect(jsonDecode(request.body), {'plan_version': 1});

      return http.Response.bytes(
        utf8.encode(
          jsonEncode({
            'state': 'cooking',
            'plan_version': 1,
            'tasks': [
              {
                'task_id': 'task_test',
                'label': '연결 테스트용 확인 단계',
                'state': 'active',
              },
            ],
          }),
        ),
        200,
      );
    });
    addTearDown(client.close);

    final api = CookingPlanApi(client: client, token: 'test-token');
    final session = await api.startSession(
      sessionId: 'ses_test',
      planVersion: 1,
      requestKey: requestKey,
    );

    expect(session.state, 'cooking');
    expect(session.tasks.single.id, 'task_test');
    expect(session.tasks.single.state, 'active');
  });

  test('단계 카드는 예상 시간과 맛 조절 메모를 읽는다', () {
    final card = CookingTaskCard.fromJson({
      'time_min_sec': 180,
      'time_max_sec': 300,
      'preference_notes': [
        {'preference': 'spicy', 'value': 'low', 'text': '고춧가루를 줄이세요.'},
        {'preference': 'salt', 'value': 'low', 'text': ' '},
      ],
    });
    expect(card.timeMinSec, 180);
    expect(card.timeMaxSec, 300);
    expect(card.preferenceNotes, ['고춧가루를 줄이세요.']);
    final empty = CookingTaskCard.fromJson({'time_min_sec': 0, 'time_max_sec': 'x'});
    expect(empty.timeMinSec, isNull);
    expect(empty.timeMaxSec, isNull);
    expect(empty.preferenceNotes, isEmpty);
  });

  test('조리 질문 답변의 도움말·그림·제안 동작을 읽는다', () {
    final answer = CookingAnswer.fromJson('깍둑썰기는 이렇게 해요.', {
      'help': {'help_id': 'dice', 'title': '깍둑썰기', 'description': '설명'},
      'image_url': 'https://example.com/dice.jpg',
      'suggested_event': {'type': 'task_completed', 'task_id': 't'},
    });
    expect(answer.help?['title'], '깍둑썰기');
    expect(answer.imageUrl, 'https://example.com/dice.jpg');
    expect(answer.suggestedEvent, 'task_completed');
    final plain = CookingAnswer.fromJson('답', {
      'image_url': 'http://example.com/x.jpg',
      'suggested_event': {'type': 'abort'},
    });
    expect(plain.help, isNull);
    expect(plain.imageUrl, isNull);
    expect(plain.suggestedEvent, isNull);
  });

  test('단계 타이머 도달을 이벤트로 보낸다', () async {
    late Map<String, dynamic> sent;
    final client = MockClient((request) async {
      expect(request.url.path, '/v1/sessions/ses_test/events');
      expect(request.headers['Idempotency-Key'], 'timer-key');
      sent = jsonDecode(request.body) as Map<String, dynamic>;
      return http.Response.bytes(
        utf8.encode(jsonEncode({
          'session_id': 'ses_test',
          'state': 'cooking',
          'plan_version': 4,
          'recipe_ids': ['r'],
          'tasks': [
            {'task_id': 'task_test', 'recipe_id': 'r', 'label': '볶기', 'state': 'active'},
          ],
        })),
        200,
      );
    });
    addTearDown(client.close);
    final api = CookingPlanApi(client: client, token: 'test-token');
    final session = await api.sendTimerElapsed(
      sessionId: 'ses_test',
      planVersion: 3,
      taskId: 'task_test',
      eventId: 'event-1',
      requestKey: 'timer-key',
    );
    expect(sent, {
      'type': 'timer_elapsed',
      'plan_version': 3,
      'task_id': 'task_test',
      'event_id': 'event-1',
    });
    expect(session.planVersion, 4);
  });

  test('단계 카드는 참고 영상의 이 단계 장면을 읽는다', () {
    final card = CookingTaskCard.fromJson({
      'video_url': 'https://www.youtube.com/watch?v=abcdefghijk',
      'video_start_sec': 30,
      'video_end_sec': 95,
    });
    expect(card.videoUrl, 'https://www.youtube.com/watch?v=abcdefghijk');
    expect(card.videoStartSec, 30);
    expect(card.videoEndSec, 95);
    final bad = CookingTaskCard.fromJson({
      'video_url': 'http://x',
      'video_start_sec': -1,
    });
    expect(bad.videoUrl, isNull);
    expect(bad.videoStartSec, isNull);
  });

  test('고른 참고 영상의 단계 장면 찾기를 요청한다', () async {
    final client = MockClient((request) async {
      expect(request.url.path, '/v1/sessions/ses_test/video-links');
      expect(request.headers['Idempotency-Key'], 'video-key');
      expect(jsonDecode(request.body), {
        'recipe_id': 'r1',
        'url': 'https://www.youtube.com/watch?v=abcdefghijk',
      });
      return http.Response.bytes(
        utf8.encode(jsonEncode({'job_id': 'job_v', 'session_id': 'ses_test', 'plan_version': 2})),
        202,
      );
    });
    addTearDown(client.close);
    final api = CookingPlanApi(client: client, token: 'test-token');
    expect(
      await api.requestVideoLinks(
        sessionId: 'ses_test',
        recipeId: 'r1',
        url: 'https://www.youtube.com/watch?v=abcdefghijk',
        requestKey: 'video-key',
      ),
      'job_v',
    );
  });
}
