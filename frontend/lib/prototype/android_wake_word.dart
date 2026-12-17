import 'dart:async';

import 'package:flutter/services.dart';

import '../voice/stt_service.dart';

typedef CookingModeEvent = void Function(String type, String text);

class AndroidWakeWord {
  AndroidWakeWord(this.speech, this.emit);

  static final _prefix = RegExp(
    r'^(?:원샷\s*)?원\s*쿡(?:아)?(?:[\s.,!?…。，！？]+|(?=다음|확인|이전|다시|(?:참고|유튜브|동)?영상)|$)',
  );
  static final _alternate = RegExp(r'^원\s*[국쿠][\s.,!?…。，！？]+(?=다음|확인|이전|다시)');
  static final _wakeOnly = RegExp(r'^원\s*(?:쿡(?:아)?|국|쿠)[\s.!?,…]*$');

  final SttService Function() speech;
  final CookingModeEvent emit;
  bool _enabled = false;
  bool _listening = false;
  Future<void>? _work;
  DateTime? _commandDeadline;

  void start() {
    _enabled = true;
    resume();
  }

  void resume() {
    if (!_enabled || _work != null) return;
    _listening = true;
    _work = _listen().whenComplete(() {
      _work = null;
    });
  }

  Future<void> pause() async {
    _listening = false;
    _commandDeadline = null;
    final work = _work;
    if (work == null) return;
    await speech().cancel();
    await work;
  }

  Future<void> stop() {
    _enabled = false;
    return pause();
  }

  Future<void> _listen() async {
    var failures = 0;
    try {
      while (_listening) {
        if (_commandDeadline?.isBefore(DateTime.now()) ?? false) {
          _commandDeadline = null;
        }
        emit(
          _commandDeadline == null ? 'waiting' : 'listening',
          _commandDeadline == null ? '“원쿡!”이라고 말해 주세요.' : '듣고 있어요. 명령을 말해 주세요.',
        );
        String? status;
        final words = await speech().listen(
          shouldListen: () => _listening,
          onStatus: (text) => status = text,
          onWords: (text) {
            if (!_listening) return;
            final prefix =
                _prefix.firstMatch(text) ?? _alternate.firstMatch(text);
            final command = prefix == null
                ? text.trim()
                : text.substring(prefix.end).trim();
            if (command.isNotEmpty &&
                (prefix != null ||
                    (_commandDeadline?.isAfter(DateTime.now()) ?? false))) {
              emit('transcript', command);
            }
          },
        );
        if (!_listening) return;
        if (words == null &&
            (status?.contains('권한') == true ||
                status?.contains('언어') == true ||
                status?.contains('error_permission') == true)) {
          _enabled = false;
          _listening = false;
          emit('off', '마이크 권한과 한국어 음성 인식 설정을 확인해 주세요.');
          return;
        }
        final failed =
            words == null &&
            status?.contains('음성 인식 오류') == true &&
            status?.contains('error_no_match') != true &&
            status?.contains('error_speech_timeout') != true;
        failures = failed ? failures + 1 : 0;
        if (failures == 3) {
          _enabled = false;
          _listening = false;
          emit('off', '호출어를 사용할 수 없어요. 화면의 이전·다음 버튼을 이용해 주세요.');
          return;
        }
        if (words != null) {
          final text = words.trim();
          final prefix =
              _prefix.firstMatch(text) ?? _alternate.firstMatch(text);
          final command = prefix == null
              ? text
              : text.substring(prefix.end).trim();
          if (_wakeOnly.hasMatch(text) || (prefix != null && command.isEmpty)) {
            _commandDeadline = DateTime.now().add(const Duration(seconds: 7));
            unawaited(SystemSound.play(SystemSoundType.click));
          } else if (command.isNotEmpty &&
              (prefix != null ||
                  (_commandDeadline?.isAfter(DateTime.now()) ?? false))) {
            _listening = false;
            _commandDeadline = null;
            emit('command', command);
            return;
          }
        }
        // Android's recognizer expects a short gap before opening another session.
        await Future<void>.delayed(const Duration(milliseconds: 250));
      }
    } catch (_) {
      if (_listening) emit('off', '호출어를 사용할 수 없어요. 화면의 이전·다음 버튼을 이용해 주세요.');
      _enabled = false;
      _listening = false;
    }
  }
}
