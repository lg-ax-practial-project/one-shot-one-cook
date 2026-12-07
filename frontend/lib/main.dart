import 'package:flutter/material.dart';

import 'menu/live_menu_page.dart';
import 'prototype/prototype_surface.dart';
import 'theme/app_theme.dart';

void main() {
  runApp(const MyApp());
}

class MyApp extends StatelessWidget {
  const MyApp({super.key});

  static const _useLiveFrontend = bool.fromEnvironment('USE_LIVE_FRONTEND');

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: '원샷원쿡',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.light,
      home: _useLiveFrontend ? const LiveMenuPage() : const PrototypeSurface(),
    );
  }
}
