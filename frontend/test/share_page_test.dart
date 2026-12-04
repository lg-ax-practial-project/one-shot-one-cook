import 'package:flutter_test/flutter_test.dart';
import 'package:onecook/share/share_page.dart';

void main() {
  Uri sharePage(Map<String, String> params) {
    return Uri.https('example.com', '/share', params);
  }

  const video = 'https://youtu.be/abc123';

  test('url로 공유한 유튜브 링크를 읽는다', () {
    expect(findSharedYouTubeUrl(sharePage({'url': video})), Uri.parse(video));
  });

  test('text 문장 안에서 유튜브 링크를 찾는다', () {
    final page = sharePage({'title': '추천 영상', 'text': '이 영상 봐봐 $video'});
    expect(findSharedYouTubeUrl(page), Uri.parse(video));
  });

  test('링크 없이 글만 공유하면 결과가 없다', () {
    expect(findSharedYouTubeUrl(sharePage({'text': '추천 영상'})), isNull);
  });
}