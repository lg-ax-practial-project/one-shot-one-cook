import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/share/menu_recognition_api.dart';

void main() {
  test('문장 입력을 Recognition 문장 분석으로 보내고 꺼져 있으면 null을 준다', () async {
    var enabled = true;
    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/v1/recognitions/text');
      expect(jsonDecode(request.body), {'text': '닭고기로 안 매운 요리 추천해줘'});
      if (!enabled) return http.Response('{}', 503);
      return http.Response.bytes(
        utf8.encode(
          jsonEncode({
            'status': 'CANDIDATES',
            'items': [
              {'recipe_id': 'A', 'title': '삼계탕'},
            ],
            'issues': [],
            'message': null,
            'safety_notice': null,
          }),
        ),
        200,
      );
    });
    addTearDown(client.close);
    final api = MenuRecognitionApi(client: client, token: 'test-only');

    final result = await api.recognizeText('닭고기로 안 매운 요리 추천해줘');
    expect(result!['status'], 'CANDIDATES');
    enabled = false;
    expect(await api.recognizeText('닭고기로 안 매운 요리 추천해줘'), isNull);
  });
  test('Recognition 순서와 더 보기 cursor를 그대로 전달한다', () async {
    final paths = <String>[];
    final client = MockClient((request) async {
      paths.add(request.url.path);
      if (request.method == 'POST') {
        expect(request.url.path, '/v1/recommendations');
        expect(jsonDecode(request.body)['selection_mode'], 'ALL_AVAILABLE');
      } else {
        expect(request.url.path, '/v1/recommendations/set-1');
        expect(request.url.queryParameters['cursor'], 'opaque-next');
      }
      return http.Response(
        jsonEncode({
          'recommendation_set_id': 'set-1',
          'items': [
            {'recipe_id': 'B'},
            {'recipe_id': 'A'},
          ],
          'next_cursor': 'opaque-next',
        }),
        200,
      );
    });
    addTearDown(client.close);
    final api = MenuRecognitionApi(client: client, token: 'test-only');
    final first = await api.submitRecommendation(
      input: {'selection_mode': 'ALL_AVAILABLE'},
      requestKey: 'key',
    );
    expect((first['items'] as List).map((r) => r['recipe_id']), ['B', 'A']);
    final next = await api.getRecommendationPage('set-1', 'opaque-next');
    expect((next['items'] as List).map((r) => r['recipe_id']), ['B', 'A']);
    expect(paths, ['/v1/recommendations', '/v1/recommendations/set-1']);
  });
  test('완성 요리 사진을 별도 사진 유형으로 전송한다', () async {
    final client = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/v1/menu-recognitions');
      expect(request.headers['Authorization'], 'Bearer test-only');
      expect(request.headers['Idempotency-Key'], 'request-1');
      expect(request.body, contains('name="kind"\r\n\r\ndish_photo'));
      expect(request.body, contains('name="photo"; filename="dish.png"'));
      return http.Response('{"job_id":"job-1"}', 202);
    });
    addTearDown(client.close);

    final api = MenuRecognitionApi(client: client, token: 'test-only');
    final jobId = await api.submitDishPhoto(
      bytes: Uint8List.fromList([1, 2, 3]),
      filename: 'dish.png',
      mimeType: 'image/png',
      requestKey: 'request-1',
    );
    expect(jobId, 'job-1');
  });

  Future<MenuRecognitionJob> getJob(Map<String, Object?> result) async {
    final client = MockClient(
      (_) async => http.Response.bytes(
        utf8.encode(jsonEncode({'status': 'completed', 'result': result})),
        200,
      ),
    );
    addTearDown(client.close);
    return MenuRecognitionApi(
      client: client,
      token: 'test-only',
    ).getJob('job-1');
  }

  test('확정 재료와 확인이 필요한 재료를 분리한다', () async {
    final job = await getJob({
      'schema_version': 'ingredient-recognition/v1',
      'status': 'SUCCESS',
      'ingredients': [
        {'name': '감자'},
      ],
      'uncertain_ingredients': [
        {'name': '대파', 'reason': '일부 가려짐'},
      ],
      'retake': null,
    });

    expect(job.detectedIngredients, ['감자']);
    expect(job.uncertainIngredients, [(name: '대파', reason: '일부 가려짐')]);
    expect(job.retake, isNull);
  });

  for (final status in ['RETAKE_REQUIRED', 'NOT_INGREDIENT']) {
    test('완료된 작업의 재촬영 안내를 읽는다 · $status', () async {
      final job = await getJob({
        'schema_version': 'ingredient-recognition/v1',
        'status': status,
        'ingredients': [],
        'uncertain_ingredients': [],
        'retake': {
          if (status == 'RETAKE_REQUIRED') 'reason_code': 'BLUR',
          'reason': '재료를 확인할 수 없어요.',
          'guidance': '다시 찍어 주세요.',
        },
      });

      expect(job.status, 'completed');
      expect(job.detectedIngredients, isEmpty);
      expect(job.retake?.reason, '재료를 확인할 수 없어요.');
      expect(job.retake?.guidance, '다시 찍어 주세요.');
      expect(
        job.retake?.reasonCode,
        status == 'RETAKE_REQUIRED' ? 'BLUR' : null,
      );
    });
  }
}
