import 'package:flutter/material.dart';

import '../share/menu_recognition_api.dart';

class MealPreferencesPage extends StatefulWidget {
  const MealPreferencesPage({super.key, required this.recipe});

  final RecommendedRecipe recipe;

  @override
  State<MealPreferencesPage> createState() => _MealPreferencesPageState();
}

class _MealPreferencesPageState extends State<MealPreferencesPage> {
  static const _tasteLabels = {'low': '낮음', 'normal': '보통', 'high': '높음'};

  int _servings = 1;
  String _spicy = 'normal';
  String _salt = 'normal';

  Widget _tasteField(
    String label,
    String initialValue,
    ValueChanged<String?> onChanged,
  ) {
    return DropdownButtonFormField<String>(
      initialValue: initialValue,
      decoration: InputDecoration(labelText: label),
      items: [
        for (final entry in _tasteLabels.entries)
          DropdownMenuItem(value: entry.key, child: Text(entry.value)),
      ],
      onChanged: onChanged,
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('인원·취향 설정')),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          Text(
            widget.recipe.label,
            style: Theme.of(context).textTheme.headlineSmall,
          ),
          const SizedBox(height: 16),
          DropdownButtonFormField<int>(
            initialValue: _servings,
            decoration: const InputDecoration(labelText: '인원'),
            items: [
              for (var count = 1; count <= 4; count++)
                DropdownMenuItem(value: count, child: Text('$count인분')),
            ],
            onChanged: (value) {
              if (value != null) setState(() => _servings = value);
            },
          ),
          _tasteField('맵기', _spicy, (value) {
            if (value != null) setState(() => _spicy = value);
          }),
          _tasteField('짠맛', _salt, (value) {
            if (value != null) setState(() => _salt = value);
          }),
          const SizedBox(height: 16),
          FilledButton(
            onPressed: () => showDialog<void>(
              context: context,
              builder: (dialogContext) => AlertDialog(
                title: const Text('조리 설정 확인'),
                content: Text(
                  '${widget.recipe.label} · $_servings인분\n'
                  '맵기 ${_tasteLabels[_spicy]} · 짠맛 ${_tasteLabels[_salt]}',
                ),
                actions: [
                  TextButton(
                    onPressed: () => Navigator.of(dialogContext).pop(),
                    child: const Text('닫기'),
                  ),
                ],
              ),
            ),
            child: const Text('설정 확인'),
          ),
        ],
      ),
    );
  }
}
