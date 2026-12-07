import 'dart:async';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:onecook/voice/tts_service.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('flutter_tts');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;

  test('재생 요청이 값을 반환하지 않아도 실제 완료 이벤트를 성공으로 처리한다', () async {
    final requested = Completer<void>();
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == 'speak') {
        requested.complete();
        return null;
      }
      return 1;
    });
    final service = TtsService();
    addTearDown(() async {
      await service.dispose();
      messenger.setMockMethodCallHandler(channel, null);
    });

    final result = service.speak('조리 안내');
    await requested.future;
    await messenger.handlePlatformMessage(
      channel.name,
      channel.codec.encodeMethodCall(const MethodCall('speak.onComplete')),
      (_) {},
    );
    expect(await result, isEmpty);
  });
}
