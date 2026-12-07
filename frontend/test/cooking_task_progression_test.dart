import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/menu/meal_preferences_page.dart';

void main() {
  testWidgets('조리 단계를 진행하고 서버에 완료를 요청한다', (tester) async {
    var completedTasks = 0;
    final requestKeys = <String>{};

    http.Response json(Object body, [int status = 200]) {
      return http.Response.bytes(
        utf8.encode(jsonEncode(body)),
        status,
        headers: {'content-type': 'application/json; charset=utf-8'},
      );
    }

    http.Response session({
      required String state,
      required int version,
      required String first,
      required String second,
    }) {
      return json({
        'state': state,
        'plan_version': version,
        'tasks': [
          {'task_id': 'task_1', 'label': '재료 준비', 'state': first},
          {'task_id': 'task_2', 'label': '카레 끓이기', 'state': second},
        ],
      });
    }

    final client = MockClient((request) async {
      expect(request.headers['Authorization'], 'Bearer test-token');

      switch ((request.method, request.url.path)) {
        case ('POST', '/v1/sessions'):
          return json({'session_id': 'ses_test', 'job_id': 'job_test'}, 202);

        case ('GET', '/v1/jobs/job_test'):
          return json({'status': 'completed'});

        case ('GET', '/v1/sessions/ses_test'):
          return session(
            state: 'ready',
            version: 1,
            first: 'pending',
            second: 'pending',
          );

        case ('POST', '/v1/sessions/ses_test/start'):
          return session(
            state: 'cooking',
            version: 2,
            first: 'active',
            second: 'pending',
          );

        case ('POST', '/v1/sessions/ses_test/events'):
          final body = jsonDecode(request.body) as Map<String, dynamic>;
          final key = request.headers['Idempotency-Key'];

          expect(key, isNotEmpty);
          expect(requestKeys.add(key!), isTrue);
          expect(body['type'], 'task_completed');
          expect(body['event_id'], isNotEmpty);
          expect(body['plan_version'], 2 + completedTasks);
          expect(body['task_id'], 'task_${completedTasks + 1}');
          completedTasks++;

          return session(
            state: 'cooking',
            version: 2 + completedTasks,
            first: 'done',
            second: completedTasks == 1 ? 'active' : 'done',
          );

        case ('POST', '/v1/sessions/ses_test/finish'):
          expect(completedTasks, 2);
          expect(request.headers['Idempotency-Key'], isNotEmpty);
          expect(jsonDecode(request.body), {'plan_version': 4});

          return session(
            state: 'finished',
            version: 5,
            first: 'done',
            second: 'done',
          );

        default:
          throw StateError('예상하지 않은 요청 ${request.method} ${request.url}');
      }
    });
    addTearDown(client.close);

    await tester.pumpWidget(
      MaterialApp(
        home: MealPreferencesPage(
          recipe: (recipeId: 'rcp_curry_v1', label: '카레', missing: []),
          token: 'test-token',
          client: client,
        ),
      ),
    );

    Future<void> tapButton(String label) async {
      final button = find.widgetWithText(FilledButton, label);
      await tester.scrollUntilVisible(button, 160);
      await tester.tap(button);
      await tester.pumpAndSettle();
    }

    await tapButton('조리 계획 만들기');
    await tapButton('조리 시작');
    expect(find.text('현재 단계 · 재료 준비'), findsOneWidget);

    await tapButton('다음');
    expect(find.text('현재 단계 · 재료 준비'), findsNothing);
    expect(find.text('현재 단계 · 카레 끓이기'), findsOneWidget);

    await tapButton('다음');
    expect(completedTasks, 2);
    expect(find.text('모든 조리 단계를 완료했어.'), findsOneWidget);
    expect(find.widgetWithText(FilledButton, '다음'), findsNothing);

    await tapButton('조리 완료');
    expect(find.text('조리를 완료했어.'), findsOneWidget);
    expect(find.widgetWithText(FilledButton, '조리 완료'), findsNothing);
  });
}
