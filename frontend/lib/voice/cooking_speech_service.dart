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
      final details = _responseError(response);
      throw FormatException('Gemini 음성을 받지 못했어요. ($details)');
    }
    return response.bodyBytes;
  }

  String _responseError(http.Response response) {
    final statusCode = response.statusCode;
    final status = 'HTTP $statusCode';
    if (statusCode == 200) return '$status · 음성 형식 오류';
    try {
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      final code = data is Map && data['error'] is Map
          ? data['error']['code']
          : null;
      if (code is String && RegExp(r'^[A-Z][A-Z0-9_]{0,63}$').hasMatch(code)) {
        return '$status · $code';
      }
    } on FormatException {
      return status;
    }
    return status;
  }

  Future<String> speak(String text) async {
    if (_disposed || text.trim().isEmpty) return '';
    final revision = ++_revision;
    try {
      await _stopPlayback();
    } catch (_) {
      if (_disposed || revision != _revision) return '';
      return '음성 재생을 준비하지 못했어요. 다시 듣기를 눌러 주세요.';
    }
    if (_disposed || revision != _revision) return '';

    final request = _cache.putIfAbsent(text, () => _request(text));
    if (_cache.length > 12) _cache.remove(_cache.keys.first);
    var audioReceived = false;
    try {
      final bytes = await request;
      audioReceived = true;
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
    } catch (error) {
      if (!audioReceived && _cache[text] == request) _cache.remove(text);
      if (_disposed || revision != _revision) return '';
      final reason = switch (error) {
        _ when audioReceived => '받은 음성을 기기에서 재생하지 못했어요.',
        FormatException(:final message) => message,
        TimeoutException() => 'Gemini 음성 서버 응답이 지연됐어요.',
        _ => 'Gemini 음성 서버에 연결하지 못했어요.',
      };
      try {
        await _audio.stop();
      } catch (_) {
        // The device voice has its own player.
      }
      if (_disposed || revision != _revision) return '';
      try {
        final result = await _device.speak(text);
        if (_disposed || revision != _revision) return '';
        if (result.isEmpty) return '$reason 기기 음성으로 읽었어요.';
        return '$reason $result';
      } catch (_) {
        if (_disposed || revision != _revision) return '';
        return '$reason 기기 음성도 재생하지 못했어요.';
      }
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
