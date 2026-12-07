import 'dart:async';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_tts/flutter_tts.dart';

class TtsService {
  final FlutterTts _tts = FlutterTts();
  bool _ready = false;
  bool _disposed = false;
  Completer<String>? _playback;
  int _generation = 0;

  void _finish(String message) {
    final playback = _playback;
    _playback = null;
    playback?.complete(message);
  }

  Future<String> speak(String text) async {
    if (_disposed || text.trim().isEmpty) return '';
    final generation = ++_generation;
    if (_playback != null) {
      _finish('');
      await _tts.stop();
    }

    if (!_ready) {
      await _tts.awaitSpeakCompletion(false);
      if (_disposed) return '';
      final result = await _tts.setLanguage('ko-KR');
      if (!kIsWeb && result != 1 && result != true) {
        return '기기의 한국어 음성 합성 설정을 확인해 주세요.';
      }
      _ready = true;
    }

    if (generation != _generation || _disposed) return '';
    final playback = Completer<String>();
    _playback = playback;
    _tts.setCompletionHandler(() => _finish(''));
    _tts.setCancelHandler(() => _finish(''));
    _tts.setErrorHandler((_) => _finish('음성을 재생하지 못했어요. 다시 듣기를 눌러 주세요.'));

    try {
      final result = await _tts
          .speak(text)
          .timeout(const Duration(seconds: 15));
      if ((result == 0 || result == false) && _playback == playback) {
        _finish('음성을 재생하지 못했어요. 다시 듣기를 눌러 주세요.');
      }
      return await playback.future.timeout(const Duration(seconds: 60));
    } on TimeoutException {
      if (_playback != playback) return '';
      await stop();
      return '음성 재생이 지연됐어요. 다시 듣기를 눌러 주세요.';
    } catch (_) {
      if (_playback != playback) return '';
      _finish('');
      return '음성을 재생하지 못했어요. 다시 듣기를 눌러 주세요.';
    }
  }

  Future<void> dispose() async {
    _disposed = true;
    _generation++;
    _finish('');
    await _tts.stop();
  }

  Future<void> stop() async {
    _generation++;
    _finish('');
    if (!_disposed) await _tts.stop();
  }
}
