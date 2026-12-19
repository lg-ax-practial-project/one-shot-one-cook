import 'dart:convert';

import 'package:flutter/foundation.dart' show Uint8List, kIsWeb;
import 'package:http/http.dart' as http;

import '../config/api_config.dart';

class CookingPlanApi {
  CookingPlanApi({required this.client, this.token});

  final http.Client client;
  final String? token;

  Uri _uri(List<String> segments) {
    final endpoint = ApiConfig.endpoint(segments);
    return kIsWeb ? Uri.base.resolveUri(endpoint) : endpoint;
  }

  Map<String, String> get _headers => {
    'Accept': 'application/json',
    if (token != null) 'Authorization': 'Bearer $token',
  };

  Future<({String sessionId, String jobId})> createSession({
    required String recipeId,
    required int servings,
    required String spicy,
    required String salt,
    required String requestKey,
    List<String> applianceIds = const [],
  }) => createMeal(
    recipeIds: [recipeId],
    servings: servings,
    spicy: spicy,
    salt: salt,
    requestKey: requestKey,
    applianceIds: applianceIds,
  );

  Future<({String sessionId, String jobId})> createMeal({
    required List<String> recipeIds,
    required int servings,
    required String spicy,
    required String salt,
    required String requestKey,
    required List<String> applianceIds,
    bool reference = false,
    bool detailed = false,
    Map<String, int> baseServings = const {},
  }) async {
    final response = await client
        .post(
          _uri(['sessions']),
          headers: {
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            if (token != null) 'Authorization': 'Bearer $token',
            'Idempotency-Key': requestKey,
          },
          body: jsonEncode({
            'recipe_ids': recipeIds,
            'servings': servings,
            if (reference) 'guide_mode': 'reference',
            if (detailed) ...{'guide_mode': 'detailed', 'auto_generate': true},
            if (detailed && baseServings.isNotEmpty)
              'base_servings': baseServings,
            if (!reference)
              'preferences': {
                for (final recipeId in recipeIds)
                  recipeId: {'spicy': spicy, 'salt': salt},
              },
            'appliance_ids': applianceIds,
          }),
        )
        .timeout(const Duration(seconds: 15));

    if (response.statusCode != 202) {
      throw CookingPlanException.fromResponse(response);
    }

    final data =
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;

    return (
      sessionId: data['session_id'] as String,
      jobId: data['job_id'] as String,
    );
  }

  Future<String> getJobStatus(String jobId) async =>
      (await getPlanJob(jobId)).status;

  Future<({String status, String? errorCode})> getPlanJob(String jobId) async {
    final data = await _get(['jobs', jobId]);
    final error = data['error'];
    final code = error is Map<String, dynamic> ? error['code'] : null;
    return (
      status: data['status'] as String,
      errorCode: code is String ? code : null,
    );
  }

  Future<CookingSession> getSession(String sessionId) async {
    final data = await _get(['sessions', sessionId]);
    return CookingSession.fromJson(data);
  }

  Future<String> replan({
    required String sessionId,
    required int planVersion,
    required int servings,
    required Map<String, Map<String, String>> preferences,
    required String requestKey,
  }) async {
    final data = await _post(
      ['sessions', sessionId, 'replan'],
      requestKey,
      {
        'plan_version': planVersion,
        'servings': servings,
        'preferences': preferences,
      },
      const {202},
    );
    return data['job_id'] as String;
  }

  Future<String> submitPhoto({
    required String sessionId,
    required int planVersion,
    required String taskId,
    required String requestKey,
    required Uint8List bytes,
    required String name,
    required String mime,
    String? retakeOf,
  }) async {
    final request = http.MultipartRequest(
      'POST',
      _uri(['sessions', sessionId, 'photos']),
    );
    request.headers.addAll({..._headers, 'Idempotency-Key': requestKey});
    request.fields.addAll({
      'plan_version': '$planVersion',
      'task_id': taskId,
      'retake_of_job_id': ?retakeOf,
    });
    request.files.add(
      http.MultipartFile.fromBytes(
        'photo',
        bytes,
        filename: name,
        contentType: http.MediaType.parse(mime),
      ),
    );
    final response = await client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 30));
    return _body(response, const {202})['job_id'] as String;
  }

  Future<Map<String, dynamic>> getJob(String jobId) => _get(['jobs', jobId]);

  Future<CookingSession> photoEvent({
    required String sessionId,
    required String taskId,
    required String jobId,
    required int planVersion,
    required String eventId,
    required String requestKey,
    String? questionId,
    String? answer,
  }) async {
    final data = await _post(
      ['sessions', sessionId, 'events'],
      requestKey,
      {
        'type': questionId == null
            ? 'photo_result_acknowledged'
            : 'answer_submitted',
        'task_id': taskId,
        'job_id': jobId,
        'plan_version': planVersion,
        'event_id': eventId,
        'question_id': ?questionId,
        'answer': ?answer,
      },
      const {200},
    );
    return CookingSession.fromJson(data);
  }

  Future<void> saveSession(String id, int version, String requestKey) async {
    await _post(
      ['sessions', id, 'save'],
      requestKey,
      {'plan_version': version},
      const {200, 201},
    );
  }

  Future<void> deleteSavedSession(String id, String requestKey) async {
    final response = await client
        .delete(
          _uri(['sessions', id]),
          headers: {..._headers, 'Idempotency-Key': requestKey},
        )
        .timeout(const Duration(seconds: 15));
    final result = _body(response, const {200});
    if (result['session_id'] != id || result['deleted'] != true) {
      throw const FormatException('삭제 결과를 확인하지 못했어요. 다시 시도해 주세요.');
    }
  }

  Future<List<Map<String, dynamic>>> getHistory() async {
    final data = await _get(['sessions']);
    return (data['items'] as List).cast<Map<String, dynamic>>();
  }

  Future<List<Map<String, dynamic>>> getExternalRecipes() async {
    final data = await _get(['external-recipes']);
    return (data['items'] as List).cast<Map<String, dynamic>>();
  }

  Future<Map<String, dynamic>> getExternalRecipe(String id) =>
      _get(['external-recipes', id]);

  Future<void> deleteExternalRecipe(String id, String requestKey) async {
    final response = await client
        .delete(
          _uri(['external-recipes', id]),
          headers: {..._headers, 'Idempotency-Key': requestKey},
        )
        .timeout(const Duration(seconds: 15));
    final result = _body(response, const {200});
    if (result['recipe_id'] != id || result['deleted'] != true) {
      throw const FormatException('삭제 결과를 확인하지 못했어요. 다시 시도해 주세요.');
    }
  }

  Future<void> cancelSession(String id, int version, String requestKey) async {
    await _post(
      ['sessions', id, 'cancel'],
      requestKey,
      {'plan_version': version, 'reason': 'user_stop'},
      const {200},
    );
  }

  Future<String?> getVoiceIntent({
    required String sessionId,
    required String text,
  }) async {
    final data = await _post(
      ['sessions', sessionId, 'voice-intent'],
      null,
      {'text': text},
      const {200},
    );
    final intent = data['intent'];
    return intent is String ? intent : null;
  }

  Future<String> askQuestion({
    required String sessionId,
    required String question,
    String? taskId,
  }) async => (await askQuestionDetails(
    sessionId: sessionId,
    question: question,
    taskId: taskId,
  )).answer;

  /// The answer plus the Agent's extras: a reviewed help card, its image and
  /// a suggested next action. A suggestion only; the user still taps it.
  Future<CookingAnswer> askQuestionDetails({
    required String sessionId,
    required String question,
    String? taskId,
  }) async {
    final data = await _post(
      ['sessions', sessionId, 'questions'],
      null,
      {'question': question, 'task_id': ?taskId},
      const {200},
    );
    final answer = data['answer'];
    if (data['state_changed'] != false ||
        answer is! String ||
        answer.trim().isEmpty) {
      throw const FormatException('조리 질문에 대한 답을 받지 못했어요.');
    }
    return CookingAnswer.fromJson(answer.trim(), data);
  }

  /// Tells the server which step the user is looking at, so its picture is
  /// made next (parallel cooking). Failures are ignored by the caller.
  Future<void> focusStepImage({
    required String sessionId,
    required String taskId,
  }) async {
    await _post(
      ['sessions', sessionId, 'step-images', 'focus'],
      null,
      {'task_id': taskId},
      const {200},
    );
  }

  /// Finds step scenes in a picked video or lets the server select one.
  Future<String> requestVideoLinks({
    required String sessionId,
    required String recipeId,
    String? url,
    required String requestKey,
  }) async {
    // A gateway error (502/503/504, 12/19 prod) left the cook without a video: ask once more with the same
    // Idempotency-Key, so the server never starts two jobs for one request.
    for (var attempt = 0; ; attempt++) {
      try {
        final data = await _post(
          ['sessions', sessionId, 'video-links'],
          requestKey,
          {'recipe_id': recipeId, 'url': ?url},
          const {202},
        );
        return data['job_id'] as String;
      } on CookingPlanException catch (error) {
        if (attempt > 0 || ![502, 503, 504].contains(error.statusCode)) {
          rethrow;
        }
        await Future<void>.delayed(const Duration(seconds: 2));
      }
    }
  }

  Future<Map<String, dynamic>> _post(
    List<String> path,
    String? key,
    Map<String, Object?> body,
    Set<int> statuses,
  ) async {
    final response = await client
        .post(
          _uri(path),
          headers: {
            ..._headers,
            'Content-Type': 'application/json',
            'Idempotency-Key': ?key,
          },
          body: jsonEncode(body),
        )
        .timeout(const Duration(seconds: 15));
    return _body(response, statuses);
  }

  Map<String, dynamic> _body(http.Response response, Set<int> statuses) {
    if (!statuses.contains(response.statusCode)) {
      throw CookingPlanException.fromResponse(response);
    }
    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }

  Future<CookingSession> startSession({
    required String sessionId,
    required int planVersion,
    required String requestKey,
  }) async {
    final endpoint = ApiConfig.endpoint(['sessions', sessionId, 'start']);
    final uri = kIsWeb ? Uri.base.resolveUri(endpoint) : endpoint;

    final response = await client
        .post(
          uri,
          headers: {
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            if (token != null) 'Authorization': 'Bearer $token',
            'Idempotency-Key': requestKey,
          },
          body: jsonEncode({'plan_version': planVersion}),
        )
        .timeout(const Duration(seconds: 15));

    if (response.statusCode != 200) {
      throw CookingPlanException(response.statusCode);
    }

    final data =
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    return CookingSession.fromJson(data);
  }

  Future<CookingSession> completeTask({
    required String sessionId,
    required int planVersion,
    required String taskId,
    required String eventId,
    required String requestKey,
    bool safetyConfirmed = false,
    ({double temperatureC, int heldSec})? measurement,
  }) async {
    final endpoint = ApiConfig.endpoint(['sessions', sessionId, 'events']);
    final uri = kIsWeb ? Uri.base.resolveUri(endpoint) : endpoint;

    final response = await client
        .post(
          uri,
          headers: {
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            if (token != null) 'Authorization': 'Bearer $token',
            'Idempotency-Key': requestKey,
          },
          body: jsonEncode({
            'type': 'task_completed',
            'plan_version': planVersion,
            'task_id': taskId,
            'event_id': eventId,
            if (safetyConfirmed) 'safety_confirmed': true,
            if (measurement != null)
              'measurement': {
                'temperature_c': measurement.temperatureC,
                'held_sec': measurement.heldSec,
                'method': 'FOOD_THERMOMETER',
              },
          }),
        )
        .timeout(const Duration(seconds: 15));

    if (response.statusCode != 200) {
      throw CookingPlanException.fromResponse(response);
    }

    final data =
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    return CookingSession.fromJson(data);
  }

  Future<CookingSession> finishSession({
    required String sessionId,
    required int planVersion,
    required String requestKey,
  }) async {
    final endpoint = ApiConfig.endpoint(['sessions', sessionId, 'finish']);
    final uri = kIsWeb ? Uri.base.resolveUri(endpoint) : endpoint;

    final response = await client
        .post(
          uri,
          headers: {
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            if (token != null) 'Authorization': 'Bearer $token',
            'Idempotency-Key': requestKey,
          },
          body: jsonEncode({'plan_version': planVersion}),
        )
        .timeout(const Duration(seconds: 15));

    if (response.statusCode != 200) {
      throw CookingPlanException(response.statusCode);
    }

    final data =
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    return CookingSession.fromJson(data);
  }

  Future<Map<String, dynamic>> preparationHelp(String instruction) async {
    const endpoint = ['preparation-help'];
    final query = {'q': instruction};
    try {
      return await _get(endpoint, query: {...query, 'include_draft': 'true'});
    } on CookingPlanException catch (error) {
      if (error.code != 'PREPARATION_PREVIEW_DISABLED') rethrow;
      return _get(endpoint, query: query);
    }
  }

  Future<Map<String, dynamic>> _get(
    List<String> segments, {
    Map<String, String>? query,
  }) async {
    final base = ApiConfig.endpoint(segments);
    final endpoint = query == null
        ? base
        : base.replace(queryParameters: query);
    final uri = kIsWeb ? Uri.base.resolveUri(endpoint) : endpoint;

    final response = await client
        .get(
          uri,
          headers: {
            'Accept': 'application/json',
            if (token != null) 'Authorization': 'Bearer $token',
          },
        )
        .timeout(const Duration(seconds: 15));

    if (response.statusCode != 200) {
      throw CookingPlanException.fromResponse(response);
    }

    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }
}

typedef CookingTask = ({String id, String label, String state});

typedef CookingTaskIngredient = ({String name, String? amountText});

class CookingAnswer {
  const CookingAnswer({
    required this.answer,
    this.help,
    this.imageUrl,
    this.suggestedEvent,
  });

  final String answer;
  final Map<String, dynamic>? help;
  final String? imageUrl;

  /// Only `task_completed` or `check_requested` are offered as a button.
  final String? suggestedEvent;

  factory CookingAnswer.fromJson(String answer, Map<String, dynamic> data) {
    final help = data['help'];
    final image = data['image_url'];
    final suggested = data['suggested_event'];
    final type = suggested is Map ? suggested['type'] : null;
    return CookingAnswer(
      answer: answer,
      help: help is Map<String, dynamic> && help['title'] is String
          ? help
          : null,
      imageUrl: image is String && image.startsWith('https://') ? image : null,
      suggestedEvent: type == 'task_completed' || type == 'check_requested'
          ? type as String
          : null,
    );
  }
}

class CookingTaskCard {
  const CookingTaskCard({
    this.title,
    this.ingredients = const [],
    this.imageUrl,
    this.imageAlt,
    this.imageStatus,
    this.videoUrl,
    this.videoStartSec,
    this.videoEndSec,
    this.preferenceNotes = const [],
  });

  final String? title;
  final List<CookingTaskIngredient> ingredients;

  /// The Agent's example picture for this step (step-images/v1), as a URL the app can load.
  final String? imageUrl;
  final String? imageAlt;

  /// `pending` while the server is still making this step's picture (a guide
  /// drawing is shown meanwhile); `existing`, `generated` or `fallback` otherwise.
  final String? imageStatus;

  /// This step's scene in the picked reference video (server video map).
  final String? videoUrl;
  final int? videoStartSec;
  final int? videoEndSec;

  /// Agent taste notes (spicy/salt) for this step.
  final List<String> preferenceNotes;

  factory CookingTaskCard.fromJson(Map<String, dynamic> task) {
    final title = _nonBlank(task['title']);
    final rawIngredients = task['ingredients'];
    final ingredients = <CookingTaskIngredient>{};
    if (rawIngredients is List) {
      for (final item in rawIngredients.whereType<Map<String, dynamic>>()) {
        final name = _nonBlank(item['name']);
        if (name != null) {
          ingredients.add((
            name: name,
            amountText: _nonBlank(item['amount_text']),
          ));
        }
      }
    }
    return CookingTaskCard(
      title: title,
      ingredients: ingredients.toList(),
      imageUrl: stepImageUri(task['image_url'])?.toString(),
      imageAlt: _nonBlank(task['image_alt']),
      imageStatus: _nonBlank(task['image_status']),
      videoUrl: switch (task['video_url']) {
        final String url when url.startsWith('https://') => url,
        _ => null,
      },
      videoStartSec: switch (task['video_start_sec']) {
        final int sec when sec >= 0 => sec,
        _ => null,
      },
      videoEndSec: switch (task['video_end_sec']) {
        final int sec when sec >= 0 => sec,
        _ => null,
      },
      preferenceNotes: [
        for (final note in task['preference_notes'] as List? ?? const [])
          if (note is Map)
            if (_nonBlank(note['text']) case final String text) text,
      ],
    );
  }

  /// "step-images/common/boil.jpg" -> /v1/step-images/common/boil.jpg on the API host.
  static Uri? stepImageUri(Object? value) {
    const prefix = 'step-images/';
    if (value is! String || !value.startsWith(prefix)) return null;
    final parts = value.substring(prefix.length).split('/');
    if (parts.any((part) => part.isEmpty || part == '.' || part == '..')) {
      return null;
    }
    final endpoint = ApiConfig.endpoint(['step-images', ...parts]);
    return kIsWeb ? Uri.base.resolveUri(endpoint) : endpoint;
  }

  static String? _nonBlank(Object? value) =>
      value is String && value.trim().isNotEmpty ? value.trim() : null;
}

class CookingSession {
  const CookingSession({
    required this.state,
    required this.planVersion,
    required this.tasks,
    this.recipeIds = const [],
    this.taskRecipes = const {},
    this.taskCards = const {},
    this.photoTasks = const {},
    this.hold = 'none',
    this.reference = false,
    this.recipeTitle,
    this.planningResult,
    this.cooking,
    this.externalSources = const [],
  });

  final String state;
  final int planVersion;
  final List<CookingTask> tasks;
  final List<String> recipeIds;
  final Map<String, String> taskRecipes;
  final Map<String, CookingTaskCard> taskCards;
  final Set<String> photoTasks;
  final String hold;
  final bool reference;
  final String? recipeTitle;
  final Map<String, dynamic>? planningResult;

  /// Agent Cooking view (`agent-cooking-view/v1`); null for the existing cooking flow.
  final Map<String, dynamic>? cooking;
  final List<Map<String, dynamic>> externalSources;

  /// Recipe titles of a detailed plan, so a resumed session never shows a raw recipe id.
  Map<String, String> get planTitles {
    final recipes = (planningResult?['plan']?['recipes'] as List? ?? const [])
        .whereType<Map<String, dynamic>>();
    return {
      for (final recipe in recipes)
        if (recipe['recipe_id'] case String id)
          if (recipe['title'] case String title) id: title,
    };
  }

  /// Required confirmations of the current Agent step: TAP, SAFETY_CONFIRMATION or MEASUREMENT.
  List<Map<String, dynamic>> get requiredConfirmations {
    final actions = (cooking?['current_actions'] as List? ?? const [])
        .cast<Map<String, dynamic>>();
    if (actions.isEmpty) return const [];
    return (actions.first['required_confirmations'] as List? ?? const [])
        .cast<Map<String, dynamic>>();
  }

  List<String> get taskLabels => [for (final task in tasks) task.label];

  factory CookingSession.fromJson(Map<String, dynamic> data) {
    final tasks = (data['tasks'] as List).cast<Map<String, dynamic>>();

    return CookingSession(
      state: data['state'] as String,
      planVersion: data['plan_version'] as int,
      recipeIds: List<String>.from(data['recipe_ids'] as List? ?? const []),
      hold: data['hold'] as String? ?? 'none',
      reference: data['guide_mode'] == 'reference',
      recipeTitle: data['recipe_title'] as String?,
      planningResult: data['planning_result'] as Map<String, dynamic>?,
      cooking: data['cooking'] as Map<String, dynamic>?,
      externalSources: (data['external_sources'] as List? ?? const [])
          .whereType<Map<String, dynamic>>()
          .toList(),
      taskRecipes: {
        for (final task in tasks)
          if (task['recipe_id'] is String)
            task['task_id'] as String: task['recipe_id'] as String,
      },
      photoTasks: {
        for (final task in tasks)
          if (task['photo_allowed'] == true) task['task_id'] as String,
      },
      taskCards: {
        for (final task in tasks)
          task['task_id'] as String: CookingTaskCard.fromJson(task),
      },
      tasks: [
        for (final task in tasks)
          (
            id: task['task_id'] as String,
            label: task['label'] as String,
            state: task['state'] as String,
          ),
      ],
    );
  }
}

class CookingPlanException implements Exception {
  const CookingPlanException(this.statusCode, {this.code});

  final int statusCode;
  final String? code;

  factory CookingPlanException.fromResponse(http.Response response) {
    String? code;

    try {
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body is Map<String, dynamic>) {
        final error = body['error'];
        if (error is Map<String, dynamic> && error['code'] is String) {
          code = error['code'] as String;
        }
      }
    } on FormatException {
      // JSON 오류 본문이 없으면 HTTP 상태 코드로 안내한다.
    }

    return CookingPlanException(response.statusCode, code: code);
  }
}
