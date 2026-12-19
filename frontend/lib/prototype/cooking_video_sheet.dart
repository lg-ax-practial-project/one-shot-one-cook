import 'package:flutter/material.dart';
import 'package:pointer_interceptor/pointer_interceptor.dart';
import 'package:url_launcher/url_launcher.dart';

import '../theme/app_theme.dart';
import 'cooking_video_gestures.dart';
import 'cooking_video_view_native.dart'
    if (dart.library.js_interop) 'cooking_video_view_web.dart';

Future<void> showCookingVideoSheet(
  BuildContext context,
  Uri watchUrl, {
  String? stepLabel,
  required CookingVideoGestures gestures,
}) async {
  final id = watchUrl.queryParameters['v']!;
  // `start` is this step's scene from the reference-video map: it wins over
  // the last watched position. Otherwise resume, then the link's own `t`.
  final start =
      int.tryParse(watchUrl.queryParameters['start'] ?? '') ??
      gestures.positionFor(id) ??
      int.tryParse(watchUrl.queryParameters['t']?.replaceAll('s', '') ?? '');
  // F25: a step scene also carries its end; the player stops there. Only
  // together with that scene's own start, never with a resumed position.
  final sceneStart = int.tryParse(watchUrl.queryParameters['start'] ?? '');
  final sceneEnd = int.tryParse(watchUrl.queryParameters['end'] ?? '');
  final embedUrl = Uri.https('www.youtube.com', '/embed/$id', {
    'playsinline': '1',
    'enablejsapi': '1',
    'autoplay': '1',
    if (start != null && start > 0) 'start': '$start',
    if (sceneStart != null && sceneEnd != null && sceneEnd > sceneStart)
      'end': '$sceneEnd',
  });
  gestures.videoOpen = true;
  try {
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      useRootNavigator: true,
      constraints: const BoxConstraints(maxWidth: 680),
      builder: (context) {
        gestures.dismissVideo = () {
          if (context.mounted && ModalRoute.of(context)?.isCurrent == true) {
            Navigator.of(context).pop();
          }
        };
        final content = SafeArea(
          top: false,
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(18, 12, 18, 18),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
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
                if (stepLabel != null && stepLabel.isNotEmpty)
                  Container(
                    padding: const EdgeInsets.all(12),
                    margin: const EdgeInsets.only(bottom: 10),
                    decoration: BoxDecoration(
                      color: AppColors.primarySoft,
                      borderRadius: BorderRadius.circular(14),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const StatusChip('지금 단계'),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(stepLabel, style: AppText.bodyBold),
                        ),
                      ],
                    ),
                  ),
                ClipRRect(
                  borderRadius: BorderRadius.circular(16),
                  child: SizedBox(
                    height: (MediaQuery.sizeOf(context).width * 9 / 16).clamp(
                      200.0,
                      362.0,
                    ),
                    child: CookingVideoView(
                      url: embedUrl,
                      gestures: gestures,
                      onPosition: (seconds) =>
                          gestures.rememberPosition(id, seconds),
                    ),
                  ),
                ),
                const SizedBox(height: 8),
                const Text('닫아도 조리는 그대로예요.', style: AppText.sub),
                const SizedBox(height: 8),
                const Text(
                  '손동작 모드를 켰다면 손바닥을 펼면 재생하고, 주먹을 쥐면 일시정지해요. '
                  '첫 재생이 안 되면 영상의 재생 버튼을 눌러 주세요.',
                  style: AppText.sub,
                ),
                const SizedBox(height: 12),
                PointerInterceptor(
                  child: OutlinedButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('조리로 돌아가기'),
                  ),
                ),
                PointerInterceptor(
                  child: TextButton(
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
                ),
              ],
            ),
          ),
        );
        return Stack(
          children: [
            content,
            Positioned.fill(
              child: IgnorePointer(
                child: ValueListenableBuilder<String?>(
                  valueListenable: gestures.wakeListeningText,
                  builder: (context, text, child) {
                    if (text == null) return const SizedBox.shrink();
                    return ColoredBox(
                      color: Colors.black45,
                      child: Center(
                        child: Semantics(
                          liveRegion: true,
                          child: Card(
                            child: Padding(
                              padding: const EdgeInsets.all(20),
                              child: Column(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  const Icon(Icons.mic_rounded),
                                  const SizedBox(height: 8),
                                  Text(
                                    '듣고 있어요',
                                    style: Theme.of(context)
                                        .textTheme
                                        .titleLarge,
                                  ),
                                  const SizedBox(height: 4),
                                  Text(text, textAlign: TextAlign.center),
                                ],
                              ),
                            ),
                          ),
                        ),
                      ),
                    );
                  },
                ),
              ),
            ),
          ],
        );
      },
    );
  } finally {
    gestures.updateWakeStatus('off', '');
    gestures.dismissVideo = null;
    gestures.videoOpen = false;
  }
}
