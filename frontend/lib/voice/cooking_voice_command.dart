enum CookingVoiceCommand {
  next,
  previous,
  repeat,
  photoCheck,
  stepQuestion,
  unknown,
}

final _voiceSeparators = RegExp(r'''[\s.,!?…。，！？"'“”‘’]+''');

CookingVoiceCommand classifyCookingVoiceCommand(String transcript) =>
    switch (transcript.replaceAll(_voiceSeparators, '')) {
      '다음' ||
      '다음단계' ||
      '다음으로' ||
      '다음으로넘어가줘' ||
      '다음단계로넘어가줘' ||
      '다음단계로넘어가주세요' => CookingVoiceCommand.next,
      '이전' ||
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
      '다음엔뭐해야해' ||
      '다음엔뭐해야돼' ||
      '다음에뭐해야해' ||
      '다음에뭐해야돼' ||
      '다음에뭐해' ||
      '다음단계알려줘' ||
      '다음단계가뭐야' ||
      '다음단계는뭐야' ||
      '지금뭐하면돼' ||
      '지금뭐해야해' ||
      '지금뭐해야돼' ||
      '현재단계알려줘' ||
      '현재단계가뭐야' ||
      '이번단계는뭐야' => CookingVoiceCommand.stepQuestion,
      _ => CookingVoiceCommand.unknown,
    };
