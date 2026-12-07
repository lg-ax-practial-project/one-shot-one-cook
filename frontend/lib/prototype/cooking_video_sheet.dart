import 'package:flutter/material.dart';
import 'package:pointer_interceptor/pointer_interceptor.dart';
import 'package:url_launcher/url_launcher.dart';

import 'cooking_video_view_native.dart'
    if (dart.library.js_interop) 'cooking_video_view_web.dart';

Future<void> showCookingVideoSheet(BuildContext context, Uri watchUrl) async {
  final id = watchUrl.queryParameters['v']!;
  final start = int.tryParse(
    watchUrl.queryParameters['t']?.replaceAll('s', '') ?? '',
  );
  final embedUrl = Uri.https('www.youtube.com', '/embed/$id', {
    'playsinline': '1',
    if (start != null && start > 0) 'start': '$start',
  });
  await showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    useRootNavigator: true,
    constraints: const BoxConstraints(maxWidth: 680),
    builder: (context) => SafeArea(
      top: false,
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(18, 12, 18, 18),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    '참고 영상',
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                ),
                PointerInterceptor(
                  child: IconButton(
                    onPressed: () => Navigator.of(context).pop(),
                    icon: const Icon(Icons.close),
                    tooltip: '영상 닫기',
                  ),
                ),
              ],
            ),
            SizedBox(
              height: (MediaQuery.sizeOf(context).width * 9 / 16).clamp(
                200.0,
                362.0,
              ),
              width: double.infinity,
              child: CookingVideoView(url: embedUrl),
            ),
            TextButton(
              onPressed: () async {
                final opened = await launchUrl(
                  watchUrl,
                  mode: LaunchMode.externalApplication,
                );
                if (!opened && context.mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(content: Text('YouTube를 열지 못했어요.')),
                  );
                }
              },
              child: const Text('YouTube에서 열기'),
            ),
          ],
        ),
      ),
    ),
  );
}
