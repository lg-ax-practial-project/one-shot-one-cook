import 'package:flutter_test/flutter_test.dart';
import 'package:onecook/prototype/cooking_video_gestures.dart';

void main() {
  test('shows wake feedback over video independently of playback', () {
    final gestures = CookingVideoGestures();
    addTearDown(gestures.dispose);
    gestures.addListener(() => fail('Wake feedback must not control playback'));

    gestures.updateWakeStatus('listening', '');
    expect(gestures.wakeListeningText.value, isNull);
    gestures.videoOpen = true;
    for (final terminalEvent in ['waiting', 'command', 'off']) {
      gestures.updateWakeStatus('listening', '');
      expect(gestures.wakeListeningText.value, isNotEmpty);
      gestures.updateWakeStatus('transcript', '영상 닫아줘');
      expect(gestures.wakeListeningText.value, '영상 닫아줘');
      gestures.updateWakeStatus(terminalEvent, '');
      expect(gestures.wakeListeningText.value, isNull);
    }
  });

  test('remembers each video position independently', () {
    final gestures = CookingVideoGestures();
    addTearDown(gestures.dispose);
    expect(gestures.positionFor('first'), isNull);
    gestures.rememberPosition('first', 34.75);
    gestures.rememberPosition('second', 7);
    gestures.rememberPosition('first', 0);
    gestures.rememberPosition('first', double.nan);
    expect(gestures.positionFor('first'), 34);
    expect(gestures.positionFor('second'), 7);
  });

  test('routes playback gestures only while a video is open', () {
    final gestures = CookingVideoGestures();
    addTearDown(gestures.dispose);
    final playback = <bool>[];
    gestures.addListener(() => playback.add(gestures.shouldPlay));

    expect(gestures.route('playVideo'), isTrue);
    expect(gestures.route('next'), isFalse);
    expect(playback, isEmpty);

    gestures.videoOpen = true;
    expect(gestures.route('playVideo'), isTrue);
    expect(gestures.route('pauseVideo'), isTrue);
    expect(gestures.route('next'), isTrue);
    expect(gestures.route('previous'), isTrue);
    expect(gestures.route('off'), isFalse);
    expect(playback, [true, false]);

    gestures.videoOpen = false;
    expect(gestures.route('playVideo'), isTrue);
    expect(gestures.route('previous'), isFalse);
    expect(playback, [true, false]);
  });
}
