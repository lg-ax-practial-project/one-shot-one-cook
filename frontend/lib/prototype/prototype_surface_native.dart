import 'dart:async';
import 'dart:convert';

import 'package:camera/camera.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../cooking/cooking_photo_page.dart';
import '../theme/app_theme.dart';
import 'android_hand_gestures.dart';
import 'android_wake_word.dart';
import 'cooking_video_gestures.dart';
import 'cooking_video_sheet.dart';
import 'prototype_asset.dart';
import 'prototype_flow.dart';

class PrototypeSurface extends StatefulWidget {
  const PrototypeSurface({super.key});

  @override
  State<PrototypeSurface> createState() => _PrototypeSurfaceState();
}

class _PrototypeSurfaceState extends State<PrototypeSurface>
    with WidgetsBindingObserver {
  static const _shareChannel = MethodChannel('onecook/share');
  final _isAndroid = defaultTargetPlatform == TargetPlatform.android;
  final _previewBounds = ValueNotifier<Rect?>(null);
  WebViewController? _controller;
  Uri? _pendingShare;
  String? _guestToken;
  bool _pageReady = false;
  bool _failed = false;

  final _videoGestures = CookingVideoGestures();
  late final _flow = PrototypeFlow(
    captureTaskPhoto: () => CookingPhotoPage.capture(context),
    closeCookingVideo: _videoGestures.closeVideo,
    showCookingVideo: (url, step) => showCookingVideoSheet(
      context,
      url,
      stepLabel: step,
      gestures: _videoGestures,
    ),
    readVideoSelection: () => _isAndroid
        ? _shareChannel.invokeMethod<String>('readVideoSelection')
        : null,
    writeVideoSelection: (value) async {
      if (_isAndroid) {
        await _shareChannel.invokeMethod<void>('writeVideoSelection', value);
      }
    },
    readGuestToken: () => _guestToken,
    writeGuestToken: (value) {
      _guestToken = value;
      if (_isAndroid) unawaited(_writeGuestToken(value));
    },
  );
  late final _wake = AndroidWakeWord(
    () => _flow.speechInput,
    (type, text) => _emitMode('oneCookWakeEvent', type, text),
  );
  late final _gestures = AndroidHandGestures((type, text) {
    if (mounted && !_videoGestures.route(type)) {
      _emitMode('oneCookGestureEvent', type, text);
    }
  });

  @override
  void initState() {
    super.initState();
    if (WebViewPlatform.instance == null) return;
    _controller = WebViewController();
    if (_isAndroid) {
      WidgetsBinding.instance.addObserver(this);
      _shareChannel.setMethodCallHandler((call) async {
        if (call.method == 'shareAvailable') await _readShare();
      });
      unawaited(_readShare());
    }
    unawaited(_open(_controller!));
  }

  Future<void> _writeGuestToken(String? token) async {
    try {
      await _shareChannel.invokeMethod<void>('writeGuestToken', token);
    } on PlatformException {
      // The current app session can keep using its token in memory.
    } on MissingPluginException {
      // There is no Android channel in a widget test.
    }
  }

  Future<void> _restoreGuestToken() async {
    try {
      _guestToken = await _shareChannel.invokeMethod<String>('readGuestToken');
    } on PlatformException {
      _guestToken = null;
    } on MissingPluginException {
      _guestToken = null;
    }
  }

  Future<void> _readShare() async {
    try {
      final text = await _shareChannel.invokeMethod<String>('takeSharedText');
      if (!mounted || text == null) return;
      final video = findCookingVideo(text);
      if (video == null) return;
      _pendingShare = video;
      await _deliverShare();
    } on PlatformException {
      // The share channel may close as the view is torn down.
    } on MissingPluginException {
      // A host such as a widget test may not register the share channel.
    }
  }

  Future<void> _deliverShare() async {
    final video = _pendingShare;
    if (!_pageReady || !mounted || video == null) return;
    _pendingShare = null;
    await _controller!.runJavaScript(
      'window.oneCookReceiveShare(${jsonEncode(video.toString())});',
    );
  }

  Future<void> _send(String wire) async {
    final controller = _controller;
    if (!mounted || controller == null || !_pageReady) return;
    await controller.runJavaScript(
      'window.oneCookReceive(${jsonEncode(wire)});',
    );
  }

  void _emitMode(String channel, String type, String text) {
    if (channel == 'oneCookWakeEvent') {
      _videoGestures.updateWakeStatus(type, text);
    }
    unawaited(
      _send(jsonEncode({'channel': channel, 'type': type, 'text': text})),
    );
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _flow.appResumed();
    if (state != AppLifecycleState.paused) return;
    unawaited(_flow.stopVoice().catchError((Object _) {}));
    unawaited(_wake.stop());
    unawaited(_gestures.stop());
    _emitMode('oneCookWakeEvent', 'off', '');
    _emitMode('oneCookGestureEvent', 'off', '');
  }

  Future<bool> _shouldShowCookingTutorial() async {
    try {
      return await _shareChannel.invokeMethod<bool>('hasSeenCookingTutorial') !=
          true;
    } on PlatformException {
      return true;
    } on MissingPluginException {
      return true;
    }
  }

  Future<void> _dismissCookingTutorial(Object? id) async {
    try {
      await _shareChannel.invokeMethod<void>('dismissCookingTutorial');
    } on PlatformException {
      // The current page has already dismissed the tutorial.
    } on MissingPluginException {
      // The current page has already dismissed the tutorial.
    }
    await _send(jsonEncode({'channel': 'oneCookReply', 'id': id, 'data': {}}));
  }

  Future<void> _open(WebViewController controller) async {
    try {
      if (_isAndroid) await _restoreGuestToken();
      final showTutorial = _isAndroid && await _shouldShowCookingTutorial();
      if (!mounted) return;
      await controller.setBackgroundColor(AppColors.background);
      await controller.setJavaScriptMode(JavaScriptMode.unrestricted);
      await controller.addJavaScriptChannel(
        'OneCookHost',
        onMessageReceived: (message) => unawaited(_handle(message.message)),
      );
      await controller.setNavigationDelegate(
        NavigationDelegate(
          onNavigationRequest: (request) {
            final uri = Uri.tryParse(request.url);
            return uri?.scheme == 'file' && uri!.path.endsWith(prototypeAsset)
                ? NavigationDecision.navigate
                : NavigationDecision.prevent;
          },
          onPageFinished: (_) async {
            await controller.runJavaScript(
              'document.documentElement.setAttribute("data-native", "");',
            );
            if (_isAndroid) {
              await controller.runJavaScript(
                'window.oneCookEnableAndroidCookingModes($showTutorial);',
              );
            }
            if (_isAndroid) {
              final settings = await _shareChannel.invokeMethod<String>(
                'readCookingSettings',
              );
              await controller.runJavaScript(
                'window.oneCookApplySettings(${jsonEncode(settings)});',
              );
            }
            _pageReady = true;
            await _deliverShare();
          },
          onWebResourceError: (error) {
            if (error.isForMainFrame == true && mounted) {
              setState(() => _failed = true);
            }
          },
        ),
      );
      await controller.loadFlutterAsset(prototypeAsset);
    } catch (_) {
      if (mounted) setState(() => _failed = true);
    }
  }

  Future<void> _handle(String message) async {
    Object? payload;
    try {
      payload = jsonDecode(message);
    } on FormatException {
      return;
    }
    if (!mounted || payload is! Map<String, dynamic>) return;
    final channel = payload['channel'];
    switch (channel) {
      case 'oneCookCookingSettings':
        final data = payload['data'];
        final settings = data is Map ? data['settings'] : null;
        if (_isAndroid &&
            settings is String &&
            RegExp(r'^[01]{3}$').hasMatch(settings)) {
          try {
            await _shareChannel.invokeMethod<void>(
              'writeCookingSettings',
              settings,
            );
            await _send(
              jsonEncode({
                'channel': 'oneCookReply',
                'id': payload['id'],
                'data': {},
              }),
            );
          } on PlatformException {
            await _send(
              jsonEncode({
                'channel': 'oneCookReply',
                'id': payload['id'],
                'error': '저장 실패',
              }),
            );
          }
        }
        return;
      case 'oneCookCookingTutorial':
        if (_isAndroid && payload['action'] == 'dismiss') {
          await _dismissCookingTutorial(payload['id']);
        }
        return;
      case 'oneCookGesturePreview':
        if (_isAndroid) _setPreviewBounds(payload);
        return;
      case 'oneCookWakeControl':
      case 'oneCookGestureControl':
        await _controlMode(payload, wake: channel == 'oneCookWakeControl');
        return;
    }

    final result = await _flow.handle(
      message,
      updateProgress: (id, stage) {
        unawaited(
          _send(
            jsonEncode({
              'channel': 'oneCookProgress',
              'id': id,
              'stage': stage,
            }),
          ),
        );
      },
      updateVoice: (text) {
        unawaited(_send(jsonEncode({'channel': 'oneCookVoice', 'text': text})));
      },
    );
    if (result != null) await _send(result);
  }

  Future<void> _controlMode(
    Map<String, dynamic> request, {
    required bool wake,
  }) async {
    String? error;
    try {
      if (!_isAndroid) throw UnsupportedError('Android only');
      final action = request['action'];
      if (wake) {
        switch (action) {
          case 'start':
            _wake.start();
          case 'resume':
            _wake.resume();
          case 'pause':
            await _wake.pause();
          case 'stop':
            await _wake.stop();
          default:
            throw UnsupportedError('Unknown voice action');
        }
      } else {
        switch (action) {
          case 'start':
            await _gestures.start();
          case 'stop':
            await _gestures.stop();
          default:
            throw UnsupportedError('Unknown gesture action');
        }
      }
    } catch (_) {
      error = '이 기기에서 이 기능을 사용할 수 없어요.';
    }
    await _send(
      jsonEncode({
        'channel': 'oneCookReply',
        'id': request['id'],
        if (error != null) 'error': error else 'data': <String, Object?>{},
      }),
    );
  }

  void _setPreviewBounds(Map<String, dynamic> request) {
    final x = request['x'];
    final y = request['y'];
    final width = request['width'];
    _previewBounds.value =
        x is num &&
            y is num &&
            width is num &&
            x.isFinite &&
            y.isFinite &&
            width.isFinite &&
            width > 0
        ? Rect.fromLTWH(
            x.toDouble(),
            y.toDouble(),
            width.toDouble(),
            width * 9 / 16,
          )
        : null;
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    if (_isAndroid && _controller != null) {
      _shareChannel.setMethodCallHandler(null);
      unawaited(_wake.stop().whenComplete(_flow.dispose));
      unawaited(_gestures.stop().whenComplete(_gestures.preview.dispose));
    } else {
      _flow.dispose();
    }
    _previewBounds.dispose();
    _videoGestures.dispose();
    super.dispose();
  }

  Future<void> _goBack(WebViewController controller) async {
    if (await controller.canGoBack()) {
      await controller.goBack();
    } else {
      await SystemNavigator.pop();
    }
  }

  @override
  Widget build(BuildContext context) {
    final controller = _controller;
    if (controller == null || _failed) {
      return Scaffold(
        body: Center(
          child: Text(_failed ? '화면을 열지 못했어요.' : 'Chrome 또는 Android에서 열어 주세요.'),
        ),
      );
    }

    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) unawaited(_goBack(controller));
      },
      child: Scaffold(
        backgroundColor: AppColors.background,
        body: SafeArea(
          child: Stack(
            children: [
              WebViewWidget(controller: controller),
              if (_isAndroid)
                ValueListenableBuilder(
                  valueListenable: _previewBounds,
                  builder: (context, bounds, _) {
                    if (bounds == null) return const SizedBox.shrink();
                    return Positioned.fromRect(
                      rect: bounds,
                      child: IgnorePointer(
                        child: ValueListenableBuilder(
                          valueListenable: _gestures.preview,
                          builder: (context, camera, _) {
                            if (camera == null) return const SizedBox.shrink();
                            return ClipRRect(
                              borderRadius: BorderRadius.circular(8),
                              child: CameraPreview(camera),
                            );
                          },
                        ),
                      ),
                    );
                  },
                ),
            ],
          ),
        ),
      ),
    );
  }
}
