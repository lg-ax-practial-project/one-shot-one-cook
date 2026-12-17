import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import '../config/api_config.dart';

typedef RecommendedRecipe = ({
  String recipeId,
  String label,
  List<String> missing,
});

typedef UncertainIngredient = ({String name, String reason});

typedef IngredientRetake = ({
  String? reasonCode,
  String reason,
  String guidance,
});

typedef MenuRecognitionJob = ({
  String status,
  List<String> recipeIds,
  String? dishName,
  // Shared video link only: same-identity DB menus (id → title) and the video/DB difference notice.
  Map<String, String> candidateTitles,
  String? notice,
  List<String> detectedIngredients,
  List<UncertainIngredient> uncertainIngredients,
  IngredientRetake? retake,
  String? errorMessage,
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
  }) => _submitPhoto(
    kind: 'ingredients_photo',
    bytes: bytes,
    filename: filename,
    mimeType: mimeType,
    requestKey: requestKey,
  );

  Future<String> submitDishPhoto({
    required Uint8List bytes,
    required String filename,
    required String mimeType,
    required String requestKey,
  }) => _submitPhoto(
    kind: 'dish_photo',
    bytes: bytes,
    filename: filename,
    mimeType: mimeType,
    requestKey: requestKey,
  );

  Future<String> _submitPhoto({
    required String kind,
    required Uint8List bytes,
    required String filename,
    required String mimeType,
    required String requestKey,
  }) async {
    final request = http.MultipartRequest('POST', _uri(['menu-recognitions']));

    request.headers.addAll({..._headers, 'Idempotency-Key': requestKey});
    request.fields['kind'] = kind;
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

  Future<MenuRecognitionJob> getJob(String jobId) async {
    final response = await client
        .get(_uri(['jobs', jobId]), headers: _headers)
        .timeout(const Duration(seconds: 15));

    final data = _readResponse(response, expectedStatus: 200);
    final status = data['status'] as String;
    if (status != 'completed') {
      final error = data['error'] as Map<String, dynamic>?;
      return (
        status: status,
        recipeIds: const <String>[],
        dishName: null,
        candidateTitles: const <String, String>{},
        notice: null,
        detectedIngredients: const <String>[],
        uncertainIngredients: const <UncertainIngredient>[],
        retake: null,
        errorMessage: error?['message'] as String?,
      );
    }

    final result = data['result'] as Map<String, dynamic>;
    if (result['schema_version'] == 'ingredient-recognition/v1') {
      final ingredients = (result['ingredients'] as List)
          .cast<Map<String, dynamic>>();
      final uncertain = (result['uncertain_ingredients'] as List)
          .cast<Map<String, dynamic>>();
      final retake = result['retake'] as Map<String, dynamic>?;
      return (
        status: status,
        recipeIds: const <String>[],
        dishName: null,
        candidateTitles: const <String, String>{},
        notice: null,
        detectedIngredients: [
          for (final item in ingredients) item['name'] as String,
        ],
        uncertainIngredients: [
          for (final item in uncertain)
            (name: item['name'] as String, reason: item['reason'] as String),
        ],
        retake: retake == null
            ? null
            : (
                reasonCode: retake['reason_code'] as String?,
                reason: retake['reason'] as String,
                guidance: retake['guidance'] as String,
              ),
        errorMessage: null,
      );
    }
    final retake = result['retake'] as Map<String, dynamic>?;
    return (
      status: status,
      recipeIds: List<String>.from(result['recipe_ids'] as List),
      dishName: result['dish_name'] as String?,
      candidateTitles: {
        for (final item
            in (result['candidates'] as List? ?? const [])
                .cast<Map<String, dynamic>>())
          if (item['recipe_id'] case String id)
            if (item['title'] case String title) id: title,
      },
      notice: result['notice'] as String?,
      detectedIngredients: List<String>.from(
        result['detected_ingredients'] as List? ?? const [],
      ),
      uncertainIngredients: const <UncertainIngredient>[],
      retake: retake == null
          ? null
          : (
              reasonCode: retake['reason_code'] as String?,
              reason: retake['reason'] as String,
              guidance: retake['guidance'] as String,
            ),
      errorMessage: null,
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

  Future<List<Map<String, dynamic>>> getReferenceVideos(String menu) async {
    final uri = _uri(['reference-video']).replace(queryParameters: {'q': menu});
    final response = await client
        .get(uri, headers: _headers)
        .timeout(const Duration(seconds: 24));
    if (response.statusCode == 404) {
      throw const MenuApiException('참고 영상 검색이 아직 열리지 않았어요.');
    }
    if (response.statusCode == 502 || response.statusCode == 503) {
      throw const MenuApiException('지금은 참고 영상을 찾지 못했어요. 잠시 후 다시 열어 주세요.');
    }
    final data = _readResponse(response, expectedStatus: 200);
    final videos = data['videos'] as List?;
    if (videos != null) return videos.cast<Map<String, dynamic>>();
    final oldVideo = data['video'] as Map<String, dynamic>?;
    return oldVideo == null ? [] : [oldVideo];
  }

  Future<List<Map<String, dynamic>>> getCatalogRecipes(String query) async {
    return _readCatalog(await _getCatalog({'q': query}));
  }

  Future<List<Map<String, dynamic>>> recommendCatalogRecipes({
    required List<String> ingredients,
    required String requestKey,
  }) async {
    final response = await _getCatalog({'ingredient': ingredients});
    return _readCatalog(response);
  }

  Future<Map<String, dynamic>> submitRecommendation({
    required Map<String, dynamic> input,
    required String requestKey,
  }) async {
    final response = await client
        .post(
          _uri(['recommendations']),
          headers: {
            ..._headers,
            'Content-Type': 'application/json',
            'Idempotency-Key': requestKey,
          },
          body: jsonEncode(input),
        )
        .timeout(const Duration(seconds: 40));
    return _readResponse(response, expectedStatus: 200);
  }

  /// Sends a sentence to the Recognition TEXT route. Returns null when the
  /// server has the feature off or cannot analyse now (503), so the caller
  /// keeps the plain title search.
  Future<Map<String, dynamic>?> recognizeText(String text) async {
    final response = await client
        .post(
          _uri(['recognitions', 'text']),
          headers: {..._headers, 'Content-Type': 'application/json'},
          body: jsonEncode({'text': text}),
        )
        .timeout(const Duration(seconds: 40));
    if (response.statusCode == 503) return null;
    return _readResponse(response, expectedStatus: 200);
  }

  /// Read-only Agent plan preview (menu-plan-preview/v1). Never creates a session.
  Future<String> submitMenuPlan({
    required String menu,
    required int servings,
    required String requestKey,
    bool allowExternal = false,
  }) async {
    final response = await client
        .post(
          _uri(['menu-plans']),
          headers: {
            ..._headers,
            'Content-Type': 'application/json',
            'Idempotency-Key': requestKey,
          },
          body: jsonEncode({
            'menu': menu,
            'servings': servings,
            if (allowExternal) 'allow_external': true,
          }),
        )
        .timeout(const Duration(seconds: 15));
    return _readResponse(response, expectedStatus: 202)['job_id'] as String;
  }

  Future<Map<String, dynamic>> getJobData(String jobId) async {
    final response = await client
        .get(_uri(['jobs', jobId]), headers: _headers)
        .timeout(const Duration(seconds: 15));
    return _readResponse(response, expectedStatus: 200);
  }

  Future<Map<String, dynamic>> getRecommendationPage(
    String setId,
    String cursor,
  ) async {
    final uri = _uri(['recommendations', setId])
        .replace(queryParameters: {'cursor': cursor});
    final response = await client
        .get(uri, headers: _headers)
        .timeout(const Duration(seconds: 15));
    return _readResponse(response, expectedStatus: 200);
  }

  Future<http.Response> _getCatalog(Map<String, dynamic> query) {
    final uri = _uri(['catalog', 'recipes']).replace(queryParameters: query);
    return client
        .get(uri, headers: _headers)
        .timeout(const Duration(seconds: 15));
  }

  List<Map<String, dynamic>> _readCatalog(http.Response response) {
    final data = _readResponse(response, expectedStatus: 200);
    return (data['items'] as List).cast<Map<String, dynamic>>();
  }

  Future<Map<String, String>> getRecipeLabels({String? query}) async {
    final uri = _uri(['recipes']);
    final response = await client
        .get(
          query == null ? uri : uri.replace(queryParameters: {'q': query}),
          headers: _headers,
        )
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
