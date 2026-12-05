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
      throw CookingPlanException(response.statusCode);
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

  Future<({String state, List<String> taskLabels})> getSession(
    String sessionId,
  ) async {
    final data = await _get(['sessions', sessionId]);
    final tasks = (data['tasks'] as List).cast<Map<String, dynamic>>();

    return (
      state: data['state'] as String,
      taskLabels: [for (final task in tasks) task['label'] as String],
    );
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

class CookingPlanException implements Exception {
  const CookingPlanException(this.statusCode);

  final int statusCode;
}
