import 'package:flutter_test/flutter_test.dart';
import 'package:onecook/voice/cooking_voice_command.dart';

void main() {
  test('기존 명령과 자연스러운 표현을 같은 동작으로 판별한다', () {
    const examples = {
      '다음': CookingVoiceCommand.next,
      '다음 단계': CookingVoiceCommand.next,
      '다음으로 넘어가 줘': CookingVoiceCommand.next,
      '다음 단계로 넘어가 주세요.': CookingVoiceCommand.next,
      '이전 설명': CookingVoiceCommand.previous,
      '전 단계 보여 줘': CookingVoiceCommand.previous,
      '아까 설명 다시 말해 줘': CookingVoiceCommand.repeat,
      '다시 듣기': CookingVoiceCommand.repeat,
      '이 정도면 됐어?': CookingVoiceCommand.photoCheck,
      '사진으로 확인해 줘': CookingVoiceCommand.photoCheck,
    };

    for (final MapEntry(key: transcript, value: command) in examples.entries) {
      expect(
        classifyCookingVoiceCommand(transcript),
        command,
        reason: transcript,
      );
    }
  });

  test('현재·다음 단계 질문은 단계 이동 명령과 구분한다', () {
    for (final question in [
      '지금 뭐 하면 돼?',
      '현재 단계가 뭐야?',
      '“다음엔 뭐 해야 해？”',
      '다음엔 뭐 해야 돼?',
      '다음에 뭐 해야 해',
      '다음에 뭐 해',
      '다음 단계 알려 줘',
    ]) {
      expect(
        classifyCookingVoiceCommand(question),
        CookingVoiceCommand.stepQuestion,
      );
    }
  });

  test('부정, 복합 문장, 미지원 발화는 조리 단계를 바꾸지 않는다', () {
    for (final transcript in [
      '',
      '다음으로 넘어가지 마',
      '다음은 아직 아니야',
      '다시 말하지 마',
      '사진 확인 안 해도 돼',
      '다음 말고 이전 보여 줘',
      '불났어',
      '다음 주에 카레 만들까?',
    ]) {
      expect(
        classifyCookingVoiceCommand(transcript),
        CookingVoiceCommand.unknown,
        reason: transcript,
      );
    }
  });
}
