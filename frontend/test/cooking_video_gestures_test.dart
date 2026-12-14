import 'package:flutter_test/flutter_test.dart';
import 'package:onecook/prototype/cooking_video_gestures.dart';

void main() {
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
