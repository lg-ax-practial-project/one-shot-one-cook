import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/prototype/prototype_flow.dart';

void main() {
  for (final restore in [false, true]) {
    test('구글 회원의 미완료 동의를 복구해도 게스트를 새로 만들지 않는다 ($restore)', () async {
      var agreed = false;
      String? stored = restore ? 'test-app-jwt' : null;
      final client = MockClient((request) async {
        expect(request.headers['Authorization'], 'Bearer test-app-jwt');
        if (request.url.path == '/v1/me/consents') {
          expect(request.headers['Idempotency-Key'], isNotEmpty);
          agreed = true;
          return http.Response('{}', 201);
        }
        expect(request.url.path, '/v1/me');
        return http.Response(
          jsonEncode({
            'user_id': 'user_google_test',
            'appliance_ids': ['my_appliance'],
            'consent': agreed
                ? {
                    'items': {'privacy': true, 'history_storage': true},
                  }
                : null,
          }),
          200,
        );
      });
      final flow = PrototypeFlow(
        client: client,
        useProxy: false,
        readGuestToken: () => stored,
        writeGuestToken: (value) => stored = value,
      );
      addTearDown(flow.dispose);
      Future<Map<String, dynamic>> action(
        String name,
        Map<String, Object?> data,
      ) async {
        final reply = await flow.handle(
          jsonEncode({
            'channel': 'oneCookRequest',
            'id': 1,
            'action': name,
            'data': data,
          }),
        );
        return jsonDecode(reply!) as Map<String, dynamic>;
      }

      final login = await action(restore ? 'restoreGuest' : 'googleToken', {
        'token': 'test-app-jwt',
      });
      expect(login['error'], isNull);
      expect(stored, 'test-app-jwt');
      final result = await action('consent', {
        'privacy': true,
        'history': true,
      });
      expect(result['error'], isNull);
      expect(result['data']['appliances'], ['my_appliance']);
    });
  }
}
