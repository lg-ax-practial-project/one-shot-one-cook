import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/prototype/prototype_flow.dart';
import 'package:onecook/share/menu_recognition_api.dart';

void main() {
  test('Agent 조리의 안전 단계는 명시적 확인과 온도 측정값을 받은 뒤에만 완료를 보낸다', () async {
    final events = <Map<String, dynamic>>[];
    String? storedVideos;
    final questionRequested = Completer<void>();
    final answerReleased = Completer<void>();
    var step = 0;
    const steps = [
      ('wash', 'SAFETY_CONFIRMATION', '칼·도마를 세척·소독하세요.'),
      ('core', 'MEASUREMENT', '중심온도 75℃ 이상을 60초 이상 유지했는지 재세요.'),
      ('serve', 'TAP', '그릇에 담으세요.'),
    ];
    Map<String, Object?> session() => {
      'state': 'cooking',
      'plan_version': 10 + step,
      'guide_mode': 'detailed',
      'cooking_engine': 'agent',
      'recipe_ids': ['MF-8-v1'],
      'planning_result': {
        'plan': {
          'recipes': [
            {'recipe_id': 'MF-8-v1', 'title': '카레라이스'},
          ],
        },
      },
      'tasks': [
        for (final (index, (id, _, label)) in steps.indexed)
          {
            'task_id': id,
            'label': label,
            if (id == 'wash') ...{
              'title': '  세척·소독  ',
              'ingredients': [
                {'name': '소금', 'amount_text': '1g'},
                {'name': '소금', 'amount_text': '1g'},
                {'name': '물', 'amount_text': null},
              ],
            },
            if (id == 'core') ...{'title': ' ', 'ingredients': null},
            'state': index < step
                ? 'done'
                : index == step
                ? 'active'
                : 'pending',
          },
      ],
      'cooking': {
        'schema_version': 'agent-cooking-view/v1',
        'current_actions': [
          if (step < steps.length)
            {
              'task_id': steps[step].$1,
              'required_confirmations': [
                {
                  'requires': steps[step].$2,
                  'instruction': steps[step].$3,
                  'code': 'X',
                  'check_id': 'c',
                },
              ],
            },
        ],
      },
    };
    final client = MockClient((request) async {
      final body = switch ((request.method, request.url.path)) {
        ('GET', '/v1/me') => {
          'user_id': 'user-test',
          'active_session_id': 'agent-session',
          'consent': {
            'items': {'privacy': true},
          },
        },
        ('GET', '/v1/recipes') => {'items': [], 'suggestions': []},
        ('GET', '/v1/sessions/agent-session') => session(),
        ('POST', '/v1/sessions/agent-session/voice-intent') => {
          'intent': 'cooking_question',
        },
        ('POST', '/v1/sessions/agent-session/questions') => await () async {
          questionRequested.complete();
          await answerReleased.future;
          return {'answer': 'Next step', 'state_changed': false};
        }(),
        ('POST', '/v1/sessions/agent-session/events') => () {
          final event = jsonDecode(request.body) as Map<String, dynamic>;
          events.add(event);
          step += 1;
          return session();
        }(),
        _ => throw StateError('Unexpected request to $request'),
      };
      return http.Response.bytes(utf8.encode(jsonEncode(body)), 200);
    });
    addTearDown(client.close);
    final flow = PrototypeFlow(
      client: client,
      readGuestToken: () => 'guest_test',
      readVideoSelection: () => storedVideos,
      writeVideoSelection: (value) {
        storedVideos = value;
      },
    );
    addTearDown(flow.dispose);
    var id = 0;
    Future<Map<String, dynamic>> request(
      String action, [
      Map<String, Object?> data = const {},
    ]) async {
      final reply = await flow.handle(
        jsonEncode({
          'channel': 'oneCookRequest',
          'id': ++id,
          'action': action,
          'data': data,
        }),
      );
      return (jsonDecode(reply!) as Map<String, dynamic>)['data']
          as Map<String, dynamic>;
    }

    await request('restoreGuest');
    final resumed = await request('resume');
    expect(resumed['shown'], 'wash');
    expect(resumed['recipes'], [
      {'id': 'MF-8-v1', 'label': '카레라이스'},
    ]);

    final tasks = (resumed['tasks'] as List).cast<Map<String, dynamic>>();
    expect(tasks[0]['title'], '세척·소독');
    expect(tasks[0]['ingredients'], [
      {'name': '소금', 'amount_text': '1g'},
      {'name': '물', 'amount_text': null},
    ]);
    for (final task in tasks.skip(1)) {
      expect(task.containsKey('title'), isFalse);
      expect(task.containsKey('ingredients'), isFalse);
    }

    const video = {
      'recipeId': 'MF-8-v1',
      'url': 'https://www.youtube.com/watch?v=M7lc1UVf-VE',
      'title': 'Reference video',
    };
    await request('saveSessionVideos', {
      'sessionId': 'agent-session',
      'videos': [
        video,
        {...video, 'recipeId': 'different-recipe'},
      ],
    });
    expect(storedVideos, isNotNull);
    expect(await request('readSessionVideos', {'sessionId': 'other-session'}), {
      'videos': [],
    });
    expect(await request('readSessionVideos', {'sessionId': 'agent-session'}), {
      'videos': [video],
    });
    await request('saveSessionVideos', {
      'sessionId': 'agent-session',
      'videos': [],
    });
    expect(await request('readSessionVideos', {'sessionId': 'agent-session'}), {
      'videos': [],
    });

    final pendingQuestion = request('wakeCommand', {'text': 'Next step?'});
    await questionRequested.future;
    await request('stopVoice');
    answerReleased.complete();
    expect(await pendingQuestion, isEmpty);

    final ask = await request('next');
    expect(ask['confirmation'], {
      'kind': 'SAFETY_CONFIRMATION',
      'instruction': '칼·도마를 세척·소독하세요.',
    });
    expect(events, isEmpty);
    await request('next', {'safetyConfirmed': true});
    expect(events.single['safety_confirmed'], isTrue);

    final measure = await request('next');
    expect(measure['confirmation']['kind'], 'MEASUREMENT');
    expect(events, hasLength(1));
    await request('next', {
      'measurement': {'temperatureC': 78.5, 'heldSec': 60},
    });
    expect(events.last['measurement'], {
      'temperature_c': 78.5,
      'held_sec': 60,
      'method': 'FOOD_THERMOMETER',
    });
    expect(events.last.containsKey('safety_confirmed'), isFalse);

    final served = await request('next');
    expect(served.containsKey('confirmation'), isFalse);
    expect(events, hasLength(3));
  });

  test('공유 영상 결과의 같은 메뉴 후보와 차이 안내를 읽는다', () async {
    final client = MockClient(
      (_) async => http.Response.bytes(
        utf8.encode(
          jsonEncode({
            'status': 'completed',
            'result': {
              'source': 'gemini-video',
              'detected_ingredients': [],
              'recipe_ids': ['karaage-1', 'MF-8-v1'],
              'next_action': 'confirm_menu',
              'dish_name': '치킨 가라아게 카레',
              'candidates': [
                {'recipe_id': 'karaage-1', 'title': '치킨 가라아게'},
                {'recipe_id': 'MF-8-v1', 'title': '카레라이스'},
              ],
              'lookup_basis': 'COMPONENT_DISHES',
              'notice': 'DB 레시피는 영상과 다를 수 있어요.',
            },
          }),
        ),
        200,
      ),
    );
    addTearDown(client.close);
    final job = await MenuRecognitionApi(
      client: client,
      token: 'test-only',
    ).getJob('job-1');
    expect(job.candidateTitles, {'karaage-1': '치킨 가라아게', 'MF-8-v1': '카레라이스'});
    expect(job.notice, 'DB 레시피는 영상과 다를 수 있어요.');
    expect(job.dishName, '치킨 가라아게 카레');
  });
}
