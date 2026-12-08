import 'dart:async';

import 'package:flutter/foundation.dart' show kDebugMode, kIsWeb;
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:uuid/uuid.dart';

import '../cooking/cooking_photo_page.dart';
import '../plan/cooking_plan_api.dart';
import '../share/menu_recognition_api.dart';
import '../theme/app_theme.dart';
import '../theme/cooking_tip.dart';
import '../voice/cooking_voice_command.dart';
import '../voice/stt_service.dart';
import '../voice/tts_service.dart';

class MealPreferencesPage extends StatefulWidget {
  const MealPreferencesPage({
    super.key,
    required this.recipe,
    this.token,
    this.client,
  });

  final RecommendedRecipe recipe;
  final String? token;
  final http.Client? client;

  @override
  State<MealPreferencesPage> createState() => _MealPreferencesPageState();
}

class _MealPreferencesPageState extends State<MealPreferencesPage> {
  static const _tasteLabels = {'low': '낮음', 'normal': '보통', 'high': '높음'};
  static const _useLocalProxy = bool.fromEnvironment('USE_LOCAL_API_PROXY');

  late final _client = widget.client ?? http.Client();

  int _servings = 1;
  String _spicy = 'normal';
  String _salt = 'normal';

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

  bool _completingTask = false;
  String? _completeEventId;
  String? _completeRequestKey;
  String? _completeError;

  bool _finishing = false;
  String? _finishRequestKey;
  String? _finishError;
  final _stt = SttService();
  TtsService? _tts;
  bool _voiceBusy = false;
  String? _voiceMessage;
  String? _reviewTaskId;

  bool get _cookingBusy => _completingTask || _finishing || _voiceBusy;

  void _showVoiceMessage(String message) {
    if (mounted) setState(() => _voiceMessage = message);
  }

  Future<void> _readTask(CookingTask task) async {
    _showVoiceMessage('안내를 읽고 있어요…');
    _showVoiceMessage(await (_tts ??= TtsService()).speak(task.label));
  }

  Future<void> _openTaskCamera() async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (_) => const CookingPhotoPage(
          guideText: '확인할 음식이나 냄비가 화면 가운데에 오도록 맞춰 주세요.',
        ),
      ),
    );
  }

  Future<void> _runVoiceAction(Future<void> Function() action) async {
    if (_cookingBusy) return;
    setState(() => _voiceBusy = true);
    try {
      await action();
    } catch (_) {
      _showVoiceMessage('음성 기능을 사용할 수 없어요. 화면의 버튼을 사용해 주세요.');
    } finally {
      if (mounted) setState(() => _voiceBusy = false);
    }
  }

  Future<void> _nextTask(CookingTask active) async {
    if (_reviewTaskId != null) {
      setState(() => _reviewTaskId = null);
      return;
    }
    await _completeCurrentTask(active);
  }

  Future<void> _listenToTask(
    CookingTask active,
    CookingTask displayed,
    CookingTask? previous,
  ) async {
    final words = await _stt.listen(
      onStatus: _showVoiceMessage,
      onWords: (text) => _showVoiceMessage('인식한 말 · $text'),
    );
    if (!mounted || words == null) return;

    final sessionId = _accepted?.sessionId;
    final api = CookingPlanApi(client: _client, token: widget.token);
    final command = await resolveCookingVoiceCommand(
      words,
      classifyOnServer: (text) async {
        if (sessionId == null || _session?.state != 'cooking') return null;
        _showVoiceMessage('음성 명령을 확인하고 있어요…');
        return api.getVoiceIntent(sessionId: sessionId, text: text);
      },
    );
    if (!mounted) return;
    switch (command) {
      case CookingVoiceCommand.next:
        await _nextTask(active);
      case CookingVoiceCommand.previous:
        if (previous != null) setState(() => _reviewTaskId = previous.id);
      case CookingVoiceCommand.repeat:
        await _readTask(displayed);
      case CookingVoiceCommand.photoCheck:
        await _openTaskCamera();
      case CookingVoiceCommand.stepQuestion:
        if (sessionId == null || _session?.state != 'cooking') return;
        _showVoiceMessage('조리 단계 질문을 확인하고 있어요…');
        final answer = await api.askQuestion(
          sessionId: sessionId,
          question: words,
          taskId: displayed.id,
        );
        if (!mounted) return;
        _showVoiceMessage(answer);
        final status = await (_tts ??= TtsService()).speak(answer);
        if (status.isNotEmpty) _showVoiceMessage('$answer\n$status');
      case CookingVoiceCommand.unknown:
        _showVoiceMessage('현재 단계를 유지했어요. 필요한 동작은 화면의 버튼을 이용해 주세요.');
    }
  }

  Future<void> _finishCooking() async {
    final session = _session;
    final accepted = _accepted;
    if (_finishing ||
        session == null ||
        accepted == null ||
        session.state != 'cooking' ||
        session.tasks.isEmpty ||
        session.tasks.any((task) => task.state != 'done')) {
      return;
    }

    setState(() {
      _finishing = true;
      _finishError = null;
    });

    try {
      final api = CookingPlanApi(client: _client, token: widget.token);
      final finished = await api.finishSession(
        sessionId: accepted.sessionId,
        planVersion: session.planVersion,
        requestKey: _finishRequestKey ??= const Uuid().v4(),
      );
      if (!mounted) return;

      setState(() {
        _session = finished;
        _planMessage = '조리를 완료했어.';
      });
    } on CookingPlanException catch (error) {
      if (!mounted) return;

      setState(() {
        _finishError = switch (error.statusCode) {
          401 => '체험 인증이 만료됐어.',
          409 => '서버에서 조리 완료 조건을 충족하지 못했어.',
          _ => '조리를 완료하지 못했어. (${error.statusCode})',
        };
      });
    } catch (_) {
      if (mounted) {
        setState(() => _finishError = '서버 응답을 받지 못했어. 다시 시도해줘.');
      }
    } finally {
      if (mounted) setState(() => _finishing = false);
    }
  }

  Future<void> _completeCurrentTask(CookingTask task) async {
    final session = _session;
    final accepted = _accepted;
    if (_completingTask ||
        session == null ||
        session.state != 'cooking' ||
        accepted == null ||
        !session.tasks.any(
          (item) => item.id == task.id && item.state == 'active',
        )) {
      return;
    }

    setState(() {
      _completingTask = true;
      _completeError = null;
    });

    try {
      final api = CookingPlanApi(client: _client, token: widget.token);
      final updated = await api.completeTask(
        sessionId: accepted.sessionId,
        planVersion: session.planVersion,
        taskId: task.id,
        eventId: _completeEventId ??= const Uuid().v4(),
        requestKey: _completeRequestKey ??= const Uuid().v4(),
      );
      if (!mounted) return;

      setState(() {
        _session = updated;
        _reviewTaskId = null;
        _completeEventId = null;
        _completeRequestKey = null;
      });
    } on CookingPlanException catch (error) {
      if (!mounted) return;

      if (error.statusCode == 409 && error.code == 'VERSION_CONFLICT') {
        try {
          final api = CookingPlanApi(client: _client, token: widget.token);
          final latest = await api.getSession(accepted.sessionId);
          if (!mounted) return;

          setState(() {
            _session = latest;
            _reviewTaskId = null;
            _taskLabels = latest.taskLabels;
            _planMessage = switch (latest.state) {
              'cooking' => '조리 진행 중',
              'finished' => '조리를 완료했어.',
              'ready' => '조리 계획',
              _ => '조리 상태가 변경됐어.',
            };
            _completeEventId = null;
            _completeRequestKey = null;
            _completeError = '최신 조리 상태를 불러왔어. 현재 단계를 확인해줘.';
          });
        } catch (_) {
          if (mounted) {
            setState(() => _completeError = '최신 조리 상태를 불러오지 못했어. 다시 시도해줘.');
          }
        }
        return;
      }

      setState(() {
        _completeError = switch (error.statusCode) {
          401 => '체험 인증이 만료됐어. 체험을 다시 시작해줘.',
          409 => '현재 조리 상태에서는 이 단계를 완료할 수 없어.',
          _ => '단계를 완료하지 못했어. (${error.statusCode})',
        };
      });
    } catch (_) {
      if (mounted) {
        setState(() => _completeError = '서버 응답을 받지 못했어. 다시 시도해줘.');
      }
    } finally {
      if (mounted) setState(() => _completingTask = false);
    }
  }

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
    if (widget.client == null) _client.close();
    unawaited(_stt.dispose());
    unawaited(_tts?.dispose());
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
    final session = _session;

    if (session != null && session.state == 'cooking') {
      return _buildCooking(session);
    }
    if (session != null && session.state == 'finished') {
      return _buildSummary(session);
    }

    return Scaffold(
      appBar: AppBar(title: Text(_planReady ? '맞춤 레시피' : '인원·취향 설정')),
      body: ListView(
        padding: const EdgeInsets.all(AppSizes.pagePadding),
        children: [
          Text(_planReady ? '요리 순서를 확인해요' : '입맛에 맞춰 볼게요', style: AppText.step),
          const SizedBox(height: AppSizes.gap),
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
          if (_planning) const LinearProgressIndicator(),
          for (final (index, label) in _taskLabels.indexed)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Card(
                child: ListTile(
                  leading: CircleAvatar(
                    backgroundColor: AppColors.primarySoft,
                    child: Text('${index + 1}'),
                  ),
                  title: Text(label),
                ),
              ),
            ),
          if (session?.state == 'ready')
            FilledButton(
              onPressed: _starting ? null : _startCooking,
              child: Text(_starting ? '조리 시작 중…' : '조리 시작'),
            ),
          if (_startError != null) Text(_startError!),
        ],
      ),
    );
  }

  Widget _buildCooking(CookingSession session) {
    final completed = session.tasks
        .where((task) => task.state == 'done')
        .length;
    final active = session.tasks
        .where((task) => task.state == 'active')
        .firstOrNull;
    final displayed =
        session.tasks.where((task) => task.id == _reviewTaskId).firstOrNull ??
        active;
    final index = session.tasks.indexWhere((task) => task.id == displayed?.id);
    final previous = index > 0 && session.tasks[index - 1].state == 'done'
        ? session.tasks[index - 1]
        : null;
    final isComplete =
        session.tasks.isNotEmpty && completed == session.tasks.length;
    final hasTip =
        displayed != null &&
        widget.recipe.recipeId == 'rcp_curry_v1' &&
        displayed.label.contains('카레') &&
        (displayed.label.contains('풀어') || displayed.label.contains('저어'));

    return Scaffold(
      appBar: AppBar(title: const Text('조리 진행 중')),
      body: ListView(
        padding: const EdgeInsets.all(AppSizes.pagePadding),
        children: [
          Text(
            '전체 진행 · $completed / ${session.tasks.length}',
            style: AppText.bodyBold,
          ),
          const SizedBox(height: 8),
          LinearProgressIndicator(
            value: session.tasks.isEmpty ? 0 : completed / session.tasks.length,
          ),
          const SizedBox(height: AppSizes.gap),
          Text(widget.recipe.label, style: AppText.sub),
          if (active != null && displayed != null) ...[
            const SizedBox(height: AppSizes.gap),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Text('현재 단계 · ${displayed.label}', style: AppText.step),
              ),
            ),
            if (_reviewTaskId != null)
              const Text('이전 설명을 보고 있어요. 조리 진행은 유지돼요.', style: AppText.sub),
            if (hasTip) ...[
              const SizedBox(height: AppSizes.gap),
              const CookingTip(
                title: '바닥이 눌어붙기 쉬워요',
                message: '카레가 걸쭉해지면 바닥까지 긁듯이 자주 저어 주세요.',
              ),
            ],
            const SizedBox(height: AppSizes.gap),
            OutlinedButton.icon(
              onPressed: _cookingBusy ? null : _openTaskCamera,
              icon: const Icon(Icons.camera_alt_outlined),
              label: const Text('사진 확인'),
            ),
            const SizedBox(height: 8),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: _cookingBusy || previous == null
                        ? null
                        : () => setState(() => _reviewTaskId = previous.id),
                    child: const Text('이전'),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: OutlinedButton(
                    onPressed: _cookingBusy
                        ? null
                        : () => _runVoiceAction(() => _readTask(displayed)),
                    child: const Text('다시 듣기'),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: FilledButton(
                    onPressed: _cookingBusy ? null : () => _nextTask(active),
                    child: Text(_completingTask ? '처리 중…' : '다음'),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            FilledButton.icon(
              onPressed: _cookingBusy
                  ? null
                  : () => _runVoiceAction(
                      () => _listenToTask(active, displayed, previous),
                    ),
              icon: const Icon(Icons.mic_none),
              label: const Text('눌러서 말하기'),
            ),
          ],
          if (_voiceMessage != null) Text(_voiceMessage!, style: AppText.sub),
          if (_completeError != null) Text(_completeError!),
          if (isComplete) ...[
            const SizedBox(height: AppSizes.gap),
            const Text('모든 조리 단계를 완료했어.'),
            FilledButton(
              onPressed: _cookingBusy ? null : _finishCooking,
              child: Text(_finishing ? '완료 처리 중…' : '조리 완료'),
            ),
            if (_finishError != null) Text(_finishError!),
          ],
        ],
      ),
    );
  }

  Widget _buildSummary(CookingSession session) {
    return Scaffold(
      appBar: AppBar(title: const Text('조리 완료')),
      body: ListView(
        padding: const EdgeInsets.all(AppSizes.pagePadding),
        children: [
          const Icon(
            Icons.check_circle_outline,
            size: 80,
            color: AppColors.okText,
          ),
          const SizedBox(height: 24),
          Text('${widget.recipe.label} 완성!', style: AppText.step),
          const SizedBox(height: 8),
          Text(_planMessage ?? '조리를 완료했어.'),
          const SizedBox(height: 20),
          Card(
            child: Column(
              children: [
                ListTile(
                  title: const Text('완료한 단계'),
                  trailing: Text(
                    '${session.tasks.where((task) => task.state == 'done').length}개',
                  ),
                ),
                ListTile(
                  title: const Text('적용 취향'),
                  subtitle: Text(
                    '$_servings인분 · 맵기 ${_tasteLabels[_spicy]} · 짠맛 ${_tasteLabels[_salt]}',
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 24),
          FilledButton(
            onPressed: () =>
                Navigator.of(context).popUntil((route) => route.isFirst),
            child: const Text('홈으로'),
          ),
        ],
      ),
    );
  }
}
