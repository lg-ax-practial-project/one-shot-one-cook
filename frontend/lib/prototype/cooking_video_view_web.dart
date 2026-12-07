import 'package:flutter/material.dart';
import 'package:web/web.dart' as web;

class CookingVideoView extends StatelessWidget {
  const CookingVideoView({super.key, required this.url});

  final Uri url;

  @override
  Widget build(BuildContext context) {
    return HtmlElementView.fromTagName(
      tagName: 'iframe',
      onElementCreated: (element) {
        final iframe = element as web.HTMLIFrameElement;
        iframe
          ..title = 'YouTube 참고 영상'
          ..referrerPolicy = 'strict-origin-when-cross-origin'
          ..allow = 'encrypted-media; picture-in-picture; fullscreen'
          ..src = url.toString();
        iframe.style
          ..width = '100%'
          ..height = '100%'
          ..border = '0';
      },
    );
  }
}
