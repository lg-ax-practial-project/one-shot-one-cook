import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/prototype/prototype_flow.dart';

void main() {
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
          final multipart = latin1.decode(request.bodyBytes);
          expect(multipart, contains('name="kind"\r\n\r\ndish_photo'));
          expect(multipart, contains('name="photo"; filename="meal.png"'));
          return json({'job_id': 'job_dish'}, 202);
        case '/v1/jobs/job_dish':
          return json({
            'status': 'completed',
            'result': {
              'recipe_ids': ['rcp_curry_v1'],
            },
          });
        case '/v1/recipes':
          return json({
            'items': [
              {'recipe_id': 'rcp_curry_v1', 'label': '서버 카레'},
            ],
          });
        case '/v1/catalog/recipes':
          expect(request.url.queryParameters['q'], '카레');
          return json({
            'items': [
              {
                'recipe_id': 'FS-384-v1',
                'title': '웰빙카레죽',
                'ingredients': [
                  {'name': '카레가루', 'amount_text': '45g'},
                ],
                'steps': [
                  {'seq': 1, 'instruction': '가루를 물에 풀어요.'},
                ],
              },
            ],
          });
        default:
          fail('Unexpected path $path');
      }
    });
    addTearDown(client.close);
    final flow = PrototypeFlow(client: client, useProxy: false);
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
    expect(result['data']['recipes'], [
      {'id': 'rcp_curry_v1', 'label': '서버 카레'},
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
    expect(calls, [
      '/v1/guest-tokens',
      '/v1/me/consents',
      '/v1/me',
      '/v1/menu-recognitions',
      '/v1/jobs/job_dish',
      '/v1/recipes',
      '/v1/catalog/recipes',
    ]);
  });
}
