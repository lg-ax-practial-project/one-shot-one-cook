import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http/http.dart' as http;

import '../config/api_config.dart';

class GuestAuthApi {
  GuestAuthApi({required this.client});

  final http.Client client;

  Uri _uri(List<String> segments) {
    final endpoint = ApiConfig.endpoint(segments);
    return kIsWeb ? Uri.base.resolveUri(endpoint) : endpoint;
  }

  Future<void> logoutMember(String token) async {
    final response = await client
        .post(
          _uri(['auth', 'logout']),
          headers: {'Authorization': 'Bearer $token'},
        )
        .timeout(const Duration(seconds: 15));
    if (response.statusCode != 204 && response.statusCode != 401) {
      throw const GuestAuthException('로그아웃하지 못했어요. 다시 시도해 주세요.');
    }
  }

  /// Browser login opened by the Android app: null while the user is still
  /// signing in, otherwise the member token and profile.
  Future<Map<String, dynamic>?> collectAppLogin(String handoff) async {
    final response = await client
        .post(
          _uri(['auth', 'app-login']),
          headers: {
            'Accept': 'application/json',
            'Content-Type': 'application/json',
          },
          body: jsonEncode({'handoff': handoff}),
        )
        .timeout(const Duration(seconds: 15));
    if (response.statusCode == 202) return null;
    if (response.statusCode != 200) {
      throw const GuestAuthException('로그인 결과를 받지 못했어. 다시 시도해줘.');
    }
    final data =
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    final token = data['token'];
    if (token is! String || token.isEmpty) {
      throw const GuestAuthException('로그인 결과를 받지 못했어. 다시 시도해줘.');
    }
    return data;
  }

  Future<String> issueToken() async {
    final response = await client
        .post(_uri(['guest-tokens']), headers: {'Accept': 'application/json'})
        .timeout(const Duration(seconds: 15));

    if (response.statusCode == 403) {
      throw const GuestAuthException('현재 체험 접수가 닫혀 있어.');
    }
    if (response.statusCode == 429) {
      throw const GuestAuthException('오늘의 체험 발급 한도에 도달했어.');
    }
    if (response.statusCode != 201) {
      throw const GuestAuthException('체험 토큰을 발급받지 못했어.');
    }

    final data =
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    final token = data['access_token'];
    if (token is! String || token.isEmpty) {
      throw const GuestAuthException('서버 응답에 체험 토큰이 없어.');
    }

    return token;
  }

  Future<
    ({
      String userId,
      bool privacyAccepted,
      bool historyAccepted,
      bool testPhotoAccepted,
      String? consentVersion,
      List<String> applianceIds,
      String? activeSessionId,
    })
  >
  getMe(String? token) async {
    final response = await client
        .get(
          _uri(['me']),
          headers: {
            'Accept': 'application/json',
            if (token != null) 'Authorization': 'Bearer $token',
          },
        )
        .timeout(const Duration(seconds: 15));

    if (response.statusCode == 401) {
      throw const GuestAuthException('체험 인증이 만료됐어. 다시 시작해줘.', expired: true);
    }
    if (response.statusCode != 200) {
      throw const GuestAuthException('체험 사용자 정보를 확인하지 못했어.');
    }

    final data =
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    final consent = data['consent'] as Map<String, dynamic>?;
    final items = consent?['items'] as Map<String, dynamic>?;

    return (
      userId: data['user_id'] as String,
      privacyAccepted: items?['privacy'] == true,
      historyAccepted: items?['history_storage'] == true,
      testPhotoAccepted: items?['test_photo_storage'] == true,
      consentVersion: consent?['version'] as String?,
      applianceIds: List<String>.from(
        data['appliance_ids'] as List? ?? const [],
      ),
      activeSessionId: data['active_session_id'] as String?,
    );
  }

  Future<void> acceptPhotoConsent({
    required String? token,
    required String requestKey,
    String version = 'v1',
    bool historyStorage = false,
    bool testPhotoStorage = false,
  }) async {
    final response = await client
        .post(
          _uri(['me', 'consents']),
          headers: {
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            if (token != null) 'Authorization': 'Bearer $token',
            'Idempotency-Key': requestKey,
          },
          body: jsonEncode({
            'version': version,
            'items': {
              'privacy': true,
              'history_storage': historyStorage,
              'test_photo_storage': testPhotoStorage,
            },
          }),
        )
        .timeout(const Duration(seconds: 15));

    if (response.statusCode == 401) {
      throw const GuestAuthException('체험 인증이 만료됐어. 다시 시작해줘.');
    }
    if (response.statusCode != 201) {
      throw const GuestAuthException('동의를 등록하지 못했어. 다시 시도해줘.');
    }
  }
}

class GuestAuthException implements Exception {
  const GuestAuthException(this.message, {this.expired = false});

  final String message;
  final bool expired;

  @override
  String toString() => message;
}
