import 'package:flutter/foundation.dart';

class CookingVideoGestures extends ChangeNotifier {
  bool videoOpen = false;
  VoidCallback? dismissVideo;
  final wakeListeningText = ValueNotifier<String?>(null);

  void updateWakeStatus(String type, String text) {
    if (!videoOpen) return;
    switch (type) {
      case 'listening':
        wakeListeningText.value = '“영상 닫아줘”라고 말해 주세요.';
      case 'transcript':
        if (text.trim().isNotEmpty) wakeListeningText.value = text;
      case 'command':
      case 'waiting':
      case 'off':
        wakeListeningText.value = null;
    }
  }

  @override
  void dispose() {
    videoOpen = false;
    wakeListeningText.dispose();
    super.dispose();
  }

  void closeVideo() => dismissVideo?.call();
  bool _shouldPlay = false;
  final _videoPositions = <String, int>{};

  int? positionFor(String videoId) => _videoPositions[videoId];

  void rememberPosition(String videoId, double seconds) {
    if (!seconds.isFinite || seconds <= 0) return;
    _videoPositions[videoId] = seconds.floor();
  }

  bool get shouldPlay => _shouldPlay;

  bool route(String type) {
    if (type == 'playVideo' || type == 'pauseVideo') {
      if (videoOpen) {
        _shouldPlay = type == 'playVideo';
        notifyListeners();
      }
      return true;
    }
    return videoOpen && (type == 'next' || type == 'previous');
  }
}
