import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../theme/app_theme.dart';
import '../cooking/cooking_photo_page.dart';
import 'prototype_asset.dart';
import 'cooking_video_sheet.dart';
import 'prototype_flow.dart';

class PrototypeSurface extends StatefulWidget {
  const PrototypeSurface({super.key});

  @override
  State<PrototypeSurface> createState() => _PrototypeSurfaceState();
}

class _PrototypeSurfaceState extends State<PrototypeSurface> {
  WebViewController? _controller;
  late final _flow = PrototypeFlow(
    captureTaskPhoto: () => CookingPhotoPage.capture(context),
    showCookingVideo: (url, step) =>
        showCookingVideoSheet(context, url, stepLabel: step),
  );
  bool _failed = false;

  @override
  void initState() {
    super.initState();
    if (WebViewPlatform.instance == null) return;
    _controller = WebViewController();
    unawaited(_open(_controller!));
  }

  Future<void> _open(WebViewController controller) async {
    try {
      await controller.setBackgroundColor(AppColors.background);
      await controller.setJavaScriptMode(JavaScriptMode.unrestricted);
      await controller.addJavaScriptChannel(
        'OneCookHost',
        onMessageReceived: (message) {
          unawaited(_handle(controller, message.message));
        },
      );
      await controller.setNavigationDelegate(
        NavigationDelegate(
          onNavigationRequest: (request) {
            final uri = Uri.tryParse(request.url);
            return uri?.scheme == 'file' && uri!.path.endsWith(prototypeAsset)
                ? NavigationDecision.navigate
                : NavigationDecision.prevent;
          },
          onPageFinished: (_) => controller.runJavaScript(
            'document.documentElement.setAttribute("data-native", "");',
          ),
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

  Future<void> _handle(WebViewController controller, String message) async {
    Future<void> reply(String value) async {
      if (mounted) {
        await controller.runJavaScript(
          'window.oneCookReceive(${jsonEncode(value)});',
        );
      }
    }

    final result = await _flow.handle(
      message,
      updateProgress: (id, stage) {
        final progress = jsonEncode({
          'channel': 'oneCookProgress',
          'id': id,
          'stage': stage,
        });
        unawaited(reply(progress));
      },
      updateVoice: (text) {
        unawaited(reply(jsonEncode({'channel': 'oneCookVoice', 'text': text})));
      },
    );
    if (result != null) await reply(result);
  }

  @override
  void dispose() {
    _flow.dispose();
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
        body: SafeArea(child: WebViewWidget(controller: controller)),
      ),
    );
  }
}
