import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/share/menu_recognition_api.dart';
import 'package:onecook/share/share_page.dart';

void main() {
  const video = 'https://youtu.be/DEMOCOOK001';

  testWidgets('메뉴 이름으로 검색하고 선택한 메뉴의 설정을 연다', (tester) async {
    final client = MockClient((request) async {
      expect(request.method, 'GET');
      expect(request.url.path, '/v1/recipes');
      expect(request.url.queryParameters['q'], '카레');
      expect(request.headers['Authorization'], 'Bearer test-only');
      return http.Response.bytes(
        utf8.encode('{"items":[{"recipe_id":"rcp_curry_v1","label":"카레"}]}'),
        200,
      );
    });
    addTearDown(client.close);

    await tester.pumpWidget(
      MaterialApp(
        home: SharePage(
          pageUri: Uri(),
          input: MenuInput.recipeName,
          api: MenuRecognitionApi(client: client, token: 'test-only'),
        ),
      ),
    );

    await tester.enterText(find.byType(TextField), '카레');
    await tester.pump();
    await tester.tap(find.text('메뉴 검색'));
    await tester.pumpAndSettle();
    expect(find.text('찾은 메뉴'), findsOneWidget);

    await tester.tap(find.widgetWithText(ListTile, '카레'));
    await tester.pumpAndSettle();
    expect(find.text('인원·취향 설정'), findsOneWidget);
  });

  for (final outcome in ['success', 'empty', 'failed']) {
    testWidgets('공유 링크 분석 · $outcome', (tester) async {
      var submissions = 0;
      var polls = 0;
      var catalogRequests = 0;

      final client = MockClient((request) async {
        http.Response json(Object body, [int status = 200]) {
          return http.Response.bytes(
            utf8.encode(jsonEncode(body)),
            status,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }

        switch (request.url.path) {
          case '/v1/menu-recognitions':
            submissions++;
            expect(request.method, 'POST');
            expect(jsonDecode(request.body), {'kind': 'link', 'url': video});
            expect(request.headers['Idempotency-Key'], isNotEmpty);
            return json({'job_id': 'job-1'}, 202);

          case '/v1/jobs/job-1':
            polls++;
            if (polls == 1) return json({'status': 'queued'});
            if (polls == 2) return json({'status': 'processing'});
            if (outcome == 'failed') return json({'status': 'failed'});

            return json({
              'status': 'completed',
              'result': {
                'recipe_ids': outcome == 'empty' ? [] : ['rcp_curry_v1'],
              },
            });

          case '/v1/recipes':
            catalogRequests++;
            return json({
              'items': [
                {'recipe_id': 'rcp_curry_v1', 'label': '카레'},
              ],
            });

          default:
            throw StateError('예상하지 않은 요청: ${request.url}');
        }
      });
      addTearDown(client.close);

      await tester.pumpWidget(
        MaterialApp(
          home: SharePage(
            pageUri: Uri.https('example.com', '/share', {'url': video}),
            api: MenuRecognitionApi(client: client, token: 'test-only'),
          ),
        ),
      );

      final button = find.widgetWithText(FilledButton, '메뉴 분석하기');
      await tester.tap(button);
      await tester.pump();

      expect(find.text('분석 중…'), findsOneWidget);
      expect(tester.widget<FilledButton>(button).onPressed, isNull);

      await tester.pump(const Duration(seconds: 1));
      await tester.pump(const Duration(seconds: 1));
      await tester.pumpAndSettle();

      expect(submissions, 1);
      expect(polls, 3);
      expect(catalogRequests, outcome == 'success' ? 1 : 0);

      switch (outcome) {
        case 'success':
          expect(find.text('메뉴 후보'), findsOneWidget);
          expect(find.text('카레'), findsOneWidget);
        case 'empty':
          expect(find.text('메뉴 후보를 찾지 못했어.'), findsOneWidget);
        case 'failed':
          expect(find.text('분석에 실패했어. 다시 시도해줘.'), findsOneWidget);
      }

      expect(find.text('분석 중…'), findsNothing);
      expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
    });
  }
}
