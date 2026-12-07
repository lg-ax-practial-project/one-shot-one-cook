import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http/http.dart' as http;

import '../config/api_config.dart';

class CookingPlanApi {
  CookingPlanApi({required this.client, this.token});

  final http.Client client;
  final String? token;

  Future<({String sessionId, String jobId})> createSession({
    required String recipeId,
    required int servings,
    required String spicy,
    required String salt,
    required String requestKey,
    List<String> applianceIds = const [],
  }) async {
    final endpoint = ApiConfig.endpoint(['sessions']);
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
            'recipe_ids': [recipeId],
            'servings': servings,
            'preferences': {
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

  Future<String> getJobStatus(String jobId) async {
    final data = await _get(['jobs', jobId]);
    return data['status'] as String;
  }

  Future<CookingSession> getSession(String sessionId) async {
    final data = await _get(['sessions', sessionId]);
    return CookingSession.fromJson(data);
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

  Future<Map<String, dynamic>> _get(List<String> segments) async {
    final endpoint = ApiConfig.endpoint(segments);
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
      throw CookingPlanException(response.statusCode);
    }

    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }
}

typedef CookingTask = ({String id, String label, String state});

class CookingSession {
  const CookingSession({
    required this.state,
    required this.planVersion,
    required this.tasks,
  });

  final String state;
  final int planVersion;
  final List<CookingTask> tasks;

  List<String> get taskLabels => [for (final task in tasks) task.label];

  factory CookingSession.fromJson(Map<String, dynamic> data) {
    final tasks = (data['tasks'] as List).cast<Map<String, dynamic>>();

    return CookingSession(
      state: data['state'] as String,
      planVersion: data['plan_version'] as int,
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
