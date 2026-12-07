// 조리 단계 "미리 알림" 카드 (v7 목업 S07 · 미리 알림)
//
// 연기·화재 같은 위험 팝업 대신, 그 단계에서 실수하기 쉬운 점을
// 지시문 바로 아래에 미리 알려 줍니다. 빨간색이 아닌 카레색 계열이라
// 겁주지 않고 "알아두면 좋은 팁"처럼 보입니다.
//
// 사용 예 (조리 진행 화면, 지시문 Text 바로 아래):
//   if (step.tip != null)
//     CookingTip(title: step.tip!.title, message: step.tip!.message),
//
//   CookingTip(
//     title: '바닥이 눌어붙기 쉬워요',
//     message: '카레가 걸쭉해지면 바닥까지 긁듯이 자주 저어주세요',
//   )
//
// 대비: 제목 #2E2219, 본문 #7A4A06 on #FCE9CC = 6.3:1 (WCAG AA 통과)

import 'package:flutter/material.dart';

import 'app_theme.dart';

class CookingTip extends StatelessWidget {
  const CookingTip({
    super.key,
    required this.title,
    required this.message,
    this.icon = Icons.soup_kitchen_outlined,
  });

  /// 한 줄 요약. 예) 바닥이 눌어붙기 쉬워요
  final String title;

  /// 무엇을 하면 되는지. 예) 바닥까지 긁듯이 자주 저어주세요
  final String message;

  final IconData icon;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      container: true,
      label: '미리 알림. $title. $message',
      child: ExcludeSemantics(
        child: Container(
          padding: const EdgeInsets.fromLTRB(13, 11, 13, 11),
          decoration: BoxDecoration(
            color: AppColors.primarySoft,
            borderRadius: BorderRadius.circular(16),
          ),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                width: 34,
                height: 34,
                decoration: BoxDecoration(
                  color: AppColors.surface,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Icon(icon, size: 20, color: AppColors.textLink),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      title,
                      style: AppText.bodyBold.copyWith(fontSize: 14.5),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      message,
                      style: AppText.sub.copyWith(color: AppColors.infoText),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
