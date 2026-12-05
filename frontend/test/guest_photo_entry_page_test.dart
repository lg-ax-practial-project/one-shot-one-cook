import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/auth/guest_auth_api.dart';
import 'package:onecook/auth/guest_photo_entry_page.dart';
import 'package:onecook/menu/ingredient_photo_page.dart';

void main() {
  testWidgets('사진 처리에 동의한 뒤 토큰을 사진 화면으로 전달한다', (tester) async {
    var consentSubmissions = 0;

    final client = MockClient((request) async {
      switch (request.url.path) {
        case '/v1/guest-tokens':
          return http.Response('{"access_token":"test-token"}', 201);
        case '/v1/me':
          return http.Response('{"user_id":"guest_1","consent":null}', 200);
        case '/v1/me/consents':
          consentSubmissions++;
          expect(request.headers['Authorization'], 'Bearer test-token');
          return http.Response('{}', 201);
        default:
          throw StateError('예상하지 않은 경로 ${request.url.path}');
      }
    });
    addTearDown(client.close);

    await tester.pumpWidget(
      MaterialApp(
        home: GuestPhotoEntryPage(authApi: GuestAuthApi(client: client)),
      ),
    );

    await tester.tap(find.widgetWithText(FilledButton, '체험 시작'));
    await tester.pumpAndSettle();

    expect(find.text('사진 처리 동의'), findsOneWidget);
    expect(consentSubmissions, 0);

    await tester.tap(find.widgetWithText(FilledButton, '동의하고 계속'));
    await tester.pumpAndSettle();

    expect(consentSubmissions, 1);
    final page = tester.widget<IngredientPhotoPage>(
      find.byType(IngredientPhotoPage),
    );
    expect(page.token, 'test-token');
  });
}
