import 'package:flutter/material.dart';

import '../share/menu_recognition_api.dart';

import 'package:flutter/foundation.dart' show kDebugMode, kIsWeb;
import 'package:http/http.dart' as http;
import 'package:uuid/uuid.dart';

import '../plan/cooking_plan_api.dart';

class MealPreferencesPage extends StatefulWidget {
  const MealPreferencesPage({super.key, required this.recipe, this.token});

  final String? token;

  final RecommendedRecipe recipe;

  @override
  State<MealPreferencesPage> createState() => _MealPreferencesPageState();
}

class _MealPreferencesPageState extends State<MealPreferencesPage> {
  static const _tasteLabels = {'low': '낮음', 'normal': '보통', 'high': '높음'};

  int _servings = 1;
  String _spicy = 'normal';
  String _salt = 'normal';

  static const _useLocalProxy = bool.fromEnvironment('USE_LOCAL_API_PROXY');

  final _client = http.Client();
  bool _planning = false;
  bool _planReady = false;
  String? _requestKey;
  ({String sessionId, String jobId})? _accepted;
  String? _planMessage;
  List<String> _taskLabels = [];

  CookingSession? _session;
  String? _startRequestKey;
  bool _starting = false;
  String? _startError;

  Future<void> _startCooking() async {
    final session = _session;
    final accepted = _accepted;
    if (_starting ||
        session == null ||
        session.state != 'ready' ||
        accepted == null) {
      return;
    }

    setState(() {
      _starting = true;
      _startError = null;
    });

    try {
      final api = CookingPlanApi(client: _client, token: widget.token);
      final started = await api.startSession(
        sessionId: accepted.sessionId,
        planVersion: session.planVersion,
        requestKey: _startRequestKey ??= const Uuid().v4(),
      );
      if (!mounted) return;

      setState(() {
        _session = started;
        _taskLabels = started.taskLabels;
        _planMessage = started.state == 'cooking' ? '조리 진행 중' : '조리 계획';
      });
    } on CookingPlanException catch (error) {
      if (!mounted) return;
      setState(() {
        _startError = switch (error.statusCode) {
          401 => '체험 인증이 만료됐어. 체험을 다시 시작해줘.',
          409 => '조리 상태가 바뀌었을 수 있어. 세션 상태를 확인해줘.',
          _ => '조리를 시작하지 못했어. (${error.statusCode})',
        };
      });
    } catch (_) {
      if (mounted) {
        setState(() => _startError = '서버 응답을 받지 못했어. 다시 시도해줘.');
      }
    } finally {
      if (mounted) setState(() => _starting = false);
    }
  }

  Future<void> _createPlan() async {
    if (_planning || _planReady) return;

    final hasToken = widget.token?.isNotEmpty ?? false;
    final usesLocalProxy = kIsWeb && kDebugMode && _useLocalProxy;

    if (!hasToken && !usesLocalProxy) {
      setState(() => _planMessage = '체험을 시작하거나 로컬 테스트 서버로 접속해줘.');
      return;
    }

    final api = CookingPlanApi(client: _client, token: widget.token);

    setState(() {
      _planning = true;
      _planMessage = '계획 만드는 중…';
    });

    try {
      final accepted = _accepted ??= await api.createSession(
        recipeId: widget.recipe.recipeId,
        servings: _servings,
        spicy: _spicy,
        salt: _salt,
        requestKey: _requestKey ??= const Uuid().v4(),
      );

      for (var attempt = 0; attempt < 30 && mounted; attempt++) {
        final status = await api.getJobStatus(accepted.jobId);
        if (!mounted) return;

        switch (status) {
          case 'queued':
          case 'processing':
            await Future<void>.delayed(const Duration(seconds: 1));
            continue;
          case 'completed':
            final session = await api.getSession(accepted.sessionId);
            if (!mounted) return;

            setState(() {
              _session = session;
              _planReady = session.state == 'ready';
              _taskLabels = _planReady ? session.taskLabels : [];
              _planMessage = _planReady ? '조리 계획' : '계획 결과를 다시 확인해줘.';
            });
            return;
          case 'failed':
            setState(() => _planMessage = '계획 생성에 실패했어.');
            return;
          case 'waiting_input':
            setState(() => _planMessage = '계획을 만들려면 추가 정보가 필요해.');
            return;
          default:
            setState(() => _planMessage = '계획 상태를 확인할 수 없어.');
            return;
        }
      }

      if (mounted) {
        setState(() => _planMessage = '계획이 아직 준비 중이야. 결과를 다시 확인해줘.');
      }
    } on CookingPlanException catch (error) {
      if (mounted) {
        setState(
          () => _planMessage = switch (error.statusCode) {
            401 => '체험 인증이 만료됐어. 체험을 다시 시작해줘.',
            409 => '진행 중인 조리 또는 요청 충돌이 있는지 확인해줘.',
            _ => '서버 응답을 확인해줘. (${error.statusCode})',
          },
        );
      }
    } catch (_) {
      if (mounted) {
        setState(() => _planMessage = '서버 응답을 받지 못했어. 다시 시도해줘.');
      }
    } finally {
      if (mounted) setState(() => _planning = false);
    }
  }

  @override
  void dispose() {
    _client.close();
    super.dispose();
  }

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
      onChanged: _requestKey == null ? onChanged : null,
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
            onChanged: _requestKey == null
                ? (value) {
                    if (value != null) setState(() => _servings = value);
                  }
                : null,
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
          const SizedBox(height: 8),
          FilledButton(
            onPressed: _planning || _planReady ? null : _createPlan,
            child: Text(_accepted == null ? '조리 계획 만들기' : '계획 결과 다시 확인'),
          ),
          if (_planMessage != null) Text(_planMessage!),
          if (_session?.state == 'cooking') ...[
            for (final task in _session!.tasks)
              if (task.state == 'active')
                ListTile(title: Text('현재 단계 · ${task.label}')),
          ] else ...[
            for (final label in _taskLabels) ListTile(title: Text(label)),
          ],
          if (_session?.state == 'ready')
            FilledButton(
              onPressed: _starting ? null : _startCooking,
              child: Text(_starting ? '조리 시작 중…' : '조리 시작'),
            ),
          if (_startError != null) Text(_startError!),
        ],
      ),
    );
  }
}
