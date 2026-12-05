import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import '../config/api_config.dart';

typedef RecommendedRecipe = ({
  String recipeId,
  String label,
  List<String> missing,
});

class MenuRecognitionApi {
  MenuRecognitionApi({required this.client, this.token});

  final http.Client client;
  final String? token;

  Uri _uri(List<String> segments) {
    final endpoint = ApiConfig.endpoint(segments);
    return kIsWeb ? Uri.base.resolveUri(endpoint) : endpoint;
  }

  Map<String, String> get _headers => {
    if (token != null) 'Authorization': 'Bearer $token',
    'Accept': 'application/json',
  };

  Future<String> submitLink({
    required Uri link,
    required String requestKey,
  }) async {
    final response = await client
        .post(
          _uri(['menu-recognitions']),
          headers: {
            ..._headers,
            'Content-Type': 'application/json',
            'Idempotency-Key': requestKey,
          },
          body: jsonEncode({'kind': 'link', 'url': link.toString()}),
        )
        .timeout(const Duration(seconds: 15));

    final data = _readResponse(response, expectedStatus: 202);
    return data['job_id'] as String;
  }

  Future<String> submitIngredientPhoto({
    required Uint8List bytes,
    required String filename,
    required String mimeType,
    required String requestKey,
  }) async {
    final request = http.MultipartRequest('POST', _uri(['menu-recognitions']));

    request.headers.addAll({..._headers, 'Idempotency-Key': requestKey});
    request.fields['kind'] = 'ingredients_photo';
    request.files.add(
      http.MultipartFile.fromBytes(
        'photo',
        bytes,
        filename: filename,
        contentType: http.MediaType.parse(mimeType),
      ),
    );

    final response = await client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 30));

    final data = _readResponse(response, expectedStatus: 202);
    return data['job_id'] as String;
  }

  Future<
    ({String status, List<String> recipeIds, List<String> detectedIngredients})
  >
  getJob(String jobId) async {
    final response = await client
        .get(_uri(['jobs', jobId]), headers: _headers)
        .timeout(const Duration(seconds: 15));

    final data = _readResponse(response, expectedStatus: 200);
    final status = data['status'] as String;

    if (status != 'completed') {
      return (
        status: status,
        recipeIds: const <String>[],
        detectedIngredients: const <String>[],
      );
    }

    final result = data['result'] as Map<String, dynamic>;

    return (
      status: status,
      recipeIds: List<String>.from(result['recipe_ids'] as List),
      detectedIngredients: List<String>.from(
        result['detected_ingredients'] as List? ?? const [],
      ),
    );
  }

  Future<List<RecommendedRecipe>> recommendRecipes({
    required List<String> ingredients,
    required String requestKey,
  }) async {
    final response = await client
        .post(
          _uri(['recipe-recommendations']),
          headers: {
            ..._headers,
            'Content-Type': 'application/json',
            'Idempotency-Key': requestKey,
          },
          body: jsonEncode({'ingredients': ingredients}),
        )
        .timeout(const Duration(seconds: 15));

    final data = _readResponse(response, expectedStatus: 200);
    final items = (data['items'] as List).cast<Map<String, dynamic>>();

    return [
      for (final item in items)
        (
          recipeId: item['recipe_id'] as String,
          label: item['label'] as String,
          missing: List<String>.from(item['missing'] as List),
        ),
    ];
  }

  Future<Map<String, String>> getRecipeLabels() async {
    final response = await client
        .get(_uri(['recipes']), headers: _headers)
        .timeout(const Duration(seconds: 15));

    final data = _readResponse(response, expectedStatus: 200);
    final items = (data['items'] as List).cast<Map<String, dynamic>>();

    return {
      for (final item in items)
        (item['recipe_id'] as String): item['label'] as String,
    };
  }

  Map<String, dynamic> _readResponse(
    http.Response response, {
    required int expectedStatus,
  }) {
    if (response.statusCode == 401) {
      throw const MenuApiException('인증 정보를 확인해줘.');
    }
    if (response.statusCode == 403) {
      throw const MenuApiException('동의 상태와 접근 권한을 확인해줘.');
    }
    if (response.statusCode != expectedStatus) {
      throw MenuApiException('서버 요청에 실패했어. (${response.statusCode})');
    }

    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }
}

class MenuApiException implements Exception {
  const MenuApiException(this.message);

  final String message;

  @override
  String toString() => message;
}
