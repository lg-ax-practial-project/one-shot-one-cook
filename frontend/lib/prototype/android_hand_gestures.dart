import 'dart:async';

import 'package:camera/camera.dart';
import 'package:flutter/services.dart';
import 'package:flutter/foundation.dart';

import 'android_wake_word.dart';

class AndroidHandGestures {
  AndroidHandGestures(this.emit);

  static const _channel = MethodChannel('onecook/gestures');
  static const _orientationDegrees = {
    DeviceOrientation.portraitUp: 0,
    DeviceOrientation.landscapeLeft: 90,
    DeviceOrientation.portraitDown: 180,
    DeviceOrientation.landscapeRight: 270,
  };

  final CookingModeEvent emit;
  final preview = ValueNotifier<CameraController?>(null);
  Future<void> _lifecycle = Future<void>.value();
  CameraController? _camera;
  bool _requested = false;
  bool _processing = false;
  String? _candidate;
  String? _lastAction;
  int _candidateAt = 0;
  int? _releasedAt;
  final _clock = Stopwatch()..start();
  int _lastSample = -100;

  Future<void> start() {
    _requested = true;
    return _enqueue(() async {
      if (!_requested || _camera != null) return;
      try {
        final cameras = await availableCameras();
        if (!_requested) return;
        if (cameras.isEmpty) throw StateError('no camera');
        final selected = cameras.firstWhere(
          (camera) => camera.lensDirection == CameraLensDirection.front,
          orElse: () => cameras.first,
        );
        final camera = CameraController(
          selected,
          ResolutionPreset.low,
          enableAudio: false,
          imageFormatGroup: ImageFormatGroup.nv21,
        );
        _camera = camera;
        await camera.initialize();
        if (!_requested) return;
        await _channel.invokeMethod<void>('start');
        if (!_requested) return;
        await camera.startImageStream(
          (image) => unawaited(_analyze(camera, image)),
        );
        if (!_requested) return;
        preview.value = camera;
        emit('ready', '');
      } catch (_) {
        if (_requested) emit('off', '카메라나 손동작 인식을 시작할 수 없어요.');
        _requested = false;
        await _release();
      }
    });
  }

  Future<void> stop() {
    _requested = false;
    return _enqueue(_release);
  }

  Future<void> _enqueue(Future<void> Function() operation) {
    _lifecycle = _lifecycle.then((_) => operation());
    return _lifecycle;
  }

  Future<void> _release() async {
    final camera = _camera;
    _camera = null;
    preview.value = null;
    _candidate = null;
    _lastAction = null;
    _releasedAt = null;
    if (camera == null) return;
    try {
      await camera.dispose();
    } catch (_) {
      // Still close the recognizer if the camera has already been released.
    }
    try {
      await _channel.invokeMethod<void>('stop');
    } on PlatformException {
      // The next start creates its own recognition session.
    }
  }

  Future<void> _analyze(CameraController camera, CameraImage image) async {
    final now = _clock.elapsedMilliseconds;
    if (!_requested ||
        _processing ||
        _camera != camera ||
        now - _lastSample < 100 ||
        image.planes.length != 1) {
      return;
    }
    _processing = true;
    _lastSample = now;
    try {
      final degrees = _orientationDegrees[camera.value.deviceOrientation] ?? 0;
      final front =
          camera.description.lensDirection == CameraLensDirection.front;
      final rotation =
          (camera.description.sensorOrientation +
              (front ? degrees : 360 - degrees)) %
          360;
      final action = await _channel.invokeMethod<String>('frame', {
        'bytes': image.planes.single.bytes,
        'width': image.width,
        'height': image.height,
        'rotation': rotation,
      });
      if (_requested && _camera == camera) _detect(action, now);
    } catch (_) {
      if (_requested && _camera == camera) {
        emit('off', '손동작을 인식할 수 없어요. 화면 버튼을 이용해 주세요.');
        await stop();
      }
    } finally {
      _processing = false;
    }
  }

  void _detect(String? action, int now) {
    if (action == null) {
      _candidate = null;
      _releasedAt ??= now;
      if (now - _releasedAt! >= 300) _lastAction = null;
      return;
    }
    _releasedAt = null;
    if (_candidate != action) {
      _candidate = action;
      _candidateAt = now;
      return;
    }
    final holdMs = action == 'playVideo' ? 300 : 450;
    if (_lastAction != action && now - _candidateAt >= holdMs) {
      _lastAction = action;
      emit(action, '');
    }
  }
}
