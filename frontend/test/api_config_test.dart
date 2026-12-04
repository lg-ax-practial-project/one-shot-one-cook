import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:onecook/config/api_config.dart';

void main() {
  test('실행 환경에 맞는 동의 API 주소를 만든다', () {
    final uri = ApiConfig.endpoint(['me', 'consents']);

    expect(uri.path, '/v1/me/consents');

    if (kIsWeb) {
      expect(uri.toString(), '/v1/me/consents');
      return;
    }

    const server = String.fromEnvironment(
      'API_BASE_URL',
      defaultValue: 'http://10.0.2.2:8000',
    );

    expect(uri.origin, Uri.parse(server).origin);
  });
}