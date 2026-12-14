import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:webview_flutter/webview_flutter.dart';
import 'package:webview_flutter_android/webview_flutter_android.dart';

import 'cooking_video_gestures.dart';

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
  late final _controller = WebViewController();
  static const _playerOrigin = 'https://com.example.onecook';
  bool _failed = false;

  @override
  void initState() {
    super.initState();
    widget.gestures.addListener(_onGesture);
    unawaited(_load());
  }

  void _onGesture() => unawaited(_applyGesture(widget.gestures.shouldPlay));

  Future<void> _applyGesture(bool play) async {
    try {
      await _controller.runJavaScript(
        'window.cookingPlayer?.setPlaying($play)',
      );
    } on PlatformException {
      // Ignore a gesture during WebView teardown.
    }
  }

  @override
  void dispose() {
    widget.gestures.removeListener(_onGesture);
    super.dispose();
  }

  Future<void> _load() async {
    try {
      await _controller.setJavaScriptMode(JavaScriptMode.unrestricted);
      await _controller.addJavaScriptChannel(
        'OneCookVideoPosition',
        onMessageReceived: (message) {
          final seconds = double.tryParse(message.message);
          if (mounted && seconds != null) widget.onPosition(seconds);
        },
      );
      if (_controller.platform case final AndroidWebViewController android) {
        await android.setMediaPlaybackRequiresUserGesture(false);
      }
      await _controller.setNavigationDelegate(
        NavigationDelegate(
          onNavigationRequest: (request) {
            final url = Uri.tryParse(request.url);
            return !request.isMainFrame ||
                    (url?.toString() == '$_playerOrigin/')
                ? NavigationDecision.navigate
                : NavigationDecision.prevent;
          },
          onWebResourceError: (error) {
            if (mounted && error.isForMainFrame == true) {
              setState(() => _failed = true);
            }
          },
        ),
      );
      final script = await rootBundle.loadString(
        'assets/prototype_v7/youtube-player.js',
      );
      if (!mounted) return;
      final url = widget.url.replace(
        queryParameters: {
          ...widget.url.queryParameters,
          'origin': _playerOrigin,
        },
      );
      final source = const HtmlEscape(HtmlEscapeMode.attribute).convert('$url');
      await _controller.loadHtmlString('''
<!doctype html>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="strict-origin-when-cross-origin">
<style>html,body,iframe{width:100%;height:100%;border:0;margin:0;background:#000}iframe{display:block}</style>
<iframe id="video" src="$source" allow="autoplay; encrypted-media; picture-in-picture; fullscreen"></iframe>
<script>$script
window.cookingPlayer = window.oneCookYouTubePlayer(
  document.getElementById('video'),
  seconds => OneCookVideoPosition.postMessage(String(seconds)),
);
</script>
''', baseUrl: '$_playerOrigin/');
    } catch (_) {
      if (mounted) setState(() => _failed = true);
    }
  }

  @override
  Widget build(BuildContext context) => _failed
      ? const Center(child: Text('영상을 불러오지 못했어요.'))
      : WebViewWidget(controller: _controller);
}
