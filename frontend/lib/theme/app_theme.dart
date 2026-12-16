// 원샷원쿡 D2 v3 · 공통 화면 색상은 assets/prototype_v7/screens.css와 맞춥니다.

import 'package:flutter/material.dart';

/// 색상 토큰. 화면 코드에서는 Color(0x...) 대신 이 이름을 쓰세요.
abstract final class AppColors {
  // 바탕
  static const background = Color(0xFFFBF9F4); // 앱 배경(크림)
  static const surface = Color(0xFFFFFFFF); // 카드
  static const surfaceMuted = Color(0xFFF3EBDD); // 세그먼트·입력 보조 면
  static const outline = Color(0xFFE8E3D9); // 테두리(흰 버튼, 입력칸)

  // 주 색상
  static const primary = Color(0xFFB84D2D); // 테라코타: 주 버튼, 진행 막대
  static const onPrimary = Color(0xFFFFFFFF);
  static const primarySoft = Color(0xFFF8E8DF); // 아이콘 바탕, 안내 카드

  // 글자
  static const text = Color(0xFF292824); // 제목·본문
  static const textSub = Color(0xFF6B655B); // 보조 설명
  static const textFaint = Color(0xFF6B655B); // 대기 중 단계·힌트
  static const textLink = Color(0xFFB84D2D); // 텍스트 버튼
  static const disabled = Color(0xFF999999); // 비활성 전용

  // 상태 칩 (글자 / 바탕)
  static const okText = Color(0xFF92391E); // 정상·찾은 재료
  static const okBg = Color(0xFFF8E8DF);
  static const infoText = Color(0xFF92391E); // 기본·확실하지 않음·재촬영
  static const infoBg = Color(0xFFF8E8DF);
  static const lgText = Color(0xFFA50034); // LG 가전 설정값
  static const lgBg = Color(0xFFFBE5EC);
  static const mockText = Color(0xFF5A3E8A); // 시연용(Mock) 표시
  static const mockBg = Color(0xFFEDE7F6);

  // 위험 (연기·화재 등 진행 보류)
  static const danger = Color(0xFFB5361C); // 흰 글자 6.0:1
  static const onDanger = Color(0xFFFFFFFF);

  // 어두운 면 (카메라 화면, 음성 바, 토스트)
  static const dark = Color(0xFF292824);
  static const onDark = Color(0xFFFBF9F4);
}

/// 간격·모양 토큰
abstract final class AppSizes {
  static const pagePadding = 21.0; // 화면 좌우 여백
  static const gap = 12.0; // 요소 사이 기본 간격
  static const buttonHeight = 55.0;
  static const buttonRadius = 16.0;
  static const cardRadius = 17.0;
  static const chipRadius = 99.0;
  static const sheetRadius = 26.0;
}

/// 글자 스타일 토큰
abstract final class AppText {
  static const _f = 'Pretendard';
  static const title = TextStyle(
    fontFamily: _f,
    fontSize: 21,
    fontWeight: FontWeight.w800,
    height: 1.25,
    letterSpacing: -0.4,
    color: AppColors.text,
  );
  static const step = TextStyle(
    fontFamily: _f,
    fontSize: 23,
    fontWeight: FontWeight.w800,
    height: 1.3,
    letterSpacing: -0.4,
    color: AppColors.text,
  ); // 조리 지시문
  static const body = TextStyle(
    fontFamily: _f,
    fontSize: 15,
    fontWeight: FontWeight.w400,
    height: 1.45,
    color: AppColors.text,
  );
  static const bodyBold = TextStyle(
    fontFamily: _f,
    fontSize: 15,
    fontWeight: FontWeight.w700,
    height: 1.45,
    color: AppColors.text,
  );
  static const sub = TextStyle(
    fontFamily: _f,
    fontSize: 13.5,
    fontWeight: FontWeight.w400,
    height: 1.45,
    color: AppColors.textSub,
  );
  static const button = TextStyle(
    fontFamily: _f,
    fontSize: 16,
    fontWeight: FontWeight.w700,
  );
  static const chip = TextStyle(
    fontFamily: _f,
    fontSize: 12.5,
    fontWeight: FontWeight.w700,
  );
}

abstract final class AppTheme {
  static ThemeData get light {
    const scheme = ColorScheme(
      brightness: Brightness.light,
      primary: AppColors.primary,
      onPrimary: AppColors.onPrimary,
      primaryContainer: AppColors.primarySoft,
      onPrimaryContainer: AppColors.infoText,
      secondary: AppColors.okText,
      onSecondary: Colors.white,
      secondaryContainer: AppColors.okBg,
      onSecondaryContainer: AppColors.okText,
      error: AppColors.danger,
      onError: AppColors.onDanger,
      surface: AppColors.background,
      onSurface: AppColors.text,
      onSurfaceVariant: AppColors.textSub,
      surfaceContainerLowest: AppColors.surface,
      surfaceContainerHighest: AppColors.surfaceMuted,
      outline: AppColors.outline,
      outlineVariant: AppColors.outline,
    );

    final buttonShape = RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(AppSizes.buttonRadius),
    );
    const buttonSize = Size.fromHeight(AppSizes.buttonHeight);

    return ThemeData(
      useMaterial3: true,
      colorScheme: scheme,
      scaffoldBackgroundColor: AppColors.background,
      fontFamily: 'Pretendard',
      textTheme: const TextTheme(
        headlineSmall: AppText.title,
        titleLarge: AppText.step,
        titleMedium: AppText.bodyBold,
        bodyLarge: AppText.body,
        bodyMedium: AppText.body,
        bodySmall: AppText.sub,
        labelLarge: AppText.button,
        labelSmall: AppText.chip,
      ),
      appBarTheme: const AppBarTheme(
        backgroundColor: AppColors.background,
        foregroundColor: AppColors.text,
        elevation: 0,
        scrolledUnderElevation: 0,
        centerTitle: false,
        titleTextStyle: TextStyle(
          fontFamily: 'Pretendard',
          fontSize: 17,
          fontWeight: FontWeight.w700,
          color: AppColors.text,
        ),
      ),
      // 주 버튼: 테라코타 + 흰 글자
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          backgroundColor: AppColors.primary,
          foregroundColor: AppColors.onPrimary,
          disabledBackgroundColor: const Color(0xFFEDE3D6),
          disabledForegroundColor: AppColors.disabled,
          minimumSize: buttonSize,
          shape: buttonShape,
          textStyle: AppText.button,
          elevation: 0,
        ),
      ),
      // 보조 버튼: 연한 녹색 바탕
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          backgroundColor: AppColors.primarySoft,
          foregroundColor: AppColors.primary,
          disabledForegroundColor: AppColors.disabled,
          side: BorderSide.none,
          minimumSize: buttonSize,
          shape: buttonShape,
          textStyle: AppText.button,
        ),
      ),
      // 글자 버튼: 예) 사진 없이 재료 직접 입력, 취소
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
          foregroundColor: AppColors.textLink,
          disabledForegroundColor: AppColors.disabled,
          minimumSize: const Size.fromHeight(40),
          textStyle: AppText.button.copyWith(fontSize: 14.5),
        ),
      ),
      cardTheme: CardThemeData(
        color: AppColors.surface,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppSizes.cardRadius),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: AppColors.surface,
        hintStyle: AppText.body.copyWith(color: AppColors.textFaint),
        contentPadding: const EdgeInsets.symmetric(
          horizontal: 14,
          vertical: 14,
        ),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(14),
          borderSide: const BorderSide(color: AppColors.outline, width: 1.5),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(14),
          borderSide: const BorderSide(color: AppColors.outline, width: 1.5),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(14),
          borderSide: const BorderSide(color: AppColors.primary, width: 2),
        ),
      ),
      progressIndicatorTheme: const ProgressIndicatorThemeData(
        color: AppColors.primary,
        linearTrackColor: Color(0xFFF1E3CF),
        circularTrackColor: Color(0xFFF1E3CF),
      ),
      bottomSheetTheme: const BottomSheetThemeData(
        backgroundColor: AppColors.background,
        showDragHandle: true,
        dragHandleColor: Color(0xFFDCC7AC),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(
            top: Radius.circular(AppSizes.sheetRadius),
          ),
        ),
      ),
      snackBarTheme: const SnackBarThemeData(
        backgroundColor: AppColors.dark,
        contentTextStyle: TextStyle(
          fontFamily: 'Pretendard',
          fontSize: 14.5,
          fontWeight: FontWeight.w600,
          color: AppColors.onDark,
        ),
        behavior: SnackBarBehavior.floating,
      ),
      dividerTheme: const DividerThemeData(
        color: AppColors.outline,
        thickness: 1,
      ),
    );
  }
}

/// 상태 칩 종류
enum StatusChipKind { ok, info, lg, mock }

/// 상태 칩. 예) StatusChip('찾은 재료', kind: StatusChipKind.ok, icon: Icons.check)
class StatusChip extends StatelessWidget {
  const StatusChip(
    this.label, {
    super.key,
    this.kind = StatusChipKind.info,
    this.icon,
  });

  final String label;
  final StatusChipKind kind;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final (fg, bg) = switch (kind) {
      StatusChipKind.ok => (AppColors.okText, AppColors.okBg),
      StatusChipKind.info => (AppColors.infoText, AppColors.infoBg),
      StatusChipKind.lg => (AppColors.lgText, AppColors.lgBg),
      StatusChipKind.mock => (AppColors.mockText, AppColors.mockBg),
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(AppSizes.chipRadius),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (icon != null) ...[
            Icon(icon, size: 13, color: fg),
            const SizedBox(width: 4),
          ],
          Text(label, style: AppText.chip.copyWith(color: fg)),
        ],
      ),
    );
  }
}
