import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';
import 'dart:ui_web' as ui_web;

import 'package:flutter/material.dart';
import 'package:web/web.dart' as web;

import '../theme/app_theme.dart';
import '../cooking/cooking_photo_page.dart';
import 'prototype_asset.dart';
import 'cooking_video_gestures.dart';
import 'cooking_video_sheet.dart';
import 'prototype_flow.dart';

@JS('oneCookWakeControl')
external JSPromise<JSAny?> _wakeControl(JSString action, JSFunction callback);

@JS('oneCookKakaoLogin')
external JSPromise<JSString> _kakaoLogin();

@JS('oneCookGoogleLogin')
external JSPromise<JSString> _googleLogin();

@JS('oneCookGestureControl')
external JSPromise<JSAny?> _gestureControl(
  JSString action,
  JSFunction callback,
);

@JS('oneCookPositionGesturePreview')
external void _positionGesturePreview(JSNumber x, JSNumber y, JSNumber width);

class PrototypeSurface extends StatefulWidget {
  const PrototypeSurface({super.key});

  @override
  State<PrototypeSurface> createState() => _PrototypeSurfaceState();
}

class _PrototypeSurfaceState extends State<PrototypeSurface> {
  static const _memberKey = 'oneshotcook.memberProfile';
  static const _guestKey = 'oneshotcook.guest';
  // Written by web/social-login-redirect.js before the page leaves for the server login.
  static const _loginHandoffKey = 'oneshotcook.loginHandoff';
  static const _videoSelectionKey = 'oneshotcook.videoSelection';
  static const _cookingTutorialKey = 'oneshotcook.cookingTutorial.v1';
  late final bool _showCookingTutorial = _shouldShowCookingTutorial();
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
    readVideoSelection: () =>
        web.window.sessionStorage.getItem(_videoSelectionKey),
    writeVideoSelection: (value) =>
        web.window.sessionStorage.setItem(_videoSelectionKey, value),
    readMemberProfile: () {
      try {
        final raw = web.window.sessionStorage.getItem(_memberKey);
        if (raw == null) return null;
        final profile = jsonDecode(raw) as Map<String, dynamic>;
        return (
          name: profile['name'] as String?,
          label: profile['label'] as String,
        );
      } catch (_) {
        return null;
      }
    },
    writeMemberProfile: (profile) {
      try {
        if (profile == null) {
          web.window.sessionStorage.removeItem(_memberKey);
        } else {
          web.window.sessionStorage.setItem(
            _memberKey,
            jsonEncode({'name': profile.name, 'label': profile.label}),
          );
        }
      } catch (_) {
        // Profile display still works within the current page.
      }
    },
    readGuestToken: () {
      try {
        return web.window.sessionStorage.getItem(_guestKey);
      } catch (_) {
        return null;
      }
    },
    takePendingLogin: () {
      try {
        final raw = web.window.sessionStorage.getItem(_loginHandoffKey);
        if (raw == null) return null;
        web.window.sessionStorage.removeItem(_loginHandoffKey);
        final data = jsonDecode(raw);
        if (data
            case {
              'provider': final String provider,
              'handoff': final String handoff,
            }
            when (provider == 'kakao' || provider == 'google')) {
          return (provider: provider, handoff: handoff);
        }
      } catch (_) {
        // A broken record is dropped; the user signs in again.
      }
      return null;
    },
    writeGuestToken: (value) {
      try {
        if (value == null) {
          web.window.sessionStorage.removeItem(_guestKey);
        } else {
          web.window.sessionStorage.setItem(_guestKey, value);
        }
      } catch (_) {
        // The current page can still use its in-memory session.
      }
    },
  );
  web.HTMLIFrameElement? _iframe;
  late final JSFunction _listener = ((web.Event event) {
    unawaited(_handle(event as web.MessageEvent));
  }).toJS;

  @override
  void initState() {
    super.initState();
    web.window.addEventListener('message', _listener);
  }

  bool _shouldShowCookingTutorial() {
    try {
      return web.window.localStorage.getItem(_cookingTutorialKey) != 'seen';
    } catch (_) {
      return true;
    }
  }

  Future<void> _handle(web.MessageEvent event) async {
    final source = _iframe?.contentWindow;
    final data = event.data;
    if (source == null ||
        !source.strictEquals(event.source).toDart ||
        event.origin != 'null' ||
        data == null ||
        !data.isA<JSString>()) {
      return;
    }
    void reply(String value) {
      if (mounted && source.strictEquals(_iframe?.contentWindow).toDart) {
        source.postMessage(value.toJS, '*'.toJS);
      }
    }

    var wire = (data as JSString).toDart;
    final Object? message;
    try {
      message = jsonDecode(wire);
    } on FormatException {
      return;
    }
    if (message case {
      'channel': 'oneCookGesturePreview',
      'x': final num x,
      'y': final num y,
      'width': final num width,
    }) {
      final iframeBounds = _iframe!.getBoundingClientRect();
      _positionGesturePreview(
        (iframeBounds.left + x).toJS,
        (iframeBounds.top + y).toJS,
        width.toJS,
      );
      return;
    }
    if (message
        case {
          'channel': 'oneCookCookingSettings',
          'id': final int id,
          'data': {'settings': final String settings},
        }
        when RegExp(r'^[01]{3}$').hasMatch(settings)) {
      try {
        web.window.localStorage.setItem('onecook.cookingSettings', settings);
        reply(jsonEncode({'channel': 'oneCookReply', 'id': id, 'data': {}}));
      } catch (_) {
        reply(
          jsonEncode({'channel': 'oneCookReply', 'id': id, 'error': '저장 실패'}),
        );
      }
      return;
    }
    if (message case {
      'channel': 'oneCookCookingTutorial',
      'id': final int id,
      'action': 'dismiss',
    }) {
      try {
        web.window.localStorage.setItem(_cookingTutorialKey, 'seen');
      } catch (_) {
        // The current page still remembers the dismissal.
      }
      reply(jsonEncode({'channel': 'oneCookReply', 'id': id, 'data': {}}));
      return;
    }
    if (message
        case {
          'channel': final String channel,
          'id': final int id,
          'action': final String action,
        }
        when channel == 'oneCookWakeControl' ||
            channel == 'oneCookGestureControl') {
      final gesture = channel == 'oneCookGestureControl';
      final emit = ((JSString type, JSString text) {
        if (!mounted || (gesture && _videoGestures.route(type.toDart))) return;
        if (!gesture) _videoGestures.updateWakeStatus(type.toDart, text.toDart);
        reply(
          jsonEncode({
            'channel': gesture ? 'oneCookGestureEvent' : 'oneCookWakeEvent',
            'type': type.toDart,
            'text': text.toDart,
          }),
        );
      }).toJS;
      try {
        await (gesture
                ? _gestureControl(action.toJS, emit)
                : _wakeControl(action.toJS, emit))
            .toDart;
        reply(jsonEncode({'channel': 'oneCookReply', 'id': id, 'data': {}}));
      } catch (_) {
        reply(
          jsonEncode({
            'channel': 'oneCookReply',
            'id': id,
            'error': gesture
                ? '손동작 모드를 사용할 수 없어요. 다음 버튼을 이용해 주세요.'
                : '호출어 모드를 사용할 수 없어요. 화면의 이전·다음 버튼을 이용해 주세요.',
          }),
        );
      }
      return;
    }
    if (message
        case {
          'channel': 'oneCookRequest',
          'id': final int id,
          'action': final String loginAction,
        }
        when loginAction == 'googleLogin' || loginAction == 'kakaoLogin') {
      try {
        final profile = loginAction == 'kakaoLogin'
            ? jsonDecode((await _kakaoLogin().toDart).toDart)
            : jsonDecode((await _googleLogin().toDart).toDart);
        wire = jsonEncode({
          'channel': 'oneCookRequest',
          'id': id,
          'action': 'googleToken',
          'data': {
            ...profile as Map<String, dynamic>,
            'provider': loginAction == 'kakaoLogin' ? 'kakao' : 'google',
          },
        });
      } catch (_) {
        reply(
          jsonEncode({
            'channel': 'oneCookReply',
            'id': id,
            'error': '로그인을 완료하지 못했어요. 팝업 허용 후 다시 시도해 주세요.',
          }),
        );
        return;
      }
    }
    final result = await _flow.handle(
      wire,
      updateProgress: (id, stage) {
        final progress = jsonEncode({
          'channel': 'oneCookProgress',
          'id': id,
          'stage': stage,
        });
        reply(progress);
      },
      updateVoice: (text) {
        reply(jsonEncode({'channel': 'oneCookVoice', 'text': text}));
      },
    );
    if (result != null) reply(result);
  }

  @override
  void dispose() {
    web.window.removeEventListener('message', _listener);
    unawaited(
      _wakeControl(
        'stop'.toJS,
        (() {}).toJS,
      ).toDart.catchError((Object _) => null),
    );
    unawaited(
      _gestureControl(
        'stop'.toJS,
        (() {}).toJS,
      ).toDart.catchError((Object _) => null),
    );
    _flow.dispose();
    _videoGestures.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final asset = Uri.parse(ui_web.assetManager.getAssetUrl(prototypeAsset));
    final shared = Uri.base.path == '/share'
        ? findCookingVideo(
            [
              Uri.base.queryParameters['url'],
              Uri.base.queryParameters['text'],
            ].whereType<String>().join(' '),
          )
        : null;
    String? settings;
    try {
      settings = web.window.localStorage.getItem('onecook.cookingSettings');
    } catch (_) {}
    // Only signal that a login is pending. Its one-time code stays in the host.
    var returningFromLogin = false;
    try {
      returningFromLogin =
          web.window.sessionStorage.getItem(_loginHandoffKey) != null;
    } catch (_) {}
    final source = asset.replace(
      queryParameters: {
        'origin': web.window.location.origin,
        'cookingSettings': ?settings,
        if (returningFromLogin) 'resumeLogin': '1',
        if (_showCookingTutorial) 'cookingTutorial': '1',
        if (shared != null) 'shared': '$shared',
      },
    );

    return Scaffold(
      backgroundColor: AppColors.background,
      body: HtmlElementView.fromTagName(
        tagName: 'iframe',
        onElementCreated: (element) {
          final iframe = element as web.HTMLIFrameElement;
          _iframe = iframe;
          iframe
            ..title = '원샷원쿡'
            ..setAttribute('sandbox', 'allow-scripts')
            ..src = source.toString();
          iframe.style
            ..border = '0'
            ..width = '100%'
            ..height = '100%';
        },
      ),
    );
  }
}
