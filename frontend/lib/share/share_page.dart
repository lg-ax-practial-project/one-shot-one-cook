import 'package:flutter/material.dart';

Uri? findSharedYouTubeUrl(Uri pageUri) {
  final params = pageUri.queryParameters;
  final pattern = RegExp(r'https?://[^\s<>"“”]+', caseSensitive: false);

  for (final value in [params['url'], params['text']]) {
    if (value == null) continue;

    for (final match in pattern.allMatches(value)) {
      final candidate = match.group(0)!.replaceFirst(
        RegExp(r'[.,!?;:)\]}]+$'),
        '',
      );
      final uri = Uri.tryParse(candidate);
      if (uri == null) continue;

      final host = uri.host.toLowerCase();
      if (host == 'youtu.be' ||
          host == 'youtube.com' ||
          host.endsWith('.youtube.com')) {
        return uri;
      }
    }
  }

  return null;
}

class SharePage extends StatelessWidget {
  const SharePage({super.key, required this.pageUri});

  final Uri pageUri;

  @override
  Widget build(BuildContext context) {
    final link = findSharedYouTubeUrl(pageUri);

    return Scaffold(
      appBar: AppBar(title: const Text('공유받은 영상')),
      body: Padding(
        padding: const EdgeInsets.all(24),
        child: SelectableText(
          link?.toString() ?? '공유 내용에서 유튜브 링크를 찾지 못했어.',
        ),
      ),
    );
  }
}