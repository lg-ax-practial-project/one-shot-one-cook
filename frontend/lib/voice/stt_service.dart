import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:speech_to_text/speech_to_text.dart';

class SttService {
  final SpeechToText _speech = SpeechToText();

  Completer<String>? _pending;
  ValueChanged<String>? _onStatus;
  String? _localeId;
  String? _lastErrorCode;
  bool _disposed = false;

  void _finish(String words) {
    final pending = _pending;

    if (pending != null && !pending.isCompleted) {
      pending.complete(words);
    }
  }

  void _handleStatus(String status) {
    if (_pending == null || _disposed) return;

    switch (status) {
      case 'listening':
        _onStatus?.call('듣는 중…');
        return;
      case 'notListening':
        _onStatus?.call('처리 중…');
        return;
      case 'done':
        _finish('');
        return;
    }
  }

  Future<String?> listen({
    required ValueChanged<String> onStatus,
    required ValueChanged<String> onWords,
    bool Function()? shouldListen,
  }) async {
    if (_disposed || _pending != null || shouldListen?.call() == false) {
      return null;
    }

    _lastErrorCode = null;
    onStatus('마이크 준비 중…');

    final ready = await _speech.initialize(
      options: [SpeechToText.androidNoBluetooth],
      onStatus: _handleStatus,
      onError: (error) {
        if (_pending == null || _pending!.isCompleted) return;

        _lastErrorCode = error.errorMsg;
        debugPrint('STT 오류: ${error.errorMsg}');
        _finish('');
      },
    );

    if (_disposed || shouldListen?.call() == false) return null;

    if (!ready) {
      onStatus('마이크 권한과 기기의 음성 인식 서비스를 확인해.');
      return null;
    }

    if (kIsWeb) _localeId ??= 'ko-KR';

    if (_localeId == null) {
      final locales = await _speech.locales();
      if (_disposed) return null;

      for (final locale in locales) {
        final id = locale.localeId.toLowerCase().replaceAll('_', '-');

        if (id == 'ko-kr' || id == 'ko') {
          _localeId = locale.localeId;
          break;
        }
      }

      if (_localeId == null) {
        onStatus('기기의 음성 인식 언어에 한국어를 추가해줘.');
        return null;
      }
    }

    if (_disposed || _pending != null || shouldListen?.call() == false) {
      return null;
    }
    final result = Completer<String>();
    _pending = result;
    _onStatus = onStatus;

    String words;
    var timedOut = false;

    try {
      await _speech.listen(
        listenOptions: SpeechListenOptions(
          localeId: _localeId,
          listenFor: const Duration(seconds: 8),
          partialResults: true,
          cancelOnError: true,
        ),
        onResult: (event) {
          if (_disposed || _pending != result || result.isCompleted) return;

          onWords(event.recognizedWords);

          if (event.finalResult) {
            _finish(event.recognizedWords);
          }
        },
      );

      words = await result.future.timeout(
        const Duration(seconds: 15),
        onTimeout: () {
          timedOut = true;
          return '';
        },
      );
    } finally {
      _pending = null;
      _onStatus = null;
      if (!kIsWeb || timedOut) {
        await _speech.cancel();
      }
    }

    if (_disposed) return null;

    if (words.trim().isEmpty) {
      final errorCode = _lastErrorCode;
      onStatus(
        errorCode == null
            ? '음성 인식 결과가 없었어. 다시 말하거나 버튼을 눌러줘.'
            : '음성 인식 오류 ($errorCode). 다시 말하거나 버튼을 눌러줘.',
      );
      return null;
    }

    return words;
  }

  Future<void> cancel() async {
    _finish('');
    if (_speech.isListening) await _speech.cancel();
  }

  Future<void> dispose() async {
    _disposed = true;
    _finish('');
    _onStatus = null;
    await _speech.cancel();
  }
}
