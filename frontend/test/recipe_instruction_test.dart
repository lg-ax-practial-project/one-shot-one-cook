import 'package:flutter_test/flutter_test.dart';
import 'package:onecook/prototype/recipe_instruction.dart';

void main() {
  test('레시피 문장의 어미를 바꾸고 분량과 조리 조건을 보존한다', () {
    expect(
      politeRecipeInstruction('감자 60g을 썬다. 물 400g을 넣는다. 30분 정도 숙성 시켜준다.'),
      '감자 60g을 썰어요. 물 400g을 넣어요. 30분 정도 숙성 시켜 주세요.',
    );
    expect(
      politeRecipeInstruction('약불로 3분 볶는다\n간장을 넣어 섞어주세요.'),
      '약불로 3분 볶아요\n간장을 넣어 섞어주세요.',
    );
  });

  test('이미 해요체인 안내와 재료 이름은 그대로 보존한다', () {
    expect(politeRecipeInstruction('불을 줄여 주세요.'), '불을 줄여 주세요.');
    expect(politeRecipeInstruction('달걀 2개 · 감자 60g'), '달걀 2개 · 감자 60g');
  });
}
