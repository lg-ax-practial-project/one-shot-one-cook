import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/plan/cooking_plan_api.dart';

void main() {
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
}
