import 'package:flutter_test/flutter_test.dart';
import 'package:onecook/voice/cooking_voice_command.dart';

void main() {
  test('기존 이전·다시 듣기·사진 명령은 앱에서 바로 처리한다', () async {
    const examples = {
      '이전 설명': CookingVoiceCommand.previous,
      '이전으로': CookingVoiceCommand.previous,
      '전 단계 보여 줘': CookingVoiceCommand.previous,
      '아까 설명 다시 말해 줘': CookingVoiceCommand.repeat,
      '다시 듣기': CookingVoiceCommand.repeat,
      '이 정도면 됐어?': CookingVoiceCommand.photoCheck,
      '사진으로 확인해 줘': CookingVoiceCommand.photoCheck,
    };
    for (final MapEntry(key: transcript, value: command) in examples.entries) {
      expect(
        await resolveCookingVoiceCommand(
          transcript,
          classifyOnServer: (_) async => fail('로컬 명령을 서버로 보냈어요.'),
        ),
        command,
      );
    }
  });

  test('분명한 다음 명령은 앱에서 처리한다', () async {
    for (final transcript in [
      '다음',
      '다음.',
      '다음으로',
      '다음 단계',
      '넘어가자',
      '다음으로 넘어가자',
      '다음으로 넘어가자!',
    ]) {
      expect(
        await resolveCookingVoiceCommand(
          transcript,
          classifyOnServer: (_) async => fail('분명한 이동 명령을 서버로 보냈어요.'),
        ),
        CookingVoiceCommand.next,
      );
    }
  });

  test('서버의 응답에 따라 이동, 질문, 동작 없음을 구분한다', () async {
    const responses = {
      '다음 단계로 넘어가자!': 'next_step',
      '다음엔 뭐 해야 해?': 'cooking_question',
      '지금 뭐 하면 돼?': 'cooking_question',
      '다음으로 넘어가지 마': 'no_action',
      '다음으로 넘어가도 돼?': 'cooking_question',
      '다음?': 'no_action',
      '다음으로 넘어가자?': 'no_action',
      '다음으로 넘어가자? 아직 아니야': 'no_action',
      '인식하지 못한 응답': 'unrecognized',
      '이제 슬슬 진행할까': 'confirm_next_step',
      '영상 좀 틀어 줄래': 'open_video',
      '영상 그만 볼래': 'close_video',
    };
    const expected = {
      'next_step': CookingVoiceCommand.next,
      'confirm_next_step': CookingVoiceCommand.confirmNext,
      'open_video': CookingVoiceCommand.openVideo,
      'close_video': CookingVoiceCommand.closeVideo,
      'cooking_question': CookingVoiceCommand.stepQuestion,
    };

    for (final MapEntry(key: transcript, value: intent) in responses.entries) {
      expect(
        await resolveCookingVoiceCommand(
          ' $transcript ',
          classifyOnServer: (text) async {
            expect(text, transcript);
            return intent;
          },
        ),
        expected[intent] ?? CookingVoiceCommand.unknown,
      );
    }
  });

  test('빈 문장을 서버로 보내지 않는다', () async {
    expect(
      await resolveCookingVoiceCommand(
        ' ',
        classifyOnServer: (_) async => fail('빈 문장을 서버로 보냈어요.'),
      ),
      CookingVoiceCommand.unknown,
    );
  });
}
