import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/auth/guest_auth_api.dart';

void main() {
  test('게스트 토큰을 발급받고 사용자 조회에 사용한다', () async {
    final client = MockClient((request) async {
      switch (request.url.path) {
        case '/v1/guest-tokens':
          expect(request.method, 'POST');
          expect(request.headers['Authorization'], isNull);
          return http.Response('{"access_token":"test-token"}', 201);
        case '/v1/me':
          expect(request.method, 'GET');
          expect(request.headers['Authorization'], 'Bearer test-token');
          return http.Response('{"user_id":"guest_1","consent":null}', 200);
        default:
          throw StateError('예상하지 않은 요청 경로 ${request.url.path}');
      }
    });
    addTearDown(client.close);

    final api = GuestAuthApi(client: client);
    final token = await api.issueToken();
    final me = await api.getMe(token);

    expect(me.userId, 'guest_1');
    expect(me.privacyAccepted, isFalse);
  });

  test('게스트 발급이 꺼져 있으면 안내 오류를 반환한다', () async {
    final client = MockClient((_) async => http.Response('{}', 403));
    addTearDown(client.close);

    await expectLater(
      GuestAuthApi(client: client).issueToken(),
      throwsA(
        isA<GuestAuthException>().having(
          (error) => error.message,
          'message',
          '현재 체험 접수가 닫혀 있어.',
        ),
      ),
    );
  });

  test('동의 등록에 토큰, 요청 키, 내부 테스트용 동의 값을 보낸다', () async {
    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/v1/me/consents');
      expect(request.headers['Authorization'], 'Bearer test-token');
      expect(request.headers['Idempotency-Key'], 'test-key');
      expect(jsonDecode(request.body), {
        'version': 'v1',
        'items': {
          'privacy': true,
          'history_storage': false,
          'test_photo_storage': false,
        },
      });
      return http.Response('{}', 201);
    });
    addTearDown(client.close);

    await GuestAuthApi(client: client)
        .acceptPhotoConsent(token: 'test-token', requestKey: 'test-key');
  });
}
