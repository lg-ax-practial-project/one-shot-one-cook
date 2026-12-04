import 'package:flutter/foundation.dart';

class ApiConfig {
  static const _server = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'http://10.0.2.2:8000',
  );

  static Uri endpoint(List<String> segments) {
    final path = Uri(pathSegments: ['', 'v1', ...segments]);

    if (kIsWeb) return path;

    return Uri.parse(_server).resolveUri(path);
  }
}