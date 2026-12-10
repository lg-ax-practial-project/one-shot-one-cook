import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http/http.dart' as http;

import '../config/api_config.dart';
import '../plan/cooking_plan_api.dart';

class ApplianceApi {
  const ApplianceApi(this.client, this.token);

  final http.Client client;
  final String? token;

  Uri _uri(String route) {
    final endpoint = ApiConfig.endpoint([route]);
    return kIsWeb ? Uri.base.resolveUri(endpoint) : endpoint;
  }

  Map<String, String> get _headers => {
    'Accept': 'application/json',
    if (token != null) 'Authorization': 'Bearer $token',
  };

  Map<String, dynamic> _read(http.Response response, Set<int> codes) {
    if (!codes.contains(response.statusCode)) {
      throw CookingPlanException.fromResponse(response);
    }
    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }

  Future<List<Map<String, dynamic>>> list(String route) async {
    final response = await client
        .get(_uri(route), headers: _headers)
        .timeout(const Duration(seconds: 15));
    return (_read(response, {200})['items'] as List)
        .cast<Map<String, dynamic>>();
  }

  Future<Map<String, dynamic>> register(String modelCode, String key) async {
    final response = await client
        .post(
          _uri('user-appliances'),
          headers: {
            ..._headers,
            'Content-Type': 'application/json',
            'Idempotency-Key': key,
          },
          body: jsonEncode({'model_code': modelCode, 'source': 'catalog'}),
        )
        .timeout(const Duration(seconds: 15));
    return _read(response, {200, 201});
  }
}
