enum CookingVoiceCommand {
  next,
  confirmNext,
  openVideo,
  closeVideo,
  previous,
  repeat,
  photoCheck,
  openPreparationHelp,
  stepQuestion,
  unknown,
}

final _voiceSeparators = RegExp(r'''[\s.,!?…。，！？"'“”‘’]+''');
final _questionMark = RegExp(r'[?？]');
const _nextCommands = {
  '다음',
  '다음으로',
  '다음단계',
  '다음단계로',
  '다음거',
  '다음꺼',
  '다음으로가자',
  '다음으로넘어가자',
  '다음단계로넘어가자',
  '넘어가자',
};

Future<CookingVoiceCommand> resolveCookingVoiceCommand(
  String transcript, {
  required Future<String?> Function(String) classifyOnServer,
}) async {
  final text = transcript.trim();
  if (text.isEmpty) return CookingVoiceCommand.unknown;

  final compact = text.replaceAll(_voiceSeparators, '');
  if (!_questionMark.hasMatch(text) &&
      _nextCommands.contains(compact)) {
    return CookingVoiceCommand.next;
  }
  final local = _localCookingVoiceCommand(text);
  if (local != null) return local;

  return switch (await classifyOnServer(text)) {
    'next_step' => CookingVoiceCommand.next,
    // The server guessed "next" from free words: ask before moving.
    'confirm_next_step' => CookingVoiceCommand.confirmNext,
    'open_video' => CookingVoiceCommand.openVideo,
    'close_video' => CookingVoiceCommand.closeVideo,
    'previous_step' => CookingVoiceCommand.previous,
    'repeat_step' => CookingVoiceCommand.repeat,
    'photo_check' => CookingVoiceCommand.photoCheck,
    'open_preparation_help' => CookingVoiceCommand.openPreparationHelp,
    'cooking_question' => CookingVoiceCommand.stepQuestion,
    _ => CookingVoiceCommand.unknown,
  };
}

CookingVoiceCommand? _localCookingVoiceCommand(String transcript) =>
    switch (transcript.replaceAll(_voiceSeparators, '')) {
      '이전' ||
      '이전으로' ||
      '이전설명' ||
      '이전단계' ||
      '이전단계보여줘' ||
      '이전단계보여주세요' ||
      '이전단계로돌아가줘' ||
      '전단계보여줘' => CookingVoiceCommand.previous,
      '다시듣기' ||
      '다시말해줘' ||
      '다시말해주세요' ||
      '다시읽어줘' ||
      '다시설명해줘' ||
      '한번더말해줘' ||
      '아까설명다시말해줘' => CookingVoiceCommand.repeat,
      '사진확인' ||
      '사진으로확인해줘' ||
      '상태확인' ||
      '상태확인해줘' ||
      '이정도면됐어' ||
      '이정도면됐나요' ||
      '이정도면괜찮아' => CookingVoiceCommand.photoCheck,
      _ => null,
    };
