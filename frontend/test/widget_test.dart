import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:onecook/main.dart';
import 'package:onecook/prototype/prototype_asset.dart';
import 'package:onecook/prototype/prototype_surface.dart';

void main() {
  testWidgets('앱 시작점은 v7 시안을 연다', (tester) async {
    await tester.pumpWidget(const MyApp());

    expect(find.byType(PrototypeSurface), findsOneWidget);
  });

  test('v7 화면과 기준 레시피 안내 화면을 앱에 포함한다', () async {
    TestWidgetsFlutterBinding.ensureInitialized();
    final html = await rootBundle.loadString(prototypeAsset);
    final screens = RegExp(r'class="scrn(?: on)?" id="([^"]+)"')
        .allMatches(html)
        .map((match) => match.group(1));

    expect(screens, [
      's00',
      's00w',
      'login',
      's01',
      's02',
      's02f',
      's03',
      's03i',
      's03r',
      's03rs',
      's03k',
      's03c',
      's04',
      's05',
      's06',
      's07',
      's07t',
      's07b',
      's07v',
      's08',
      's08s',
      's09',
      's10ok',
      's10adj',
      's10re',
      's10q',
      's10temp',
      's11',
      's12',
      's12e',
      'reference-guide',
    ]);
  });
}
