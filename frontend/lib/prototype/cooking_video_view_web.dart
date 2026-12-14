import 'dart:js_interop';

import 'package:flutter/material.dart';
import 'package:web/web.dart' as web;

import 'cooking_video_gestures.dart';

@JS('oneCookYouTubePlayer')
external _Player _connectPlayer(
  web.HTMLIFrameElement iframe,
  JSFunction onPosition,
);

extension type _Player(JSObject _) implements JSObject {
  external void setPlaying(bool play);
  external void destroy();
}

class CookingVideoView extends StatefulWidget {
  const CookingVideoView({
    super.key,
    required this.url,
    required this.gestures,
    required this.onPosition,
  });

  final Uri url;
  final CookingVideoGestures gestures;
  final ValueChanged<double> onPosition;

  @override
  State<CookingVideoView> createState() => _CookingVideoViewState();
}

class _CookingVideoViewState extends State<CookingVideoView> {
  _Player? _player;

  @override
  void initState() {
    super.initState();
    widget.gestures.addListener(_applyGesture);
  }

  void _applyGesture() => _player?.setPlaying(widget.gestures.shouldPlay);

  @override
  void dispose() {
    widget.gestures.removeListener(_applyGesture);
    _player?.destroy();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final url = widget.url.replace(
      queryParameters: {
        ...widget.url.queryParameters,
        'origin': Uri.base.origin,
      },
    );
    return HtmlElementView.fromTagName(
      tagName: 'div',
      onElementCreated: (element) {
        final frame = web.HTMLIFrameElement()
          ..title = 'YouTube 참고 영상'
          ..referrerPolicy = 'strict-origin-when-cross-origin'
          ..allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen'
          ..src = url.toString();
        frame.style
          ..width = '100%'
          ..height = '100%'
          ..border = '0';
        (element as web.HTMLElement).append(frame);
        _player = _connectPlayer(
          frame,
          ((JSNumber seconds) {
            widget.onPosition(seconds.toDartDouble);
          }).toJS,
        );
      },
    );
  }
}
