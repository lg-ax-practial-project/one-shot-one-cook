import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:onecook/share/menu_recognition_api.dart';

void main() {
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
        'retake': {'reason': '재료를 확인할 수 없어요.', 'guidance': '다시 찍어 주세요.'},
      });

      expect(job.status, 'completed');
      expect(job.detectedIngredients, isEmpty);
      expect(job.retake?.reason, '재료를 확인할 수 없어요.');
      expect(job.retake?.guidance, '다시 찍어 주세요.');
    });
  }
}
