import 'package:flutter/foundation.dart';

class CookingVideoGestures extends ChangeNotifier {
  bool videoOpen = false;
  VoidCallback? dismissVideo;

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
