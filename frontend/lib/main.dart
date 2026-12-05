import 'dart:async';

import 'package:flutter/material.dart';

import 'voice/stt_service.dart';
import 'voice/tts_service.dart';

import 'cooking/cooking_photo_page.dart';

import 'package:flutter/foundation.dart'
    show TargetPlatform, defaultTargetPlatform, kIsWeb;

import 'share/share_page.dart';

import 'menu/ingredient_photo_page.dart';

import 'auth/guest_photo_entry_page.dart';

void main() {
  runApp(const MyApp());
}

class MyApp extends StatelessWidget {
  const MyApp({super.key});

  @override
  Widget build(BuildContext context) {
    final isSharePage = kIsWeb && Uri.base.path == '/share';

    return MaterialApp(
      home: isSharePage ? SharePage(pageUri: Uri.base) : const CookingPage(),
    );
  }
}

class CookingPage extends StatefulWidget {
  const CookingPage({super.key, this.tts});

  final TtsService? tts;

  @override
  State<CookingPage> createState() => _CookingPageState();
}

class _CookingPageState extends State<CookingPage> {
  late final tts = widget.tts ?? TtsService();
  final stt = SttService();

  final steps = ['양파를 씻어줘.', '양파를 썰어줘.', '양파를 그릇에 담아줘.'];

  int step = 0;
  int viewStep = 0;
  bool busy = false;
  String status = '버튼을 눌러 시작해.';
  String heard = '';

  void showStatus(String message) {
    if (mounted) setState(() => status = message);
  }

  Future<void> runAction(Future<void> Function() action) async {
    if (busy) return;
    setState(() => busy = true);

    try {
      await action();
    } catch (error) {
      debugPrint('음성 오류: $error');
      showStatus('음성 처리에 실패했어. 다시 시도하거나 버튼을 사용해.');
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> nextStep() async {
    if (viewStep == steps.length - 1) {
      showStatus('마지막 단계야.');
      return;
    }

    setState(() {
      if (viewStep == step) {
        step++;
      }
      viewStep++;
    });

    await readStep();
  }

  Future<void> previousStep() async {
    if (viewStep == 0) {
      showStatus('첫 단계야.');
      return;
    }

    setState(() => viewStep--);
    await readStep();
  }

  Future<void> readStep() async {
    showStatus('안내 읽는 중…');
    final message = await tts.speak(steps[viewStep]);
    showStatus(message);
  }

  Future<void> listen() async {
    setState(() => heard = '');

    final words = await stt.listen(
      onStatus: showStatus,
      onWords: (text) {
        if (mounted) setState(() => heard = text);
      },
    );

    if (!mounted || words == null) return;

    await handleCommand(words);
  }

  Future<void> openPhotoPage() async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (_) => const CookingPhotoPage(
          guideText: '확인할 재료나 음식이 화면 가운데에 오도록 맞춰 주세요.',
        ),
      ),
    );
  }

  Future<void> handleCommand(String words) async {
    final command = words.replaceAll(RegExp(r'[\s.,!?]'), '');

    switch (command) {
      case '다음':
        await nextStep();
        return;
      case '이전':
      case '이전설명':
        await previousStep();
        return;
      case '다시듣기':
      case '다시말해줘':
        await readStep();
        return;
      case '이정도면됐어':
        await openPhotoPage();
        return;
      default:
        showStatus('“다음”, “이전”, “다시 듣기”, “이 정도면 됐어?” 중 하나를 말해줘.');
    }
  }

  void resetSteps() {
    setState(() {
      step = 0;
      viewStep = 0;
      heard = '';
      status = '첫 단계로 돌아왔어.';
    });
  }

  @override
  void dispose() {
    unawaited(stt.dispose());
    unawaited(tts.dispose());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('원샷원쿡 음성 테스트')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(24),
          children: [
            Text('${viewStep + 1} / ${steps.length} 단계'),
            if (viewStep < step) Text('이전 설명 보는 중 · 실제 조리는 ${step + 1}단계 진행 중'),
            Text(steps[viewStep], style: const TextStyle(fontSize: 26)),
            const SizedBox(height: 20),
            Text(status),
            if (heard.isNotEmpty) Text('인식한 말 · $heard'),
            const SizedBox(height: 20),
            FilledButton(
              onPressed: busy ? null : () => runAction(listen),
              child: const Text('마이크'),
            ),
            OutlinedButton(
              onPressed: busy ? null : () => runAction(readStep),
              child: const Text('다시 듣기'),
            ),
            OutlinedButton(
              onPressed: busy ? null : () => runAction(previousStep),
              child: const Text('이전'),
            ),
            OutlinedButton(
              onPressed: busy ? null : () => runAction(nextStep),
              child: const Text('다음'),
            ),
            OutlinedButton(
              onPressed: busy ? null : () => runAction(openPhotoPage),
              child: const Text('상태 확인'),
            ),
            OutlinedButton(
              onPressed: () {
                Navigator.of(context).push(
                  MaterialPageRoute<void>(
                    builder: (_) =>
                        !kIsWeb &&
                            defaultTargetPlatform == TargetPlatform.android
                        ? const GuestPhotoEntryPage()
                        : const IngredientPhotoPage(),
                  ),
                );
              },
              child: const Text('재료 사진으로 시작'),
            ),
            TextButton(
              onPressed: busy ? null : resetSteps,
              child: const Text('처음부터'),
            ),
          ],
        ),
      ),
    );
  }
}
