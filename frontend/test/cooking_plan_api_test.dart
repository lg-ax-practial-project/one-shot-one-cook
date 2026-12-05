import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/plan/cooking_plan_api.dart';

void main() {
  test('선택한 메뉴와 취향을 전송하고 작업 번호를 읽는다', () async {
    const recipeId = 'rcp_curry_v1';
    const requestKey = '12345678-1234-4abc-8abc-123456789abc';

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
  test('완료된 작업을 확인하고 세션에서 조리 단계 이름을 읽는다', () async {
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
                'tasks': [
                  {'label': '연결 테스트용 확인 단계'},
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
    expect(session.taskLabels, ['연결 테스트용 확인 단계']);
  });
}
