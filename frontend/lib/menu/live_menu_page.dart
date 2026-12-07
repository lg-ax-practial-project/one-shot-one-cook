import 'package:flutter/foundation.dart'
    show TargetPlatform, defaultTargetPlatform, kDebugMode, kIsWeb;
import 'package:flutter/material.dart';

import '../auth/guest_photo_entry_page.dart';
import '../share/share_page.dart';
import '../theme/app_theme.dart';
import 'ingredient_photo_page.dart';

class LiveMenuPage extends StatelessWidget {
  const LiveMenuPage({super.key});

  void _openPhotos(BuildContext context) {
    const proxy = bool.fromEnvironment('USE_LOCAL_API_PROXY');
    final useGuest = kIsWeb
        ? !(kDebugMode && proxy)
        : defaultTargetPlatform == TargetPlatform.android;

    Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (_) => useGuest
            ? const GuestPhotoEntryPage()
            : const IngredientPhotoPage(),
      ),
    );
  }

  void _openMenuInput(BuildContext context, MenuInput input) {
    const proxy = bool.fromEnvironment('USE_LOCAL_API_PROXY');
    Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (_) {
          if (input == MenuInput.video || (kIsWeb && kDebugMode && proxy)) {
            return SharePage(pageUri: Uri.base, input: input);
          }
          return GuestPhotoEntryPage(
            destination: (token) =>
                SharePage(pageUri: Uri.base, input: input, token: token),
          );
        },
      ),
    );
  }

  Widget _option({
    required IconData icon,
    required String title,
    required String description,
    required VoidCallback onTap,
  }) => Card(
    child: ListTile(
      leading: Icon(icon),
      title: Text(title),
      subtitle: Text(description),
      trailing: const Icon(Icons.chevron_right),
      onTap: onTap,
    ),
  );

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('원샷원쿡')),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 500),
            child: ListView(
              padding: const EdgeInsets.all(AppSizes.pagePadding),
              children: [
                const Text('오늘은 뭘\n만들어 볼까요?', style: AppText.step),
                const SizedBox(height: 24),
                _option(
                  icon: Icons.play_circle_outline,
                  title: '영상 링크',
                  description: '유튜브 링크를 입력해요',
                  onTap: () => _openMenuInput(context, MenuInput.video),
                ),
                const SizedBox(height: AppSizes.gap),
                _option(
                  icon: Icons.restaurant_outlined,
                  title: '완성 요리 사진',
                  description: '음식 사진에서 메뉴를 찾아요',
                  onTap: () => _openMenuInput(context, MenuInput.dishPhoto),
                ),
                const SizedBox(height: AppSizes.gap),
                _option(
                  icon: Icons.photo_library_outlined,
                  title: '재료 사진',
                  description: '있는 재료로 메뉴를 추천받아요',
                  onTap: () => _openPhotos(context),
                ),
                const SizedBox(height: AppSizes.gap),
                _option(
                  icon: Icons.edit_outlined,
                  title: '메뉴 직접 입력',
                  description: '만들고 싶은 메뉴를 검색해요',
                  onTap: () => _openMenuInput(context, MenuInput.recipeName),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
