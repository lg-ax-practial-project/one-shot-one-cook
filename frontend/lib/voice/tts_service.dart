import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:just_audio/just_audio.dart';

class TtsService {
  final AudioPlayer _player = AudioPlayer();
  final FlutterTts _tts = FlutterTts();

  static const _audioFiles = {
    '양파를 씻어줘.': 'assets/voice/wash_onion.wav',
    '양파를 썰어줘.': 'assets/voice/slice_onion.wav',
    '양파를 그릇에 담아줘.': 'assets/voice/bowl_onion.wav',
  };

  bool _ready = false;
  bool _disposed = false;

  Future<String> speak(String text) async {
    if (_disposed) return '';

    final path = _audioFiles[text];

    if (path != null) {
      try {
        await _player.setAsset(path).timeout(const Duration(seconds: 5));
        if (_disposed) return '';

        await _player.play().timeout(const Duration(seconds: 15));
        if (_disposed) return '';

        if (_player.processingState == ProcessingState.completed) {
          return 'Gemini 음성으로 읽었어.';
        }

        await _player.stop();
        return '재생이 중단됐어. 다시 듣기를 눌러줘.';
      } catch (error) {
        if (_disposed) return '';
        debugPrint('Gemini 음성 파일 재생 오류: $error');
        await _player.stop();
      }
    }

    if (_disposed) return '';
    return _speakWithDevice(text);
  }

  Future<String> _speakWithDevice(String text) async {
    if (!_ready) {
      await _tts.awaitSpeakCompletion(true);
      if (_disposed) return '';

      final result = await _tts.setLanguage('ko-KR');
      if (_disposed) return '';

      if (result != 1) {
        return '기기의 한국어 음성 합성 설정을 확인해.';
      }

      _ready = true;
    }

    try {
      final result = await _tts
          .speak(text)
          .timeout(const Duration(seconds: 15));

      return result == 1 ? '기기 음성으로 읽었어.' : '음성 재생에 실패했어.';
    } on TimeoutException {
      await _tts.stop();
      return '음성 재생이 지연돼. 다시 듣기를 눌러줘.';
    }
  }

  Future<void> dispose() async {
    _disposed = true;
    await Future.wait([
      _player.dispose(),
      _tts.stop(),
    ]);
  }
}