import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/prototype/prototype_flow.dart';

void main() {
  test('홈에서 가전 목록을 읽는 동안에도 바로 메뉴를 검색할 수 있다', () async {
    final load = Completer<void>();
    final calls = <String>[];
    final client = MockClient((request) async {
      final path = request.url.path;
      calls.add(path);
      if (path == '/v1/me') {
        return http.Response(
          jsonEncode({
            'user_id': 'user-test',
            'appliance_ids': [],
            'consent': {
              'items': {'privacy': true},
            },
          }),
          200,
        );
      }
      if (path != '/v1/catalog/recipes') await load.future;
      return http.Response('{"items":[]}', 200);
    });
    final flow = PrototypeFlow(
      client: client,
      readGuestToken: () => 'test-token',
    );
    addTearDown(flow.dispose);
    var id = 0;
    Future<Map<String, dynamic>> action(
      String name, [
      Map<String, String> data = const {},
    ]) async {
      final reply = await flow.handle(
        jsonEncode({
          'channel': 'oneCookRequest',
          'id': ++id,
          'action': name,
          'data': data,
        }),
      );
      return jsonDecode(reply!) as Map<String, dynamic>;
    }

    expect((await action('restoreGuest'))['data']['restored'], true);
    final appliances = action('userAppliances');
    final models = action('applianceModels');
    final result = await action('searchMenu', {'query': '카레'});
    load.complete();
    for (final reply in [result, await appliances, await models]) {
      expect(reply['error'], isNull);
      expect(reply['data']['items'], isEmpty);
    }
    expect(
      calls,
      containsAll([
        '/v1/user-appliances',
        '/v1/appliance-models',
        '/v1/catalog/recipes',
      ]),
    );
  });

  test('단계 그림 확인은 다른 요청을 막지 않고 막히지도 않는다', () async {
    final load = Completer<void>();
    final client = MockClient((request) async {
      if (request.url.path == '/v1/me') {
        return http.Response(
          jsonEncode({
            'user_id': 'user-test',
            'appliance_ids': [],
            'consent': {
              'items': {'privacy': true},
            },
          }),
          200,
        );
      }
      await load.future;
      return http.Response('{"items":[]}', 200);
    });
    final flow = PrototypeFlow(client: client, readGuestToken: () => 'test-token');
    addTearDown(flow.dispose);
    var id = 0;
    Future<Map<String, dynamic>> action(
      String name, [
      Map<String, String> data = const {},
    ]) async {
      final reply = await flow.handle(
        jsonEncode({
          'channel': 'oneCookRequest',
          'id': ++id,
          'action': name,
          'data': data,
        }),
      );
      return jsonDecode(reply!) as Map<String, dynamic>;
    }

    expect((await action('restoreGuest'))['data']['restored'], true);
    // A request holds the single-request lock (as a step move would) ...
    final search = action('searchMenu', {'query': '카레'});
    // ... and the picture poll and focus call still answer instead of being refused.
    final poll = await action('stepImages', {'sessionId': 'other'});
    final focus = await action('stepImageFocus', {'sessionId': 'other', 'taskId': 't1'});
    expect(poll['error'], isNull);
    expect(poll['data']['tasks'], isEmpty);
    expect(focus['error'], isNull);
    expect(focus['data']['ok'], isFalse);
    // P0 TASK 2: the step-scene request and its result poll answer beside a held request too.
    final scenes = await action('referenceVideoJob', {'sessionId': 'other', 'jobId': 'j1'});
    final link = await action('linkVideo', {'recipeId': 'r1', 'url': 'https://youtu.be/CB65iFGgqhw'});
    expect(scenes['error'], isNull);
    expect(scenes['data']['status'], 'failed');
    expect(link['error'], isNull);
    expect(link['data']['linked'], isFalse);
    load.complete();
    expect((await search)['error'], isNull);
  });

  test('문장과 조건은 문장 분석으로, 메뉴 이름은 제목 검색으로 보낸다', () {
    for (final text in ['닭고기로 안 매운 요리', '땅콩 알레르기 있어', '감자, 양파', '두부로 뭐 해먹지']) {
      expect(isMenuSentence(text), isTrue, reason: text);
    }
    for (final text in ['카레라이스', '치킨 가라아게', '된장찌개']) {
      expect(isMenuSentence(text), isFalse, reason: text);
    }
  });
  test('상세 계획으로 만든 요리는 조리 이력에 레시피 이름으로 보인다', () async {
    final client = MockClient((request) async {
      switch (request.url.path) {
        case '/v1/me':
          return http.Response(
            jsonEncode({
              'user_id': 'user-test',
              'active_session_id': null,
              'appliance_ids': [],
              'consent': {
                'items': {'privacy': true, 'history_storage': true},
              },
            }),
            200,
          );
        case '/v1/sessions':
          return http.Response(
            jsonEncode({
              'items': [
                {'session_id': 'ses_d', 'saved_at': '2026-12-10T04:00:00Z'},
              ],
            }),
            200,
          );
        case '/v1/recipes':
          return http.Response(jsonEncode({'items': []}), 200);
        case '/v1/sessions/ses_d':
          return http.Response.bytes(
            utf8.encode(
              jsonEncode({
                'state': 'saved',
                'plan_version': 5,
                'guide_mode': 'detailed',
                'recipe_ids': ['MF-8-v1'],
                'tasks': [],
                'planning_result': {
                  'plan': {
                    'recipes': [
                      {'recipe_id': 'MF-8-v1', 'title': '카레라이스'},
                    ],
                  },
                },
              }),
            ),
            200,
          );
      }
      fail('unexpected ${request.url.path}');
    });
    final flow = PrototypeFlow(
      client: client,
      readGuestToken: () => 'guest_test',
    );
    addTearDown(flow.dispose);
    await flow.handle(
      jsonEncode({
        'channel': 'oneCookRequest',
        'id': 1,
        'action': 'restoreGuest',
        'data': {},
      }),
    );
    final reply = await flow.handle(
      jsonEncode({
        'channel': 'oneCookRequest',
        'id': 2,
        'action': 'history',
        'data': {},
      }),
    );
    expect(jsonDecode(reply!)['error'], isNull);
    final item = (jsonDecode(reply)['data']['items'] as List).single;
    expect((item['recipes'] as List).single['label'], '카레라이스');
  });
  for (final state in ['expired', 'ready', 'cooking', 'planning']) {
    test('브라우저 체험을 복구하고 조리 중인 세션만 이어서 열 수 있다 ($state)', () async {
      final expired = state == 'expired';
      final writes = <String?>[];
      final client = MockClient((request) async {
        expect(request.headers['Authorization'], 'Bearer guest_test');
        if (request.url.path == '/v1/sessions/active-session') {
          expect(expired, isFalse);
          return http.Response(
            jsonEncode({'state': state, 'plan_version': 1, 'tasks': []}),
            200,
          );
        }
        expect(request.url.path, '/v1/me');
        if (expired) return http.Response('', 401);
        return http.Response(
          jsonEncode({
            'user_id': 'user-test',
            'active_session_id': 'active-session',
            'appliance_ids': ['app_oven_01'],
            'consent': {
              'items': {'privacy': true, 'history_storage': true},
            },
          }),
          200,
        );
      });
      final flow = PrototypeFlow(
        client: client,
        readGuestToken: () => 'guest_test',
        writeGuestToken: writes.add,
      );
      addTearDown(flow.dispose);
      final reply = await flow.handle(
        jsonEncode({
          'channel': 'oneCookRequest',
          'id': 1,
          'action': 'restoreGuest',
          'data': {},
        }),
      );
      final data = jsonDecode(reply!)['data'];
      expect(data['restored'], !expired);
      expect(writes, expired ? [null] : isEmpty);
      if (!expired) {
        expect(data['hasActiveSession'], isTrue);
        expect(data['canResumeCooking'], state == 'cooking');
        expect(data['appliances'], ['app_oven_01']);
      }
    });
  }

  test('이어 하기는 같은 레시피의 서버 진행 단계로 복귀한다', () async {
    var state = 'cooking';
    var completed = false;
    var allDone = false;
    Map<String, Object?> session() => {
      'state': state,
      'plan_version': completed ? 4 : 3,
      'guide_mode': 'reference',
      'recipe_title': '카레라이스',
      'recipe_ids': ['reference-curry'],
      'tasks': [
        {'task_id': 'prep', 'label': '채소를 썰어요.', 'state': 'done'},
        {
          'task_id': 'cook',
          'label': '카레를 끓여요.',
          'state': completed ? 'done' : 'active',
        },
        {
          'task_id': 'serve',
          'label': '카레를 담아요.',
          'state': allDone ? 'done' : (completed ? 'active' : 'pending'),
        },
      ],
    };
    final client = MockClient((request) async {
      expect(request.headers['Authorization'], 'Bearer guest_test');
      final body = switch ((request.method, request.url.path)) {
        ('GET', '/v1/me') => {
          'user_id': 'user-test',
          'active_session_id': 'active-session',
          'consent': {
            'items': {'privacy': true},
          },
        },
        ('GET', '/v1/sessions/active-session') => session(),
        ('POST', '/v1/sessions/active-session/events') => () {
          final body = jsonDecode(request.body) as Map<String, dynamic>;
          expect(body['type'], 'task_completed');
          expect(body['task_id'], 'cook');
          expect(body['plan_version'], 3);
          completed = true;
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

    expect((await request('restoreGuest'))['canResumeCooking'], isTrue);
    expect((await request('resume'))['shown'], 'cook');
    expect((await request('previous'))['shown'], 'prep');

    final resumed = await request('resume');
    expect(resumed['sessionId'], 'active-session');
    expect(resumed['recipes'], [
      {'id': 'reference-curry', 'label': '카레라이스'},
    ]);
    expect(resumed['shown'], 'cook');
    expect(resumed['reviewing'], isFalse);

    final advanced = await request('wakeCommand', {'text': '다음으로 넘어가자'});
    expect(advanced['progress']['shown'], 'serve');
    expect(completed, isTrue);
    allDone = true;
    expect((await request('resume'))['shown'], isNull);
    final reviewed = await request('previous');
    expect(reviewed['shown'], 'serve');
    expect(reviewed['reviewing'], isTrue);
    final summary = await request('next');
    expect(summary['shown'], isNull);
    expect(summary['reviewing'], isFalse);

    state = 'finished';
    expect((await request('resume'))['activeSessionState'], isNull);
  });

  test('새로 하기는 취소 실패 시 조리를 유지하고 성공 후 새 계획을 만들 수 있다', () async {
    var state = 'cooking';
    final cancelKeys = <String>[];
    final client = MockClient((request) async {
      expect(request.headers['Authorization'], 'Bearer guest_test');
      http.Response json(Object body, [int status = 200]) =>
          http.Response.bytes(utf8.encode(jsonEncode(body)), status);
      switch ((request.method, request.url.path)) {
        case ('GET', '/v1/me'):
          return json({
            'user_id': 'guest_test',
            'active_session_id': 'old-session',
            'consent': {
              'items': {'privacy': true},
            },
          });
        case ('GET', '/v1/sessions/old-session'):
          return json({
            'state': state,
            'plan_version': 3,
            'guide_mode': 'reference',
            'recipe_ids': ['reference-curry'],
            'tasks': [
              {'task_id': 'cook', 'label': '카레를 끓여요.', 'state': 'active'},
            ],
          });
        case ('POST', '/v1/sessions/old-session/cancel'):
          expect(jsonDecode(request.body), {
            'plan_version': 3,
            'reason': 'user_stop',
          });
          cancelKeys.add(request.headers['Idempotency-Key']!);
          if (cancelKeys.length == 1) return json({}, 503);
          state = 'cancelled';
          return json({'state': state});
        case ('GET', '/v1/catalog/recipes'):
          return json({
            'items': [
              {
                'recipe_id': 'reference-curry',
                'title': '카레',
                'steps': [
                  {'instruction': '끓여요.'},
                ],
              },
            ],
          });
        case ('POST', '/v1/sessions'):
          expect(state, 'cancelled');
          return json({'session_id': 'new-session', 'job_id': 'new-job'}, 202);
        case ('GET', '/v1/jobs/new-job'):
          return json({'status': 'completed'});
        case ('GET', '/v1/sessions/new-session'):
          return json({
            'state': 'ready',
            'plan_version': 1,
            'guide_mode': 'reference',
            'recipe_ids': ['reference-curry'],
            'tasks': [
              {'task_id': 'prep', 'label': '채소를 썰어요.', 'state': 'pending'},
            ],
          });
        default:
          throw StateError('Unexpected request to $request');
      }
    });
    addTearDown(client.close);
    final flow = PrototypeFlow(
      client: client,
      readGuestToken: () => 'guest_test',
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
      return jsonDecode(reply!) as Map<String, dynamic>;
    }

    expect(
      (await request('restoreGuest'))['data']['activeSessionState'],
      'cooking',
    );
    await request('referenceRecipes', {'query': '카레'});
    const selection = {'recipeId': 'reference-curry'};
    expect(
      (await request(
        'createReferencePlan',
        selection,
      ))['data']['activeSessionState'],
      'cooking',
    );
    expect(cancelKeys, isEmpty);
    expect((await request('restartCooking'))['error'], contains('503'));
    expect((await request('resume'))['data']['shown'], 'cook');
    expect((await request('restartCooking'))['data']['cancelled'], isTrue);
    expect(cancelKeys, hasLength(2));
    expect(cancelKeys.first, cancelKeys.last);
    expect(
      (await request('createReferencePlan', selection))['data']['sessionId'],
      'new-session',
    );
  });

  for (final (status, canStart) in [
    ('READY', true),
    ('READY', false),
    ('LIMITED', false),
    ('BLOCKED', false),
  ]) {
    test('상세 조리 계획 $status를 시작 허용 여부($canStart)에 맞게 처리한다', () async {
      final preview = {
        'contract_version': 'planning-3.0',
        'plan_status': status,
        'start_allowed': canStart,
        'plan': {'target_servings': 2, 'execution_ready': status == 'READY'},
      };
      final withAppliance = status == 'READY' && !canStart;
      final registered = {
        'appliance_id': 'registered-123',
        'model_code': 'BEF3WBQT',
        'display_name': 'LG 인덕션',
        'appliance_type': 'induction',
        'connection': 'not_connected',
      };
      final requests = <String>[];
      final client = MockClient((request) async {
        http.Response json(Object body, [int status = 200]) =>
            http.Response.bytes(utf8.encode(jsonEncode(body)), status);
        requests.add('${request.method} ${request.url.path}');
        switch ((request.method, request.url.path)) {
          case ('GET', '/v1/me'):
            return json({
              'user_id': 'guest_test',
              'appliance_ids': [],
              'consent': {
                'items': {'privacy': true},
              },
            });
          case ('GET', '/v1/appliance-models'):
            return json({
              'items': [
                {
                  'model_code': 'BEF3WBQT',
                  'display_name': 'LG 인덕션',
                  'appliance_type': 'induction',
                },
              ],
            });
          case ('GET', '/v1/user-appliances'):
            return json({'items': []});
          case ('POST', '/v1/user-appliances'):
            expect(request.headers['Authorization'], 'Bearer guest_test');
            expect(request.headers['Idempotency-Key'], isNotEmpty);
            expect(jsonDecode(request.body), {
              'model_code': 'BEF3WBQT',
              'source': 'catalog',
            });
            return json(registered, 201);
          case ('GET', '/v1/catalog/recipes'):
            return json({
              'items': [
                {
                  'recipe_id': 'MF-8-v1',
                  'title': '카레라이스',
                  'steps': [
                    {'instruction': '끓여요.'},
                  ],
                },
              ],
            });
          case ('POST', '/v1/sessions'):
            expect(jsonDecode(request.body), {
              'recipe_ids': ['MF-8-v1'],
              'servings': 2,
              'guide_mode': 'detailed',
              'auto_generate': true,
              'preferences': {
                'MF-8-v1': {'spicy': 'low', 'salt': 'normal'},
              },
              'appliance_ids': withAppliance ? ['registered-123'] : [],
            });
            return json({
              'session_id': 'ses_preview',
              'job_id': 'job_preview',
            }, 202);
          case ('GET', '/v1/jobs/job_preview'):
            return json({'status': 'completed'});
          case ('POST', '/v1/sessions/ses_preview/start'):
            expect(canStart, isTrue);
            expect(jsonDecode(request.body), {'plan_version': 1});
            return json({
              'state': 'cooking',
              'plan_version': 2,
              'tasks': [
                {'task_id': 'task_1', 'label': '끓여요.', 'state': 'active'},
              ],
              'planning_result': preview,
            });
          case ('GET', '/v1/sessions/ses_preview'):
            return json({
              'state': canStart ? 'ready' : 'plan_failed',
              'plan_version': 1,
              'tasks': [
                if (canStart)
                  {'task_id': 'task_1', 'label': '끓여요.', 'state': 'pending'},
              ],
              'planning_result': preview,
            });
          case ('POST', '/v1/sessions/ses_preview/cancel'):
            return json({'state': 'cancelled'});
          default:
            throw StateError('Unexpected request to $request');
        }
      });
      addTearDown(client.close);
      final flow = PrototypeFlow(
        client: client,
        readGuestToken: () => 'guest_test',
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
        return jsonDecode(reply!) as Map<String, dynamic>;
      }

      final restored = await request('restoreGuest');
      expect(restored['data']['restored'], isTrue);
      expect(restored['data']['appliances'], isEmpty);
      expect((await request('userAppliances'))['data']['items'], isEmpty);
      String? selectedId;
      if (withAppliance) {
        expect(
          (await request(
            'applianceModels',
          ))['data']['items'].single['model_code'],
          'BEF3WBQT',
        );
        final result = await request('registerAppliance', {
          'modelCode': ' bef3wbqt ',
        });
        expect(result['data']['item'], registered);
        selectedId = result['data']['item']['appliance_id'] as String;
      }
      await request('referenceRecipes', {'query': '카레라이스'});
      final result = await request('createDetailedPlan', {
        'recipes': ['MF-8-v1'],
        'servings': 2,
        'spicy': 'low',
        'salt': 'normal',
        'appliances': [?selectedId],
      });
      if (canStart) {
        expect(result['data']['state'], 'ready');
        expect(result['data']['detailedPlan'], preview);
        expect(requests.last, 'GET /v1/sessions/ses_preview');
        final started = await request('start');
        expect(started['data']['state'], 'cooking');
        expect(started['data']['active'], 'task_1');
        expect(started['data']['photoAllowed'], isFalse);
        expect(requests.last, 'POST /v1/sessions/ses_preview/start');
        return;
      }
      expect(result['data'], {'planningPreview': preview});
      expect(requests.last, 'POST /v1/sessions/ses_preview/cancel');
    });
  }

  test('기준 레시피의 상태 확인은 현재 단계의 사진을 제출하고 재촬영 결과를 읽는다', () async {
    const sessionPath = '/v1/sessions/reference-session';
    var captures = 0;
    var uploads = 0;
    var version = 2;
    final uploadKeys = <String>{};
    Map<String, Object?> session() => {
      'state': 'cooking',
      'guide_mode': 'reference',
      'recipe_title': '카레라이스',
      'recipe_ids': ['reference-curry'],
      'plan_version': version,
      'tasks': [
        {
          'task_id': 'cook',
          'label': '소스를 끓여요.',
          'state': 'active',
          'photo_allowed': false,
        },
        {'task_id': 'serve', 'label': '밥에 소스를 얹어요.', 'state': 'pending'},
      ],
    };
    final client = MockClient((request) async {
      expect(request.headers['Authorization'], 'Bearer guest_test');
      http.Response json(Object body, [int status = 200]) =>
          http.Response.bytes(utf8.encode(jsonEncode(body)), status);
      switch ((request.method, request.url.path)) {
        case ('GET', '/v1/me'):
          return json({
            'user_id': 'guest_test',
            'active_session_id': 'reference-session',
            'consent': {
              'items': {'privacy': true},
            },
          });
        case ('GET', sessionPath):
          return json(session());
        case ('POST', '$sessionPath/photos'):
          final multipart = request.body;
          final key = request.headers['Idempotency-Key']!;
          expect(uploadKeys.add(key), isTrue);
          expect(multipart, contains('name="task_id"\r\n\r\ncook'));
          expect(multipart, contains('name="plan_version"\r\n\r\n$version'));
          expect(multipart, contains('name="photo"'));
          if (uploads == 0) {
            expect(multipart, isNot(contains('retake_of_job_id')));
          } else {
            expect(
              multipart,
              contains('name="retake_of_job_id"\r\n\r\nphoto-1'),
            );
          }
          return json({'job_id': 'photo-${++uploads}'}, 202);
        case ('GET', '/v1/jobs/photo-1'):
          version = 3;
          return json({
            'status': 'completed',
            'result': {
              'judgement': 'UNKNOWN',
              'next_action': 'RETAKE',
              'unknown_reason': 'BLUR',
              'message': '사진이 흐려요. 다시 찍어 주세요.',
            },
          });
        case ('GET', '/v1/jobs/photo-2'):
          version = 4;
          return json({
            'status': 'completed',
            'result': {
              'judgement': 'UNKNOWN',
              'next_action': 'MEASURE',
              'message': '표면에 작은 기포가 보여요. 완료 조건을 직접 확인해 주세요.',
            },
          });
        case ('POST', '$sessionPath/events'):
          final body = jsonDecode(request.body) as Map<String, dynamic>;
          expect(body['type'], 'photo_result_acknowledged');
          expect(body['job_id'], 'photo-2');
          expect(body['plan_version'], 4);
          return json(session());
        default:
          throw StateError('Unexpected request to $request');
      }
    });
    addTearDown(client.close);
    final flow = PrototypeFlow(
      client: client,
      readGuestToken: () => 'guest_test',
      captureTaskPhoto: () async =>
          Uint8List.fromList(utf8.encode('photo-${++captures}')),
    );
    addTearDown(flow.dispose);
    var id = 0;
    Future<Map<String, dynamic>> request(String action) async {
      final reply = await flow.handle(
        jsonEncode({
          'channel': 'oneCookRequest',
          'id': ++id,
          'action': action,
          'data': {},
        }),
      );
      final result = jsonDecode(reply!) as Map<String, dynamic>;
      expect(result['error'], isNull);
      return result['data'] as Map<String, dynamic>;
    }

    await request('restoreGuest');
    final resumed = await request('resume');
    expect(resumed['reference'], isTrue);
    expect(resumed['photoAllowed'], isTrue);
    final first = await request('photoTask');
    expect(first['next_action'], 'RETAKE');
    expect(first['unknown_reason'], 'BLUR');
    final retake = await request('photoTask');
    expect(retake['retakeCount'], 1);
    expect(retake['next_action'], 'MEASURE');
    expect(retake['message'], contains('작은 기포'));
    expect(
      retake['photo'],
      'data:image/jpeg;base64,${base64Encode(utf8.encode('photo-2'))}',
    );
    expect((await request('photoDone'))['shown'], 'cook');
    expect(captures, 2);
  });

  test('계획 생성 실패에서 서버 오류 코드와 작업 ID를 안내한다', () async {
    final client = MockClient((request) async {
      final (status, body) = switch (request.url.path) {
        '/v1/me' => (
          200,
          {
            'user_id': 'demo',
            'consent': {
              'items': {'privacy': true},
            },
          },
        ),
        '/v1/me/consents' => (201, {'version': 'v1'}),
        '/v1/catalog/recipes' => (
          200,
          {
            'items': [
              {
                'recipe_id': 'reference-curry',
                'title': '카레라이스',
                'steps': [
                  {'instruction': '끓여요.'},
                ],
              },
            ],
          },
        ),
        '/v1/sessions' => (
          202,
          {'session_id': 'test-session', 'job_id': 'test-job'},
        ),
        '/v1/jobs/test-job' => (
          200,
          {
            'status': 'failed',
            'error': {'code': 'AGENT_CONTRACT_ERROR'},
          },
        ),
        '/v1/sessions/test-session' => (
          200,
          {'state': 'plan_failed', 'plan_version': 1, 'tasks': []},
        ),
        '/v1/sessions/test-session/cancel' => (
          503,
          {
            'error': {'code': 'QUEUE_UNAVAILABLE'},
          },
        ),
        _ => throw StateError('Unexpected request to $request'),
      };
      return http.Response.bytes(utf8.encode(jsonEncode(body)), status);
    });
    addTearDown(client.close);
    final flow = PrototypeFlow(client: client, useProxy: true);
    addTearDown(flow.dispose);
    var id = 0;
    Future<Map<String, dynamic>> request(
      String action,
      Map<String, Object?> data,
    ) async {
      final reply = await flow.handle(
        jsonEncode({
          'channel': 'oneCookRequest',
          'id': ++id,
          'action': action,
          'data': data,
        }),
      );
      return jsonDecode(reply!) as Map<String, dynamic>;
    }

    expect((await request('consent', {'privacy': true}))['error'], isNull);
    expect(
      (await request('referenceRecipes', {'query': '카레'}))['error'],
      isNull,
    );
    final failed = await request('createReferencePlan', {
      'recipeId': 'reference-curry',
    });
    expect(failed['error'], contains('AGENT_CONTRACT_ERROR'));
    expect(failed['error'], contains('작업 ID · test-job'));
  });

  test('동의를 저장한 뒤 선택한 음식 사진과 서버 메뉴 후보를 연결한다', () async {
    final calls = <String>[];
    const image =
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMB/azCz2UAAAAASUVORK5CYII=';
    final client = MockClient((request) async {
      final path = request.url.path;
      calls.add(path);
      http.Response json(Object value, [int status = 200]) =>
          http.Response.bytes(utf8.encode(jsonEncode(value)), status);
      if (path != '/v1/guest-tokens') {
        expect(request.headers['Authorization'], 'Bearer guest_test');
      }
      switch (path) {
        case '/v1/guest-tokens':
          return json({'access_token': 'guest_test'}, 201);
        case '/v1/me/consents':
          expect(request.headers['Idempotency-Key'], isNotEmpty);
          expect(jsonDecode(request.body), {
            'version': 'v1',
            'items': {
              'privacy': true,
              'history_storage': true,
              'test_photo_storage': false,
            },
          });
          return json({'version': 'v1'}, 201);
        case '/v1/me':
          return json({
            'user_id': 'guest_test',
            'consent': {
              'items': {'privacy': true},
            },
          });
        case '/v1/menu-recognitions':
          if (request.headers['content-type']?.contains('application/json') ??
              false) {
            expect(jsonDecode(request.body), {
              'kind': 'link',
              'url': 'https://youtu.be/DEMOCOOK001?t=45&si=sample',
            });
            return json({'job_id': 'job_link'}, 202);
          }
          final multipart = latin1.decode(request.bodyBytes);
          expect(multipart, contains('name="kind"\r\n\r\ndish_photo'));
          expect(multipart, contains('name="photo"; filename="meal.png"'));
          return json({'job_id': 'job_dish'}, 202);
        case '/v1/jobs/job_dish':
          return json({
            'status': 'completed',
            'result': {'recipe_ids': [], 'dish_name': '카레라이스와 치킨 가라아게'},
          });
        case '/v1/jobs/job_link':
          return json({
            'status': 'completed',
            'result': {
              'recipe_ids': ['rcp_curry_v1'],
            },
          });
        case '/v1/recipes':
          return json({
            'items': [
              {'recipe_id': 'rcp_curry_v1', 'label': '카레'},
            ],
          });
        case '/v1/reference-video':
          expect(request.url.queryParameters['q'], '감자조림');
          return json({
            'videos': [
              {
                'title': '감자조림 만드는 법',
                'url': 'https://www.youtube.com/watch?v=DEMOCOOK001',
              },
            ],
          });
        case '/v1/recommendations':
          expect(request.method, 'POST');
          final input = jsonDecode(request.body) as Map<String, dynamic>;
          expect(input['confirmed_ingredients'], ['감자', '카레가루']);
          expect(input['selection_mode'], 'ALL_AVAILABLE');
          return json({
            'recommendation_set_id': 'set-1',
            'status': 'CANDIDATES',
            'has_more': false,
            'next_cursor': null,
            'items': [
              {
                'recipe_id': 'FS-384-v1',
                'menu_name': '웰빙카레죽',
                'title': '웰빙카레죽',
                'steps': [
                  {'seq': 1, 'instruction': '가루를 물에 푼다.'},
                ],
                'missing': ['양파'],
                'recommendation_status': 'ESTIMATED',
              },
            ],
          });
        case '/v1/catalog/recipes':
          final ingredients = request.url.queryParametersAll['ingredient'];
          switch (request.url.queryParameters['q']) {
            case '카레라이스':
              return json({
                'items': [
                  {
                    'recipe_id': 'curry-rice',
                    'title': '카레라이스',
                    'steps': [
                      {'seq': 1, 'instruction': '카레를 끓인다.'},
                    ],
                  },
                ],
              });
            case '치킨 가라아게':
              return json({
                'items': [
                  {
                    'recipe_id': 'karaage',
                    'title': '치킨 가라아게',
                    'steps': [
                      {'seq': 1, 'instruction': '가라아게를 굽는다.'},
                    ],
                  },
                ],
              });
          }
          if (ingredients == null) {
            expect(request.url.queryParameters['q'], '카레');
          } else {
            expect(request.url.queryParameters.containsKey('q'), isFalse);
            expect(ingredients, ['감자', '카레가루']);
          }
          return json({
            'items': [
              {
                'recipe_id': 'FS-384-v1',
                'title': '웰빙카레죽',
                'ingredients': [
                  {'name': '카레가루', 'amount_text': '45g'},
                ],
                'steps': [
                  {'seq': 1, 'instruction': '가루를 물에 푼다.'},
                ],
                if (ingredients != null) 'missing': ['양파'],
              },
              {'recipe_id': 'no-steps', 'title': '조리 단계 없음', 'steps': []},
            ],
          });
        default:
          fail('Unexpected path $path');
      }
    });
    addTearDown(client.close);
    final played = <Uri>[];
    final flow = PrototypeFlow(
      client: client,
      useProxy: false,
      showCookingVideo: (url, step) async {
        expect(step, '양파를 볶아 주세요.');
        played.add(url);
      },
    );
    addTearDown(flow.dispose);
    var id = 0;

    Future<Map<String, dynamic>> request(
      String action,
      Map<String, Object?> data,
    ) async {
      final response = await flow.handle(
        jsonEncode({
          'channel': 'oneCookRequest',
          'id': ++id,
          'action': action,
          'data': data,
        }),
      );
      return jsonDecode(response!) as Map<String, dynamic>;
    }

    final photo = {'kind': 'dish_photo', 'bytes': image, 'name': 'meal.png'};
    expect((await request('consent', {'privacy': false}))['error'], isNotEmpty);
    expect((await request('photoMenu', photo))['error'], isNotEmpty);
    expect(calls, isEmpty);

    expect(
      (await request('consent', {
        'privacy': true,
        'history': true,
        'testPhoto': false,
      }))['error'],
      isNull,
    );
    final result = await request('photoMenu', photo);
    expect(result['error'], isNull);
    expect(result['data']['recognized'], isTrue);
    final groups = (result['data']['dishGroups'] as List)
        .cast<Map<String, dynamic>>();
    expect(groups.map((group) => group['name']), ['카레라이스', '치킨 가라아게']);
    expect(
      groups.map((group) => (group['items'] as List).single['recipe_id']),
      ['curry-rice', 'karaage'],
    );
    expect(result['data']['videoUrl'], isNull);
    final shared = await request('link', {
      'value': 'https://youtu.be/DEMOCOOK001?t=45&si=sample',
    });
    expect(shared['error'], isNull);
    expect((shared['data']['items'] as List).single['recipe_id'], 'FS-384-v1');
    expect(
      shared['data']['videoUrl'],
      'https://www.youtube.com/watch?v=DEMOCOOK001&t=45',
    );
    final video = await request('playCookingVideo', {
      'url': 'https://www.youtube.com/shorts/DEMOCOOK001?t=45&si=sample',
      'stepLabel': '양파를 볶아 주세요.',
    });
    expect(video['error'], isNull);
    expect(
      played.single.toString(),
      'https://www.youtube.com/watch?v=DEMOCOOK001&t=45',
    );
    // F25: a step scene plays from its start and stops at its end.
    final scene = await request('playCookingVideo', {
      'url': 'https://www.youtube.com/watch?v=DEMOCOOK001',
      'startSec': 95,
      'endSec': 140,
      'stepLabel': '양파를 볶아 주세요.',
    });
    expect(scene['error'], isNull);
    expect(
      played.last.toString(),
      'https://www.youtube.com/watch?v=DEMOCOOK001&start=95&end=140',
    );
    // An end before the start is ignored; the scene still opens at its start.
    await request('playCookingVideo', {
      'url': 'https://www.youtube.com/watch?v=DEMOCOOK001',
      'startSec': 95,
      'endSec': 60,
      'stepLabel': '양파를 볶아 주세요.',
    });
    expect(
      played.last.toString(),
      'https://www.youtube.com/watch?v=DEMOCOOK001&start=95',
    );
    final invalid = await request('playCookingVideo', {
      'url': 'https://youtube.com.example.org/watch?v=DEMOCOOK001',
    });
    expect(invalid['error'], isNotEmpty);
    expect(played, hasLength(3));
    final videoRecommendation = await request('recommendCookingVideo', {
      'menu': '감자조림',
    });
    expect(videoRecommendation['error'], isNull);
    expect(videoRecommendation['data']['videos'], [
      {
        'title': '감자조림 만드는 법',
        'url': 'https://www.youtube.com/watch?v=DEMOCOOK001',
      },
    ]);
    final reference = await request('referenceRecipes', {'query': '카레'});
    expect(reference['error'], isNull);
    expect(reference['data']['items'][0]['recipe_id'], 'FS-384-v1');
    expect(
      reference['data']['items'][0]['ingredients'][0]['amount_text'],
      '45g',
    );
    expect(
      reference['data']['items'][0]['steps'][0]['instruction'],
      '가루를 물에 풀어요.',
    );
    final recommended = await request('recommend', {
      'ingredients': [' 감자 ', '카레가루', '감자'],
      'selectionMode': 'ALL_AVAILABLE',
    });
    expect(recommended['error'], isNull);
    expect(recommended['data']['items'][0]['recipe_id'], 'FS-384-v1');
    expect(recommended['data']['items'][0]['missing'], ['양파']);
    expect(calls, [
      '/v1/guest-tokens',
      '/v1/me/consents',
      '/v1/me',
      '/v1/menu-recognitions',
      '/v1/jobs/job_dish',
      '/v1/catalog/recipes',
      '/v1/catalog/recipes',
      '/v1/menu-recognitions',
      '/v1/jobs/job_link',
      '/v1/recipes',
      '/v1/catalog/recipes',
      '/v1/reference-video',
      '/v1/catalog/recipes',
      '/v1/recommendations',
    ]);
  });

  test('추천 API가 없는 서버에서 자체 추천 fallback을 실행하지 않는다', () async {
    final paths = <String>[];
    final client = MockClient((request) async {
      paths.add(request.url.path);
      http.Response json(Object body, [int status = 200]) =>
          http.Response.bytes(utf8.encode(jsonEncode(body)), status);
      switch ((request.method, request.url.path)) {
        case ('POST', '/v1/me/consents'):
          return json({'version': 'v1'}, 201);
        case ('GET', '/v1/me'):
          return json({
            'user_id': 'guest_test',
            'consent': {
              'items': {'privacy': true},
            },
          });
        case ('POST', '/v1/recommendations'):
          return json({
            'error': {'code': 'NOT_FOUND', 'message': '추천 API를 확인해 주세요.'},
          }, 404);
        default:
          fail('Unexpected request ${request.method} ${request.url}');
      }
    });
    addTearDown(client.close);
    final flow = PrototypeFlow(client: client, useProxy: true);
    addTearDown(flow.dispose);
    Future<Map<String, dynamic>> request(
      String action,
      Map<String, Object?> data,
    ) async {
      final response = await flow.handle(
        jsonEncode({
          'channel': 'oneCookRequest',
          'id': 1,
          'action': action,
          'data': data,
        }),
      );
      return jsonDecode(response!) as Map<String, dynamic>;
    }

    expect((await request('consent', {'privacy': true}))['error'], isNull);
    final result = await request('recommend', {
      'ingredients': ['감자'],
    });
    expect(result['error'], isNotNull);
    expect(paths.where((p) => p.contains('recommend')), [
      '/v1/recommendations',
    ]);
    expect(paths, isNot(contains('/v1/catalog/recipes')));
  });

  test('완료 화면에서 기존 사진 보관 동의를 유지해 이력 저장에 동의한다', () async {
    var consentUpdated = false;
    var saved = false;
    final session = {
      'session_id': 'ses_consent',
      'state': 'cooking',
      'guide_mode': 'reference',
      'plan_version': 2,
      'tasks': [
        {'task_id': 'task_end', 'label': '담아요.', 'state': 'done'},
      ],
    };
    http.Response json(Object body, [int status = 200]) =>
        http.Response.bytes(utf8.encode(jsonEncode(body)), status);
    final client = MockClient((request) async {
      switch ((request.method, request.url.path)) {
        case ('GET', '/v1/me'):
          return json({
            'user_id': 'member',
            'active_session_id': 'ses_consent',
            'consent': {
              'version': 'v1',
              'items': {
                'privacy': true,
                'history_storage': consentUpdated,
                'test_photo_storage': true,
              },
            },
          });
        case ('GET', '/v1/sessions/ses_consent'):
          return json(session);
        case ('POST', '/v1/sessions/ses_consent/finish'):
          return json({...session, 'state': 'finished', 'plan_version': 3});
        case ('POST', '/v1/me/consents'):
          expect(jsonDecode(request.body), {
            'version': 'v1',
            'items': {
              'privacy': true,
              'history_storage': true,
              'test_photo_storage': true,
            },
          });
          consentUpdated = true;
          return json({}, 201);
        case ('POST', '/v1/sessions/ses_consent/save'):
          expect(consentUpdated, isTrue);
          expect(jsonDecode(request.body), {'plan_version': 3});
          saved = true;
          return json({}, 201);
        case ('GET', '/v1/sessions'):
          return json({'items': []});
        default:
          throw StateError('Unexpected request to ${request.url}');
      }
    });
    final flow = PrototypeFlow(
      client: client,
      readGuestToken: () => 'member-token',
    );
    addTearDown(flow.dispose);
    var id = 0;
    Future<Map<String, dynamic>> send(
      String action, [
      Map<String, dynamic> data = const {},
    ]) async => jsonDecode(
      (await flow.handle(
        jsonEncode({
          'channel': 'oneCookRequest',
          'id': ++id,
          'action': action,
          'data': data,
        }),
      ))!,
    ) as Map<String, dynamic>;
    expect((await send('restoreGuest'))['error'], isNull);
    expect((await send('resume'))['error'], isNull);
    final finish = await send('finish');
    expect(finish['error'], isNull);
    expect(finish['data']['canSave'], isFalse);
    expect((await send('save'))['error'], isNotNull);
    expect(saved, isFalse);
    expect((await send('save', {'acceptHistory': true}))['error'], isNull);
    expect(saved, isTrue);
  });
}
