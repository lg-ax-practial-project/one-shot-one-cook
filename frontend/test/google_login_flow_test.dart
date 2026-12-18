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

  test('카카오 이름을 복구하고 로그아웃 시 이름과 토큰을 지운다', () async {
    var logoutStatus = 503;
    String? token;
    ({String? name, String label})? profile;
    final flow = PrototypeFlow(
      client: MockClient((request) async {
        if (request.url.path == '/v1/auth/logout') {
          expect(request.method, 'POST');
          expect(request.headers['Authorization'], 'Bearer test-token');
          return http.Response('', logoutStatus);
        }
        return http.Response(
          '{"user_id":"member","appliance_ids":[],"consent":{"items":{"privacy":true}}}',
          200,
        );
      }),
      useProxy: false,
      readGuestToken: () => token,
      writeGuestToken: (value) => token = value,
      readMemberProfile: () => profile,
      writeMemberProfile: (value) => profile = value,
    );
    addTearDown(flow.dispose);

    Future<Map<String, dynamic>> send(
      String action, [
      Object data = const {},
    ]) async {
      return jsonDecode(
        (await flow.handle(
          jsonEncode({
            'channel': 'oneCookRequest',
            'id': 1,
            'action': action,
            'data': data,
          }),
        ))!,
      ) as Map<String, dynamic>;
    }

    final login = await send('googleToken', {
      'token': 'test-token',
      'provider': 'kakao',
      'displayName': '아현',
    });
    expect(login['data']['displayName'], '아현');
    expect((await send('restoreGuest'))['data']['displayName'], '아현');
    expect((await send('logout'))['error'], isNotNull);
    expect(token, 'test-token');
    expect(profile?.name, '아현');
    logoutStatus = 204;
    expect((await send('logout'))['error'], isNull);
    expect(token, isNull);
    expect(profile, isNull);
    expect((await send('restoreGuest'))['data']['restored'], isFalse);
  });

  test('APK는 브라우저에서 카카오 로그인 후 결과를 한 번 받아 회원으로 들어간다', () async {
    Uri? opened;
    var polls = 0;
    String? stored;
    final flow = PrototypeFlow(
      client: MockClient((request) async {
        if (request.url.path == '/v1/auth/app-login') {
          final handoff = (jsonDecode(request.body) as Map)['handoff'];
          expect(handoff, opened!.queryParameters['app']);
          polls++;
          if (polls == 1) return http.Response('{"status":"pending"}', 202);
          return http.Response.bytes(
            utf8.encode(
              jsonEncode({
                'token': 'test-app-jwt',
                'provider': 'kakao',
                'display_name': '테스트',
              }),
            ),
            200,
          );
        }
        expect(request.url.path, '/v1/me');
        expect(request.headers['Authorization'], 'Bearer test-app-jwt');
        return http.Response(jsonEncode({'user_id': 'user_kakao_test'}), 200);
      }),
      useProxy: false,
      writeGuestToken: (value) => stored = value,
      openLoginBrowser: (url) async {
        opened = url;
        return true;
      },
    );
    addTearDown(flow.dispose);
    final reply = await flow.handle(
      jsonEncode({
        'channel': 'oneCookRequest',
        'id': 1,
        'action': 'kakaoLogin',
        'data': <String, Object?>{},
      }),
    );
    final decoded = jsonDecode(reply!) as Map<String, dynamic>;
    expect(decoded['error'], isNull);
    expect(decoded['data']['consented'], isFalse);
    expect(opened!.path, '/v1/auth/kakao/start');
    expect(opened!.queryParameters['app'], hasLength(43));
    expect(polls, 2);
    expect(stored, 'test-app-jwt');
  });

  test('휴대폰 웹이 서버 로그인에서 돌아오면 저장한 handoff로 한 번 로그인한다', () async {
    var taken = false;
    String? stored;
    final flow = PrototypeFlow(
      client: MockClient((request) async {
        if (request.url.path == '/v1/auth/app-login') {
          expect((jsonDecode(request.body) as Map)['handoff'], 'h' * 43);
          return http.Response.bytes(
            utf8.encode(
              jsonEncode({'token': 'test-app-jwt', 'provider': 'google'}),
            ),
            200,
          );
        }
        expect(request.url.path, '/v1/me');
        return http.Response(jsonEncode({'user_id': 'user_google_test'}), 200);
      }),
      useProxy: false,
      writeGuestToken: (value) => stored = value,
      takePendingLogin: () {
        if (taken) return null;
        taken = true;
        return (provider: 'google', handoff: 'h' * 43);
      },
    );
    addTearDown(flow.dispose);
    Future<Map<String, dynamic>> resume() async => jsonDecode(
      (await flow.handle(
        jsonEncode({
          'channel': 'oneCookRequest',
          'id': 1,
          'action': 'resumeLogin',
          'data': <String, Object?>{},
        }),
      ))!,
    ) as Map<String, dynamic>;
    final first = await resume();
    expect(first['error'], isNull);
    expect(first['data']['loggedIn'], isTrue);
    expect(stored, 'test-app-jwt');
    expect((await resume())['data'], {'loggedIn': false});
  });
}
