import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http/http.dart' as http;
import 'package:uuid/uuid.dart';

import '../config/api_config.dart';
import 'tts_service.dart';

class CookingSpeechService {
  CookingSpeechService({required this.client, required this.token});

  final http.Client client;
  final String? Function() token;
  final _audio = AudioPlayer();
  final _device = TtsService();
  final _cache = <String, Future<Uint8List>>{};
  int _revision = 0;
  bool _disposed = false;
  Completer<void>? _playing;

  Future<Uint8List> _request(String text) async {
    final endpoint = ApiConfig.endpoint(['cooking-speech']);
    final response = await client
        .post(
          kIsWeb ? Uri.base.resolveUri(endpoint) : endpoint,
          headers: {
            'Accept': 'audio/wav',
            'Content-Type': 'application/json',
            if (token() case final value?) 'Authorization': 'Bearer $value',
            'Idempotency-Key': const Uuid().v4(),
          },
          body: jsonEncode({'text': text}),
        )
        .timeout(const Duration(seconds: 25));
    if (response.statusCode != 200 ||
        !(response.headers['content-type'] ?? '').startsWith('audio/wav')) {
      throw const FormatException('Gemini 음성을 받지 못했어요.');
    }
    return response.bodyBytes;
  }

  Future<String> speak(String text) async {
    if (_disposed || text.trim().isEmpty) return '';
    final revision = ++_revision;
    await _stopPlayback();
    if (_disposed || revision != _revision) return '';

    final request = _cache.putIfAbsent(text, () => _request(text));
    if (_cache.length > 12) _cache.remove(_cache.keys.first);
    try {
      final bytes = await request;
      if (_disposed || revision != _revision) return '';
      final playing = Completer<void>();
      _playing = playing;
      final onComplete = _audio.onPlayerComplete.listen((_) {
        if (!playing.isCompleted) playing.complete();
      });
      try {
        await _audio.play(BytesSource(bytes, mimeType: 'audio/wav'));
        await playing.future.timeout(const Duration(seconds: 60));
      } finally {
        await onComplete.cancel();
        if (_playing == playing) _playing = null;
      }
      return '';
    } catch (_) {
      if (_cache[text] == request) _cache.remove(text);
      if (_disposed || revision != _revision) return '';
      await _audio.stop();
      if (_disposed || revision != _revision) return '';
      final result = await _device.speak(text);
      if (_disposed || revision != _revision) return '';
      return result.isEmpty ? 'Gemini 음성을 사용할 수 없어 기기 음성으로 읽었어요.' : result;
    }
  }

  Future<void> _stopPlayback() async {
    final playing = _playing;
    _playing = null;
    if (playing != null && !playing.isCompleted) playing.complete();
    await Future.wait([_audio.stop(), _device.stop()]);
  }

  Future<void> stop() async {
    _revision++;
    if (!_disposed) await _stopPlayback();
  }

  Future<void> dispose() async {
    _disposed = true;
    _revision++;
    _cache.clear();
    await _stopPlayback();
    await Future.wait([_audio.dispose(), _device.dispose()]);
  }
}
