import 'dart:async';

import 'package:flutter/material.dart';
import 'package:webview_flutter/webview_flutter.dart';

class CookingVideoView extends StatefulWidget {
  const CookingVideoView({super.key, required this.url});

  final Uri url;

  @override
  State<CookingVideoView> createState() => _CookingVideoViewState();
}

class _CookingVideoViewState extends State<CookingVideoView> {
  late final _controller = WebViewController();
  bool _failed = false;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  Future<void> _load() async {
    try {
      await _controller.setJavaScriptMode(JavaScriptMode.unrestricted);
      await _controller.setNavigationDelegate(
        NavigationDelegate(
          onNavigationRequest: (request) {
            final url = Uri.tryParse(request.url);
            return !request.isMainFrame ||
                    (url?.scheme == 'https' &&
                        url?.host == widget.url.host &&
                        url?.path == widget.url.path)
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
      await _controller.loadRequest(
        widget.url,
        headers: {'Referer': 'https://com.example.onecook/'},
      );
    } catch (_) {
      if (mounted) setState(() => _failed = true);
    }
  }

  @override
  Widget build(BuildContext context) => _failed
      ? const Center(child: Text('영상을 불러오지 못했어요.'))
      : WebViewWidget(controller: _controller);
}
