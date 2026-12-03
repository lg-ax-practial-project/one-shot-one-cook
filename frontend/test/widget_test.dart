import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:onecook/main.dart';
import 'package:onecook/voice/tts_service.dart';

class RecordingTts implements TtsService {
  final spoken = <String>[];

  @override
  Future<String> speak(String text) async {
    spoken.add(text);
    return '재생 완료';
  }

  @override
  Future<void> dispose() async {}
}

void main() {
  testWidgets('이전과 다시 듣기는 실제 조리 진행을 유지한다', (tester) async {
    final tts = RecordingTts();
    await tester.pumpWidget(MaterialApp(home: CookingPage(tts: tts)));

    Future<void> tap(String label) async {
      await tester.tap(find.text(label));
      await tester.pumpAndSettle();
    }

    const reviewing = '이전 설명 보는 중 · 실제 조리는 2단계 진행 중';

    await tap('이전');
    expect(find.text('첫 단계야.'), findsOneWidget);
    expect(tts.spoken, isEmpty);

    await tap('다음');
    expect(find.text('2 / 3 단계'), findsOneWidget);
    expect(find.text('양파를 썰어줘.'), findsOneWidget);

    await tap('이전');
    expect(find.text('1 / 3 단계'), findsOneWidget);
    expect(find.text('양파를 씻어줘.'), findsOneWidget);
    expect(find.text(reviewing), findsOneWidget);

    await tap('다시 듣기');
    expect(find.text('1 / 3 단계'), findsOneWidget);
    expect(find.text(reviewing), findsOneWidget);

    await tap('다음');
    expect(find.text('2 / 3 단계'), findsOneWidget);
    expect(find.text(reviewing), findsNothing);

    await tap('다음');
    await tap('다음');
    expect(find.text('3 / 3 단계'), findsOneWidget);
    expect(find.text('마지막 단계야.'), findsOneWidget);
    expect(tts.spoken, [
      '양파를 썰어줘.',
      '양파를 씻어줘.',
      '양파를 씻어줘.',
      '양파를 썰어줘.',
      '양파를 그릇에 담아줘.',
    ]);
  });
}
