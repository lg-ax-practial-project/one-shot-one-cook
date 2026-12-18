import 'dart:async';
import 'dart:convert';
import 'dart:math' show Random;
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/foundation.dart' show kDebugMode, kIsWeb;
import 'package:http/http.dart' as http;
import 'package:image_picker/image_picker.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:uuid/uuid.dart';

import '../auth/guest_auth_api.dart';
import '../config/api_config.dart';
import '../menu/ingredient_retake_copy.dart';
import '../plan/cooking_plan_api.dart';
import '../share/menu_recognition_api.dart';
import '../voice/cooking_voice_command.dart';
import '../voice/stt_service.dart';
import '../voice/cooking_speech_service.dart';
import 'recipe_instruction.dart';
import 'appliance_api.dart';

typedef _Data = Map<String, dynamic>;
typedef _Photo = ({Uint8List bytes, String name, String mime});
typedef _Query = ({String kind, String value});

final _dishSeparator = RegExp(r'\s*[,，/·ㆍ+&]\s*|\s+(?:그리고|및|와|과|하고|이랑|랑)\s+');
final _attachedDishConjunction = RegExp(r'(?<=[가-힣]{2})(?:와|과|하고|이랑|랑)\s+');

// Same rule as Recognition's text step: requests, conditions and lists are
// sentences; anything else is a menu name for the title search.
final _menuRequestWords = RegExp(
  r'추천|만들|요리해|먹|뭐|무엇|어떤|있어|있는데|해줘|주세요|싶|알려|레시피|빼|없이|말고|알레르기|알러지|하고|안 ?매운|[?？,，]',
);

bool isMenuSentence(String text) =>
    text.length > 40 || _menuRequestWords.hasMatch(text);

const _videoHosts = {
  'youtube.com',
  'www.youtube.com',
  'm.youtube.com',
  'youtu.be',
  'instagram.com',
  'www.instagram.com',
};

Uri? findCookingVideo(String value) {
  for (final match in RegExp(
    r'https://[^\s<>"“”]+',
    caseSensitive: false,
  ).allMatches(value)) {
    final url = Uri.tryParse(
      match[0]!.replaceFirst(RegExp(r'[.,!?;)\]}]+$'), ''),
    );
    if (url != null &&
        _videoHosts.contains(url.host) &&
        url.userInfo.isEmpty &&
        !url.hasPort &&
        url.toString().length <= 2048) {
      return url;
    }
  }
  return null;
}

Uri? _youtubeWatchLink(Uri source) {
  final segments = source.pathSegments;
  final id = switch (source.host) {
    'youtu.be' when segments.length == 1 => segments.first,
    'youtube.com' || 'www.youtube.com' || 'm.youtube.com' => switch (segments) {
      ['watch'] => source.queryParameters['v'],
      ['shorts' || 'live' || 'embed', final id] => id,
      _ => null,
    },
    _ => null,
  };
  if (id == null || !RegExp(r'^[\w-]{11}$').hasMatch(id)) return null;
  final start = source.queryParameters['t'];
  return Uri.https('www.youtube.com', '/watch', {
    'v': id,
    if (start != null && RegExp(r'^\d{1,6}s?$').hasMatch(start)) 't': start,
  });
}

class PrototypeFlow {
  PrototypeFlow({
    http.Client? client,
    bool? useProxy,
    this.captureTaskPhoto,
    this.showCookingVideo,
    this.closeCookingVideo,
    this.readMemberProfile,
    this.writeMemberProfile,
    this.readGuestToken,
    this.writeGuestToken,
    this.readVideoSelection,
    this.writeVideoSelection,
    this.openLoginBrowser,
    this.takePendingLogin,
  }) : _client = client ?? http.Client(),
       _ownsClient = client == null,
       _useProxy =
           useProxy ??
           (kDebugMode &&
               kIsWeb &&
               const bool.fromEnvironment('USE_LOCAL_API_PROXY'));

  final http.Client _client;
  final Future<Uint8List?> Function()? captureTaskPhoto;
  final FutureOr<String?> Function()? readVideoSelection;
  final FutureOr<void> Function(String)? writeVideoSelection;
  final Future<void> Function(Uri watchUrl, String? stepLabel)?
  showCookingVideo;
  final void Function()? closeCookingVideo;
  final ({String? name, String label})? Function()? readMemberProfile;
  final void Function(({String? name, String label})?)? writeMemberProfile;
  final String? Function()? readGuestToken;
  final void Function(String?)? writeGuestToken;

  /// Opens the Google or Kakao login page outside the app WebView.
  final Future<bool> Function(Uri)? openLoginBrowser;

  /// A phone web login that left this page for the server login and came
  /// back: its provider and handoff, removed from storage once read.
  final ({String provider, String handoff})? Function()? takePendingLogin;
  final bool _ownsClient;
  final bool _useProxy;
  final _keys = <String, String>{};
  final _labels = <String, String>{};
  final _referenceSteps = <String, List<dynamic>>{};
  final _referenceTitles = <String, String>{};
  final _recommendationContextId = const Uuid().v4();
  int _recommendationRevision = 0;
  String? _recommendationSetId;
  final _picker = ImagePicker();
  SttService? _stt;
  CookingSpeechService? _tts;
  int _voiceRevision = 0;

  CookingSpeechService get _speech =>
      _tts ??= CookingSpeechService(client: _client, token: () => _token);
  bool _closed = false;
  bool _running = false;
  Completer<void>? _pollWake;
  Completer<void>? _loginWake;
  DateTime? _loginGiveUpAt;
  bool _agreed = false;
  bool _historyAllowed = false;
  String? _token;
  List<String> _appliances = [];
  final _registeredApplianceIds = <String>{};
  String? _activeSessionId;
  String? _sessionId;
  String? _planJob;
  String? _planInput;
  CookingSession? _session;
  List<String> _meal = [];
  String? _reviewId;
  String? _menuJob;
  _Query? _menuQuery;
  _Photo? _menuPhoto;
  _Photo? _pendingIngredientPhoto;
  _Photo? _taskPhoto;
  String? _photoJob;
  String? _photoTask;
  String? _retakeOf;
  int _photoRetakes = 0;
  _Data? _photoResult;
  DateTime? _startedAt;

  MenuRecognitionApi get _menu =>
      MenuRecognitionApi(client: _client, token: _token);
  CookingPlanApi get _plan => CookingPlanApi(client: _client, token: _token);

  String _key(String operation) =>
      _keys.putIfAbsent(operation, const Uuid().v4);

  Future<String?> handle(
    String message, {
    void Function(String)? updateVoice,
    void Function(int requestId, String stage)? updateProgress,
  }) async {
    if (_closed || message.length > 7100000) return null;
    final Object? decoded;
    try {
      decoded = jsonDecode(message);
    } on FormatException {
      return null;
    }
    if (decoded is! _Data ||
        decoded['channel'] != 'oneCookRequest' ||
        decoded['id'] is! int ||
        decoded['action'] is! String ||
        decoded['data'] is! _Data) {
      return null;
    }
    final id = decoded['id'];
    Map<String, Object?> reply({Object? data, String? error}) => {
      'channel': 'oneCookReply',
      'id': id,
      if (error == null) 'data': data else 'error': error,
    };
    if (_agreed &&
        (decoded['action'] == 'saveSessionVideos' ||
            decoded['action'] == 'readSessionVideos')) {
      try {
        final data = await _videoSelection(
          decoded['data'] as _Data,
          save: decoded['action'] == 'saveSessionVideos',
        );
        return _closed ? null : jsonEncode(reply(data: data));
      } catch (error) {
        return _closed ? null : jsonEncode(reply(error: _message(error)));
      }
    }
    // Home loads both lists in the background. Neither should block a
    // search, a shared link, or the other lookup.
    final action = decoded['action'];
    if (_agreed &&
        (action == 'applianceModels' || action == 'userAppliances')) {
      final token = _token;
      final registered = action == 'userAppliances';
      try {
        final items = await ApplianceApi(
          _client,
          token,
        ).list(registered ? 'user-appliances' : 'appliance-models');
        if (_closed || token != _token) {
          return jsonEncode(reply(data: {'items': []}));
        }
        if (registered) {
          _registeredApplianceIds.addAll(
            items.map((item) => item['appliance_id'] as String),
          );
        }
        return jsonEncode(reply(data: {'items': items}));
      } catch (error) {
        return jsonEncode(reply(error: _message(error)));
      }
    }
    if (_agreed && action == 'preparationHelp') {
      try {
        final taskId = (decoded['data'] as _Data)['taskId'];
        final task = _current;
        if (task == null || task.id != taskId) {
          return jsonEncode(reply(data: {'matches': [], 'items': []}));
        }
        final result = await _plan.preparationHelp(task.label);
        return _closed ? null : jsonEncode(reply(data: result));
      } catch (error) {
        return _closed ? null : jsonEncode(reply(error: _message(error)));
      }
    }
    if (_agreed && decoded['action'] == 'recommendCookingVideo') {
      try {
        final data = decoded['data'] as _Data;
        final menu = (data['menu'] as String? ?? '').trim();
        if (menu.isEmpty || menu.length > 100) {
          throw const FormatException('메뉴 이름을 확인해 주세요.');
        }
        return jsonEncode(
          reply(data: {'videos': await _menu.getReferenceVideos(menu)}),
        );
      } catch (error) {
        return jsonEncode(reply(error: _message(error)));
      }
    }
    if (_agreed &&
        (decoded['action'] == 'stopVoice' ||
            decoded['action'] == 'speak' ||
            decoded['action'] == 'speakReference' ||
            decoded['action'] == 'speakSafetyNotice')) {
      try {
        if (decoded['action'] == 'speak') {
          return jsonEncode(reply(data: await _speak()));
        }
        if (decoded['action'] == 'speakSafetyNotice') {
          return jsonEncode(
            reply(data: {'voice': await _speech.speak('안전을 직접 확인해 주세요.')}),
          );
        }
        if (decoded['action'] == 'speakReference') {
          return jsonEncode(
            reply(data: await _speakReference(decoded['data'] as _Data)),
          );
        }
        await stopVoice();
        return jsonEncode(reply(data: {'voice': '음성 안내 멈춤'}));
      } catch (error) {
        return jsonEncode(reply(error: _message(error)));
      }
    }
    if (_agreed && decoded['action'] == 'recheck') {
      final wake = _pollWake;
      if (wake != null && !wake.isCompleted) wake.complete();
      return jsonEncode(reply(data: <String, Object?>{}));
    }
    if (_agreed && action == 'closeCookingVideo') {
      closeCookingVideo?.call();
      return jsonEncode(reply(data: <String, Object?>{}));
    }
    if (_agreed && (action == 'stepImages' || action == 'stepImageFocus')) {
      try {
        final result = await _stepImages(action as String, decoded['data'] as _Data);
        return _closed ? null : jsonEncode(reply(data: result));
      } catch (error) {
        return _closed ? null : jsonEncode(reply(error: _message(error)));
      }
    }
    // P0 TASK 2: the step-scene request and its result poll run beside the cooking requests, like the picture
    // poll. Through the single-request lock a poll refused the user's step moves, and a move refused the request.
    if (_agreed && _videoSceneActions.contains(action)) {
      try {
        final result = await _dispatch(
          action as String,
          decoded['data'] as _Data,
          updateVoice,
          (_) {},
        );
        return _closed ? null : jsonEncode(reply(data: result));
      } catch (error) {
        return _closed ? null : jsonEncode(reply(error: _message(error)));
      }
    }
    if (_running) return jsonEncode(reply(error: '먼저 진행 중인 요청을 기다려 주세요.'));
    _running = true;
    try {
      final result = await _dispatch(
        decoded['action'],
        decoded['data'],
        updateVoice,
        (stage) => updateProgress?.call(id as int, stage),
      );
      return _closed ? null : jsonEncode(reply(data: result));
    } catch (error) {
      return _closed ? null : jsonEncode(reply(error: _message(error)));
    } finally {
      _running = false;
    }
  }

  /// P0 TASK 3: the picture poll and the focus call run beside other requests. They used to go through the
  /// single-request lock, so a step move tapped while a poll was in flight was refused.
  Future<Object?> _stepImages(String action, _Data data) async {
    if (action == 'stepImages') {
      // P0 TASK 3: pictures made after planning replace the guide drawings
      // without a reload. Only this session's tasks are returned.
      final sessionId = _sessionId;
      if (sessionId == null || sessionId != data['sessionId']) {
        return {'tasks': <String, Object?>{}};
      }
      final fresh = await _plan.getSession(sessionId);
      if (_sessionId != sessionId) return {'tasks': <String, Object?>{}};
      _keepStepPictures(fresh);
      return {
        'tasks': {
          for (final entry in fresh.taskCards.entries)
            entry.key: {
              'imageUrl': ?entry.value.imageUrl,
              'imageAlt': ?entry.value.imageAlt,
              'imageStatus': ?entry.value.imageStatus,
              // P0 TASK 2: the poll also carries each step's scene, so a refresh never drops a linked scene.
              ..._sceneFields(entry.value),
            },
        },
      };
    }
    final sessionId = _sessionId;
    final taskId = data['taskId'];
    if (sessionId == null || sessionId != data['sessionId'] || taskId is! String) {
      return {'ok': false};
    }
    try {
      await _plan.focusStepImage(sessionId: sessionId, taskId: taskId);
    } catch (_) {
      return {'ok': false};
    }
    return {'ok': true};
  }

  /// A step move renders the step card from this session copy, so pictures the poll found are kept here too;
  /// otherwise a made picture went back to the guide drawing until the next poll. Only the picture fields of
  /// steps that still exist in the same plan version change.
  void _keepStepPictures(CookingSession fresh) {
    final current = _session;
    if (current == null || current.planVersion != fresh.planVersion) return;
    final cards = Map<String, CookingTaskCard>.of(current.taskCards);
    var changed = false;
    for (final entry in fresh.taskCards.entries) {
      final card = cards[entry.key];
      final picture = entry.value;
      if (card == null ||
          (card.imageUrl == picture.imageUrl &&
              card.imageStatus == picture.imageStatus &&
              card.imageAlt == picture.imageAlt &&
              card.videoUrl == picture.videoUrl &&
              card.videoStartSec == picture.videoStartSec &&
              card.videoEndSec == picture.videoEndSec)) {
        continue;
      }
      // P0 TASK 2: the scene comes from the server copy too. It used to keep this copy's scene, so a scene
      // linked after the plan was made was lost again whenever pictures refreshed.
      cards[entry.key] = CookingTaskCard(
        title: card.title,
        ingredients: card.ingredients,
        imageUrl: picture.imageUrl,
        imageAlt: picture.imageAlt,
        imageStatus: picture.imageStatus,
        videoUrl: picture.videoUrl,
        videoStartSec: picture.videoStartSec,
        videoEndSec: picture.videoEndSec,
        preferenceNotes: card.preferenceNotes,
      );
      changed = true;
    }
    if (!changed) return;
    _session = CookingSession(
      state: current.state,
      planVersion: current.planVersion,
      tasks: current.tasks,
      recipeIds: current.recipeIds,
      taskRecipes: current.taskRecipes,
      taskCards: cards,
      photoTasks: current.photoTasks,
      hold: current.hold,
      reference: current.reference,
      recipeTitle: current.recipeTitle,
      planningResult: current.planningResult,
      cooking: current.cooking,
      externalSources: current.externalSources,
    );
  }

  static const _videoSceneActions = {
    'linkVideo',
    'selectReferenceVideo',
    'referenceVideoJob',
  };

  /// A step's scene as the page reads it; explicit nulls clear a scene of an earlier video.
  static _Data _sceneFields(CookingTaskCard card) {
    final start = card.videoStartSec;
    final end = card.videoEndSec;
    final linked = card.videoUrl != null && start != null;
    return {
      'videoUrl': linked ? card.videoUrl : null,
      'videoStartSec': linked ? start : null,
      'videoEndSec': linked && end != null && end > start ? end : null,
    };
  }

  String _message(Object error) => switch (error) {
    GuestAuthException() => politeRecipeInstruction(error.message),
    MenuApiException() => politeRecipeInstruction(error.message),
    FormatException() => error.message,
    CookingPlanException(code: 'ACTIVE_SESSION_EXISTS') => '진행 중인 조리가 있어요.',
    CookingPlanException(code: 'SAFETY_MEASUREMENT_REQUIRED') =>
      '식품용 온도계로 잰 중심온도와 유지 시간을 입력해 주세요.',
    CookingPlanException(code: 'SAFETY_MEASUREMENT_UNMET') =>
      '중심온도나 유지 시간이 기준보다 낮아요. 계속 가열한 뒤 다시 측정해 주세요.',
    CookingPlanException(statusCode: 401) =>
      '체험 인증이 만료됐어요. 새로고침한 뒤 다시 시작해 주세요.',
    CookingPlanException(code: 'APPLIANCE_REJECTED_REPLAN_REQUIRED') =>
      '이 가전 설정으로는 조리를 이어갈 수 없어요. 홈에서 새 조리 계획을 만들어 주세요.',
    CookingPlanException(code: 'CHECK_ALREADY_RECORDED') =>
      '이 단계의 사진 확인은 이미 기록됐어요. 조리 화면으로 돌아가 진행 상태를 확인해 주세요.',
    CookingPlanException(code: 'PHOTO_CHECK_UNAVAILABLE') =>
      '이 단계에서는 사진으로 상태를 확인할 수 없어요.',
    CookingPlanException(statusCode: 409) => '조리 상태가 바뀌었어요. 상태를 다시 확인해 주세요.',
    CookingPlanException(statusCode: 403) => '이 작업에 필요한 동의나 권한을 확인해 주세요.',
    CookingPlanException() => '서버에서 요청을 처리하지 못했어요. (${error.statusCode})',
    _ => '서버 또는 기기의 응답을 받지 못했어요. 다시 시도해 주세요.',
  };

  Future<Object?> _dispatch(
    String action,
    _Data data,
    void Function(String)? updateVoice,
    void Function(String) updateProgress,
  ) async {
    if (action == 'logout') {
      final token = _token;
      if (token != null) {
        await GuestAuthApi(client: _client).logoutMember(token);
      }
      _token = null;
      _memberName = null;
      _memberLabel = null;
      writeMemberProfile?.call(null);
      writeGuestToken?.call(null);
      _agreed = false;
      _historyAllowed = false;
      _appliances = [];
      _registeredApplianceIds.clear();
      _clearSession();
      _clearMemberRequests();
      return {};
    }
    if (!kIsWeb && (action == 'googleLogin' || action == 'kakaoLogin')) {
      final profile = await _appLogin(
        action == 'kakaoLogin' ? 'kakao' : 'google',
      );
      return _dispatch('googleToken', profile, updateVoice, updateProgress);
    }
    if (action == 'resumeLogin') {
      final pending = takePendingLogin?.call();
      if (pending == null) return {'loggedIn': false};
      final profile = await _collectLogin(pending.provider, pending.handoff);
      final result = await _dispatch(
        'googleToken',
        profile,
        updateVoice,
        updateProgress,
      ) as _Data;
      return {'loggedIn': true, ...result};
    }
    if (action == 'googleToken') {
      final token = data['token'];
      if (token is! String || token.isEmpty) {
        throw const FormatException('구글 로그인을 다시 진행해 주세요.');
      }
      final me = await GuestAuthApi(client: _client).getMe(token);
      _clearSession();
      _clearMemberRequests();
      _token = token;
      _memberName = (data['displayName'] as String?)?.trim();
      _memberLabel = data['provider'] == 'kakao' ? '카카오 사용자' : 'Google 사용자';
      writeGuestToken?.call(token);
      writeMemberProfile?.call((name: _memberName, label: _memberLabel!));
      _agreed = me.privacyAccepted;
      _appliances = me.applianceIds;
      _historyAllowed = me.historyAccepted;
      _activeSessionId = me.activeSessionId;
      _registeredApplianceIds.clear();
      _keys.clear();
      return {'consented': _agreed, if (_agreed) ...await _kitchen()};
    }
    if (action == 'consent') return _consent(data);
    if (action == 'restoreGuest') return _restoreGuest();
    if (!_agreed) throw const FormatException('먼저 개인정보 처리에 동의해 주세요.');
    switch (action) {
      case 'registerAppliance':
        final code = (data['modelCode'] as String? ?? '').trim().toUpperCase();
        if (code.isEmpty || code.length > 100) {
          throw const FormatException('가전 모델 코드를 확인해 주세요.');
        }
        final scope = 'register-appliance:$code';
        try {
          final item = await ApplianceApi(
            _client,
            _token,
          ).register(code, _key(scope));
          _registeredApplianceIds.add(item['appliance_id'] as String);
          _keys.remove(scope);
          return {'item': item};
        } on CookingPlanException catch (error) {
          if (error.statusCode == 404) {
            throw const FormatException('등록할 수 있는 모델인지 모델 코드와 서버 설정을 확인해 주세요.');
          }
          rethrow;
        }
      case 'pickIngredientPhoto':
        _pendingIngredientPhoto = null;
        final photo = await _readPhoto(data);
        if (photo == null) return {'cancelled': true};
        final preview = await _preview(photo);
        if (preview == null) {
          throw const FormatException('사진을 미리 볼 수 없어요. 다른 사진을 선택해 주세요.');
        }
        _pendingIngredientPhoto = photo;
        return {'photo': preview};
      case 'discardIngredientPhoto':
        _pendingIngredientPhoto = null;
        return {};
      case 'photoMenu':
        final kind = data['kind'];
        if (kind != 'ingredients_photo' && kind != 'dish_photo') {
          throw const FormatException('사진 종류를 확인해 주세요.');
        }
        if (data['retry'] != true) {
          final usePending = kind == 'ingredients_photo' &&
              data['confirmedNativePhoto'] == true;
          final photo = usePending
              ? _pendingIngredientPhoto
              : await _readPhoto(data);
          if (usePending) _pendingIngredientPhoto = null;
          if (photo == null) return {'cancelled': true};
          _menuPhoto = photo;
          _menuQuery = (kind: kind as String, value: '');
          _menuJob = null;
          _keys.remove('menu');
        }
        return _recognizeMenu(includePhoto: !kIsWeb);
      case 'link':
      case 'videoAnalysis':
        final uri = findCookingVideo(data['value'] as String? ?? '');
        if (uri == null) {
          throw const FormatException('유튜브 또는 인스타그램 영상 링크를 확인해 주세요.');
        }
        final query = (kind: 'link', value: '$uri');
        if (_menuQuery != query) {
          _menuQuery = query;
          _menuJob = null;
          _keys.remove('menu');
        }
        return _recognizeMenu(videoOnly: action == 'videoAnalysis');
      case 'playCookingVideo':
        final input = findCookingVideo(data['url'] as String? ?? '');
        final watchUrl = input == null ? null : _youtubeWatchLink(input);
        final showVideo = showCookingVideo;
        if (watchUrl == null || showVideo == null) {
          throw const FormatException('재생할 YouTube 영상 링크를 확인해 주세요.');
        }
        final label = data['stepLabel'];
        final stepStart = data['startSec'];
        final stepEnd = data['endSec'];
        final hasStart =
            stepStart is int && stepStart >= 0 && stepStart < 86400;
        await showVideo(
          hasStart
              ? watchUrl.replace(
                  queryParameters: {
                    ...watchUrl.queryParameters,
                    'start': '$stepStart',
                    if (stepEnd is int &&
                        stepEnd > stepStart &&
                        stepEnd <= 86400)
                      'end': '$stepEnd',
                  },
                )
              : watchUrl,
          label is String ? label.trim() : null,
        );
        return <String, Object?>{};
      case 'linkVideo':
        // Reference video picked for an Agent cooking plan: ask the server to
        // find each step's scene. Never blocks cooking; failures are ignored.
        final session = _session;
        final recipeId = data['recipeId'];
        final input = findCookingVideo(data['url'] as String? ?? '');
        final watch = input == null ? null : _youtubeWatchLink(input);
        if (_sessionId == null ||
            session?.planningResult == null ||
            recipeId is! String ||
            watch == null) {
          return {'linked': false};
        }
        final videoId = watch.queryParameters['v'];
        final jobId = await _plan.requestVideoLinks(
          sessionId: _sessionId!,
          recipeId: recipeId,
          url: 'https://www.youtube.com/watch?v=$videoId',
          requestKey: const Uuid().v4(),
        );
        // P0 TASK 2: the page follows this job (referenceVideoJob) and shows each step's scene as soon as it is
        // stored, instead of only after the next step move.
        return {'linked': true, 'jobId': jobId, 'sessionId': _sessionId};
      case 'selectReferenceVideo':
        final sessionId = _sessionId;
        final recipeId = data['recipeId'];
        if (sessionId == null ||
            sessionId != data['sessionId'] ||
            recipeId is! String ||
            _session?.planningResult == null) {
          return {'available': false};
        }
        final jobId = await _plan.requestVideoLinks(
          sessionId: sessionId,
          recipeId: recipeId,
          requestKey: const Uuid().v4(),
        );
        return {'jobId': jobId};
      case 'referenceVideoJob':
        final sessionId = _sessionId;
        final jobId = data['jobId'];
        if (sessionId == null ||
            sessionId != data['sessionId'] ||
            jobId is! String) {
          return {'status': 'failed'};
        }
        final job = await _plan.getJob(jobId);
        if (job['type'] != 'video_link' ||
            job['session_id'] != sessionId ||
            _sessionId != sessionId) {
          return {'status': 'failed'};
        }
        final result = job['result'];
        if (job['status'] != 'completed' || result is! _Data) {
          return {'status': job['status']};
        }
        final url = result['video_url'];
        final validVideo = url is String && findCookingVideo(url) != null;
        if (!validVideo) return {'status': 'completed'};
        final fresh = await _plan.getSession(sessionId);
        if (_sessionId != sessionId) return {'status': 'failed'};
        // The app's own session copy gets the stored scenes too, so the next screen update keeps them.
        _keepStepPictures(fresh);
        return {
          'status': 'completed',
          'linkStatus': result['status'],
          'url': url,
          'title': result['video_title'],
          'scenes': {
            for (final entry in fresh.taskCards.entries)
              if (entry.value.videoUrl == url &&
                  entry.value.videoStartSec != null &&
                  entry.value.videoEndSec != null)
                entry.key: {
                  'videoUrl': url,
                  'videoStartSec': entry.value.videoStartSec,
                  'videoEndSec': entry.value.videoEndSec,
                },
          },
          // Every step of this session with its current scene (or none), for steps that lost an earlier one.
          'tasks': {
            for (final entry in fresh.taskCards.entries)
              entry.key: _sceneFields(entry.value),
          },
        };
      case 'openVideoSearch':
        final menu = (data['menu'] as String? ?? '').trim();
        if (menu.isEmpty || menu.length > 100) {
          throw const FormatException('메뉴 이름을 확인해 주세요.');
        }
        final url = Uri.https('www.youtube.com', '/results', {
          'search_query': '$menu 만드는 법',
        });
        if (!await launchUrl(url, mode: LaunchMode.externalApplication)) {
          throw const FormatException('YouTube를 열지 못했어요.');
        }
        return <String, Object?>{};
      case 'searchMenu':
        // A sentence ("닭고기로 안 매운 요리", "땅콩 알레르기 있어") goes to
        // Recognition; a bare menu name keeps the catalog title search.
        final query = (data['query'] as String? ?? '').trim();
        if (query.isEmpty || query.length > 200) {
          throw const FormatException('찾고 싶은 요리나 재료를 확인해 주세요.');
        }
        if (isMenuSentence(query)) {
          final result = await _menu.recognizeText(query);
          if (result != null) {
            return {
              'sentence': true,
              'status': result['status'],
              'menu': result['menu'],
              'webSearch': result['web_search_available'] == true,
              'message': result['message'],
              'safetyNotice': result['safety_notice'],
              'items': _storeReferenceRecipes(
                (result['items'] as List).cast<_Data>(),
              ),
            };
          }
          if (query.length > 100) {
            throw const FormatException('문장 검색을 지금 쓸 수 없어요. 메뉴 이름으로 찾아 주세요.');
          }
        }
        final found = await _menu.getCatalogRecipes(query);
        return {'items': _storeReferenceRecipes(found)};
      case 'referenceRecipes':
        final query = (data['query'] as String? ?? '').trim();
        if (query.isEmpty || query.length > 100) {
          throw const FormatException('레시피 이름을 확인해 주세요.');
        }
        final received = await _menu.getCatalogRecipes(query);
        return {'items': _storeReferenceRecipes(received)};
      case 'menuPlanPreview':
        final menu = (data['menu'] as String? ?? '').trim();
        final servings = data['servings'] ?? 2;
        if (menu.isEmpty ||
            menu.length > 60 ||
            servings is! int ||
            servings < 1 ||
            servings > 4) {
          throw const FormatException('메뉴 이름과 인분을 확인해 주세요.');
        }
        final allowExternal = data['allowExternal'] == true;
        final jobId = await _menu.submitMenuPlan(
          menu: menu,
          servings: servings,
          requestKey: const Uuid().v4(),
          allowExternal: allowExternal,
        );
        final search = Stopwatch()..start();
        while (search.elapsed < const Duration(seconds: 305) && !_closed) {
          final job = await _menu.getJobData(jobId);
          final status = job['status'];
          if (status == 'completed') {
            final result = job['result'] as _Data;
            final id = result['external_recipe_id'];
            if (allowExternal &&
                id is String &&
                id.startsWith('ext-') &&
                id.length <= 80) {
              final title = result['title'] ?? result['menu'];
              _referenceTitles[id] = title is String && title.trim().isNotEmpty
                  ? title
                  : menu;
            }
            return result;
          }
          if (status == 'failed') {
            final error = job['error'] as _Data?;
            throw FormatException(
              error?['message'] as String? ?? '조리 계획을 만들지 못했어요.',
            );
          }
          await Future<void>.delayed(const Duration(seconds: 2));
        }
        throw const FormatException('조리 계획 확인이 오래 걸리고 있어요. 잠시 후 다시 시도해 주세요.');
      case 'recommend':
        final values = (data['ingredients'] as List)
            .cast<String>()
            .map((v) => v.trim())
            .toSet()
            .toList();
        if (values.isEmpty ||
            values.length > 60 ||
            values.any((value) => value.isEmpty || value.length > 60)) {
          throw const FormatException('재료 이름을 하나 이상 확인해 주세요.');
        }
        final revision = ++_recommendationRevision;
        _recommendationSetId = null;
        final result = await _menu.submitRecommendation(
          input: {
            'request_context_id': _recommendationContextId,
            'request_revision': revision,
            'confirmed_ingredients': values,
            if (data['selectionMode'] != null)
              'selection_mode': data['selectionMode'],
            'main_ingredients': data['mainIngredients'] ?? <String>[],
          },
          requestKey: const Uuid().v4(),
        );
        if (revision != _recommendationRevision) {
          throw const FormatException('입력이 변경되어 이전 추천 결과를 폐기했어요.');
        }
        _recommendationSetId = result['recommendation_set_id'] as String;
        return {
          ...result,
          'items': _storeReferenceRecipes(
            (result['items'] as List).cast<_Data>(),
          ),
        };
      case 'recommendMore':
        final setId = data['setId'];
        final cursor = data['cursor'];
        if (setId is! String ||
            setId != _recommendationSetId ||
            cursor is! String) {
          throw const FormatException('현재 추천에서 더 보기를 선택해 주세요.');
        }
        final result = await _menu.getRecommendationPage(setId, cursor);
        if (setId != _recommendationSetId) {
          throw const FormatException('이전 추천 결과를 폐기했어요.');
        }
        return {
          ...result,
          'items': _storeReferenceRecipes(
            (result['items'] as List).cast<_Data>(),
          ),
        };
      case 'createPlan':
        return _createPlan(data, updateProgress);
      case 'createDetailedPlan':
        return _createPlan(data, updateProgress, detailed: true);
      case 'createReferencePlan':
        final id = data['recipeId'];
        if (id is! String || !_referenceTitles.containsKey(id)) {
          throw const FormatException('기준 레시피를 다시 선택해 주세요.');
        }
        return _createPlan(
          {
            'recipes': [id],
            'servings': data['servings'] ?? 1,
            'spicy': 'normal',
            'salt': 'normal',
          },
          updateProgress,
          reference: true,
        );
      case 'activeCooking':
        final me = await GuestAuthApi(client: _client).getMe(_token);
        _activeSessionId = me.activeSessionId;
        return _activeChoice(await _readActiveSession());
      case 'resume':
        return _resume();
      case 'restartCooking':
        return _restartCooking();
      case 'start':
        final session = _requireSession();
        if (session.state == 'ready') {
          if (session.planningResult != null &&
              !_allowsDetailedStart(session.planningResult)) {
            throw const FormatException('이 맞춤 계획은 시작할 수 없어요.');
          }
          _session = await _versioned(
            () => _plan.startSession(
              sessionId: _sessionId!,
              planVersion: session.planVersion,
              requestKey: _key('start:$_sessionId:${session.planVersion}'),
            ),
          );
          if (_session!.state == 'cooking') _startedAt ??= DateTime.now();
        }
        return _progress();
      case 'previous':
        return _previous();
      case 'next':
        return _next(data);
      case 'finish':
        final session = _requireSession();
        if (session.state == 'cooking' &&
            session.tasks.isNotEmpty &&
            session.tasks.every((task) => task.state == 'done')) {
          _session = await _versioned(
            () => _plan.finishSession(
              sessionId: _sessionId!,
              planVersion: session.planVersion,
              requestKey: _key('finish:$_sessionId:${session.planVersion}'),
            ),
          );
        }
        return _progress();
      case 'listen':
        return _listen(updateVoice);
      case 'safetyVoiceIntent':
        final words = data['text'];
        if (words is! String ||
            words.trim().isEmpty ||
            words.length > 300 ||
            _session?.state != 'cooking' ||
            _sessionId == null) {
          return {};
        }
        final checks = _requireSession().requiredConfirmations;
        if (checks.any((check) => check['requires'] == 'MEASUREMENT') ||
            !checks.any(
              (check) => check['requires'] == 'SAFETY_CONFIRMATION',
            )) {
          return {};
        }
        return {
          'intent': await _plan.getVoiceIntent(
            sessionId: _sessionId!,
            text: words,
          ),
        };
      case 'wakeCommand':
        final words = data['text'];
        final reference = data['reference'] == true;
        if ((!reference && _session?.state != 'cooking') ||
            words is! String ||
            words.trim().isEmpty ||
            words.length > 300) {
          throw const FormatException('조리 중에 짧은 음성 명령을 말해 주세요.');
        }
        return _handleCookingVoice(
          words.trim(),
          updateVoice,
          reference: reference,
          narrationEnabled: data['narrationEnabled'] != false,
        );
      case 'listenReference':
        return _listen(updateVoice, reference: true);
      case 'referencePhoto':
        final photo = await captureTaskPhoto?.call();
        if (photo == null) return {'cancelled': true};
        final png =
            photo.length >= 4 &&
            photo[0] == 0x89 &&
            photo[1] == 0x50 &&
            photo[2] == 0x4e &&
            photo[3] == 0x47;
        return {
          'photo': await _preview((
            bytes: photo,
            name: 'reference',
            mime: png ? 'image/png' : 'image/jpeg',
          )),
        };
      case 'photoTask':
        return _checkTaskPhoto(data, updateProgress);
      case 'photoAnswer':
        return _answerPhoto(data['answer'] == 'yes' ? '예' : '아니요');
      case 'photoDone':
        return _closePhotoResult();
      case 'finishPhoto':
        final photo = await _readPhoto(data);
        return photo == null
            ? {'cancelled': true}
            : {'photo': await _preview(photo)};
      case 'save':
        final session = _requireSession();
        if (!_historyAllowed) {
          if (data['acceptHistory'] != true || session.state != 'finished') {
            throw const FormatException('조리 이력 저장에 동의한 경우에 저장할 수 있어요.');
          }
          await _acceptHistoryConsent();
        }
        if (session.state == 'finished') {
          await _plan.saveSession(
            _sessionId!,
            session.planVersion,
            _key('save:$_sessionId:${session.planVersion}'),
          );
        }
        return _history();
      case 'history':
        return _history();
      case 'externalRecipes':
        return {'items': await _plan.getExternalRecipes()};
      case 'externalRecipe':
      case 'deleteExternalRecipe':
        final id = data['recipeId'];
        if (id is! String || id.trim().isEmpty) {
          throw const FormatException('레시피를 선택해 주세요.');
        }
        if (action == 'externalRecipe') {
          return _plan.getExternalRecipe(id);
        }
        final scope = 'deleteExternalRecipe:$id';
        try {
          await _plan.deleteExternalRecipe(id, _key(scope));
        } on CookingPlanException catch (error) {
          if (error.code == 'EXTERNAL_RECIPE_IN_USE') {
            throw const FormatException('이 레시피로 진행 중인 조리를 끝내거나 취소한 뒤 삭제해 주세요.');
          }
          rethrow;
        }
        _keys.remove(scope);
        return {'deleted': true};
      case 'deleteHistory':
        final id = data['sessionId'];
        if (id is! String || id.trim().isEmpty) {
          throw const FormatException('삭제할 요리를 선택해 주세요.');
        }
        final scope = 'deleteHistory:$id';
        try {
          await _plan.deleteSavedSession(id, _key(scope));
        } on CookingPlanException catch (error) {
          if (error.statusCode == 404) {
            throw const FormatException('저장한 요리를 찾지 못했어요. 목록을 다시 열어 확인해 주세요.');
          }
          if (error.code == 'SESSION_JOB_ACTIVE') {
            throw const FormatException('아직 처리 중인 작업이 있어요. 잠시 후 다시 삭제해 주세요.');
          }
          if (error.code == 'SESSION_NOT_SAVED') {
            throw const FormatException('저장한 요리만 삭제할 수 있어요.');
          }
          rethrow;
        }
        _keys.remove(scope);
        return {'sessionId': id, 'deleted': true};
      default:
        throw const FormatException('이 동작은 아직 연결되지 않았어요.');
    }
  }

  /// The app came back to the front: check a pending browser login now, and
  /// stop waiting soon if the user closed the browser without signing in.
  void appResumed() {
    if (_loginWake == null) return;
    _loginGiveUpAt = DateTime.now().add(const Duration(seconds: 20));
    final wake = _loginWake;
    if (wake != null && !wake.isCompleted) wake.complete();
  }

  // Google and Kakao refuse to sign in inside a WebView, so the app opens the
  // server's web login in the phone browser and collects the result by a
  // random handoff id that only this app knows.
  Future<_Data> _appLogin(String provider) async {
    final random = Random.secure();
    final handoff = base64Url
        .encode(List<int>.generate(32, (_) => random.nextInt(256)))
        .replaceAll('=', '');
    final url = ApiConfig.endpoint(['auth', provider, 'start'])
        .replace(queryParameters: {'app': handoff});
    // The browser app, not an in-app view: a WebView fallback would be refused.
    final open =
        openLoginBrowser ??
        (Uri url) => launchUrl(url, mode: LaunchMode.externalApplication);
    if (!await open(url)) {
      throw const FormatException('로그인 화면을 열지 못했어요. 다시 시도해 주세요.');
    }
    final api = GuestAuthApi(client: _client);
    final deadline = DateTime.now().add(const Duration(seconds: 295));
    _loginGiveUpAt = null;
    try {
      while (!_closed) {
        final wake = _loginWake = Completer<void>();
        await Future.any([
          wake.future,
          Future<void>.delayed(const Duration(seconds: 2)),
        ]);
        if (_closed) break;
        try {
          final result = await api.collectAppLogin(handoff);
          if (result != null) return _loginProfile(result);
        } on GuestAuthException {
          rethrow;
        } catch (_) {
          // A dropped connection while the browser is open: ask again.
        }
        final now = DateTime.now();
        final giveUp = _loginGiveUpAt;
        if (now.isAfter(deadline) || (giveUp != null && now.isAfter(giveUp))) {
          break;
        }
      }
    } finally {
      _loginWake = null;
      _loginGiveUpAt = null;
    }
    throw FormatException(
      '${provider == 'kakao' ? '카카오' : '구글'} 로그인을 완료하지 못했어요. 다시 시도해 주세요.',
    );
  }

  static _Data _loginProfile(Map<String, dynamic> result) => {
    'token': result['token'],
    if (result['display_name'] is String) 'displayName': result['display_name'],
    'provider': result['provider'] == 'kakao' ? 'kakao' : 'google',
  };

  // The web page came back from the server login: the result is saved before
  // the redirect, so a few quick tries cover a slow first connection.
  Future<_Data> _collectLogin(String provider, String handoff) async {
    final api = GuestAuthApi(client: _client);
    for (var attempt = 0; attempt < 3 && !_closed; attempt++) {
      if (attempt > 0) await Future<void>.delayed(const Duration(seconds: 1));
      try {
        final result = await api.collectAppLogin(handoff);
        if (result != null) return _loginProfile(result);
      } on GuestAuthException {
        rethrow;
      } catch (_) {
        // Try again.
      }
    }
    throw FormatException(
      '${provider == 'kakao' ? '카카오' : '구글'} 로그인을 완료하지 못했어요. 다시 시도해 주세요.',
    );
  }

  Future<void> _acceptHistoryConsent() async {
    final auth = GuestAuthApi(client: _client);
    final me = await auth.getMe(_token);
    if (!me.privacyAccepted) {
      throw const FormatException('개인정보 처리 동의를 먼저 확인해 주세요.');
    }
    if (!me.historyAccepted) {
      final scope =
          'history-consent:${me.consentVersion}:${me.testPhotoAccepted}';
      await auth.acceptPhotoConsent(
        token: _token,
        requestKey: _key(scope),
        version: me.consentVersion ?? 'v1',
        historyStorage: true,
        testPhotoStorage: me.testPhotoAccepted,
      );
      _keys.remove(scope);
    }
    _historyAllowed = true;
  }

  Future<_Data> _consent(_Data data) async {
    if (data['privacy'] != true) {
      throw const FormatException('개인정보 처리에 동의해 주세요.');
    }
    final auth = GuestAuthApi(client: _client);
    if (!_useProxy) _token ??= await auth.issueToken();
    final history = data['history'] == true;
    final testPhoto = data['testPhoto'] == true;
    final scope = 'consent:$history:$testPhoto';
    await auth.acceptPhotoConsent(
      token: _token,
      requestKey: _key(scope),
      historyStorage: history,
      testPhotoStorage: testPhoto,
    );
    _keys.remove(scope);
    final me = await auth.getMe(_token);
    _agreed = me.privacyAccepted;
    _historyAllowed = history;
    _appliances = me.applianceIds;
    _registeredApplianceIds.clear();
    _activeSessionId = me.activeSessionId;
    if (!_agreed) throw const FormatException('저장된 동의 상태를 확인할 수 없어요.');
    if (!_useProxy) writeGuestToken?.call(_token);
    return _kitchen();
  }

  Future<_Data> _restoreGuest() async {
    final token = _useProxy ? null : readGuestToken?.call();
    if (token == null || token.isEmpty) return {'restored': false};
    try {
      final me = await GuestAuthApi(client: _client).getMe(token);
      _token = token;
      if (!me.privacyAccepted) return {'restored': false};
      final profile = readMemberProfile?.call();
      _memberName = profile?.name;
      _memberLabel = profile?.label;
      _agreed = true;
      _historyAllowed = me.historyAccepted;
      _activeSessionId = me.activeSessionId;
      _appliances = me.applianceIds;
      _registeredApplianceIds.clear();
      return {'restored': true, ...await _kitchen()};
    } on GuestAuthException catch (error) {
      if (!error.expired) rethrow;
      writeGuestToken?.call(null);
      writeMemberProfile?.call(null);
      return {'restored': false};
    }
  }

  String? _memberName;
  String? _memberLabel;

  void _clearMemberRequests() {
    _menuJob = null;
    _menuQuery = null;
    _menuPhoto = null;
    _pendingIngredientPhoto = null;
    _recommendationSetId = null;
    _recommendationRevision++;
    _labels.clear();
    _referenceSteps.clear();
    _referenceTitles.clear();
    _keys.clear();
  }

  Future<_Data> _kitchen() async {
    final active = await _readActiveSession();
    return {
      'displayName': _memberName,
      'memberLabel': _memberLabel,
      'appliances': _appliances,
      'hasActiveSession': active != null,
      ..._activeChoice(active),
    };
  }

  _Data _activeChoice(CookingSession? session) => {
    'activeSessionState': session?.state,
    'canResumeCooking': session?.state == 'cooking',
  };

  Future<CookingSession?> _readActiveSession() async {
    final id = _activeSessionId;
    if (id == null) return null;
    try {
      final session = await _plan.getSession(id);
      if (const {
        'planning',
        'plan_failed',
        'ready',
        'cooking',
      }.contains(session.state)) {
        return session;
      }
    } on CookingPlanException catch (error) {
      if (error.statusCode != 404) rethrow;
    }
    _activeSessionId = null;
    return null;
  }

  Future<_Photo?> _readPhoto(_Data data) async {
    final wire = data['bytes'];
    final Uint8List bytes;
    final String name;
    if (wire is String) {
      bytes = base64Decode(wire);
      name = data['name'] as String? ?? '';
    } else {
      if (kIsWeb) return null;
      final file = await _picker.pickImage(
        source: data['source'] == 'camera'
            ? ImageSource.camera
            : ImageSource.gallery,
        maxWidth: 1600,
        maxHeight: 1600,
        imageQuality: 88,
      );
      if (file == null) return null;
      bytes = await file.readAsBytes();
      name = file.name;
    }
    if (bytes.isEmpty || bytes.length > 5 * 1024 * 1024) {
      throw const FormatException('5MB 이하의 사진을 선택해 주세요.');
    }
    final type = switch (name.toLowerCase().split('.').last) {
      'jpg' || 'jpeg' => 'image/jpeg',
      'png' => 'image/png',
      'webp' => 'image/webp',
      _ => throw const FormatException('JPG, PNG 또는 WebP 사진을 선택해 주세요.'),
    };
    return (bytes: bytes, name: name, mime: type);
  }

  Future<String?> _preview(_Photo photo) async {
    if (photo.bytes.length <= 320000) {
      return 'data:${photo.mime};base64,${base64Encode(photo.bytes)}';
    }
    try {
      final codec = await ui.instantiateImageCodec(
        photo.bytes,
        targetWidth: 320,
      );
      try {
        final frame = await codec.getNextFrame();
        try {
          final pixels = await frame.image.toByteData(
            format: ui.ImageByteFormat.png,
          );
          return pixels == null || pixels.lengthInBytes > 500000
              ? null
              : 'data:image/png;base64,${base64Encode(pixels.buffer.asUint8List(pixels.offsetInBytes, pixels.lengthInBytes))}';
        } finally {
          frame.image.dispose();
        }
      } finally {
        codec.dispose();
      }
    } catch (_) {
      return null;
    }
  }

  Future<_Data?> _videoRecipe(
    MenuRecognitionApi api,
    String jobId,
    String? detected,
  ) async {
    try {
      final result = (await api.getJobData(jobId))['result'];
      if (result is! _Data) return null;
      final preview = result['video_recipe'];
      if (preview is! _Data || preview['found'] != true) return null;
      final id = result['external_recipe_id'];
      final title = preview['title'];
      final label = title is String && title.trim().isNotEmpty
          ? title.trim()
          : (detected ?? '영상 레시피');
      final startable =
          id is String && id.startsWith('ext-') && id.length <= 80;
      if (startable) _referenceTitles[id] = label;
      return {...preview, 'title': label, if (startable) 'recipeId': id};
    } on Object {
      return null;
    }
  }

  Future<_Data> _recognizeMenu({
    bool includePhoto = false,
    bool videoOnly = false,
  }) async {
    final query = _menuQuery;
    if (query == null) throw const FormatException('분석할 사진이나 링크를 선택해 주세요.');
    final photo = query.kind == 'link' ? null : _menuPhoto;
    final api = _menu;
    final key = _key('menu');
    _menuJob ??= switch (query.kind) {
      'link' => await api.submitLink(
        link: Uri.parse(query.value),
        requestKey: key,
      ),
      'dish_photo' => await api.submitDishPhoto(
        bytes: photo!.bytes,
        filename: photo.name,
        mimeType: photo.mime,
        requestKey: key,
      ),
      _ => await api.submitIngredientPhoto(
        bytes: photo!.bytes,
        filename: photo.name,
        mimeType: photo.mime,
        requestKey: key,
      ),
    };
    final job = await _poll(() => api.getJob(_menuJob!), (job) => job.status);
    if (job.status != 'completed') {
      _menuJob = null;
      _keys.remove('menu');
      throw FormatException(job.errorMessage ?? '분석을 완료하지 못했어요. 다시 시도해 주세요.');
    }
    if (videoOnly) {
      final detected = job.dishName?.trim();
      // R04: the worker keeps the video's own recipe on the user's account
      // (external_recipe_id) and returns a short preview to show here.
      final videoRecipe = await _videoRecipe(api, _menuJob!, detected);
      return {
        'videoMenus': [if (detected != null && detected.isNotEmpty) detected],
        'videoUrl': _youtubeWatchLink(Uri.parse(query.value))?.toString(),
        if (job.notice case String notice) 'notice': notice,
        'videoRecipe': ?videoRecipe,
      };
    }
    final catalog = job.recipeIds.isEmpty
        ? <String, String>{}
        : await api.getRecipeLabels();
    final recipeLabels = {for (final id in job.recipeIds) ?catalog[id]};
    final dishName = job.dishName?.trim();
    final recognizedMenus = {
      ...recipeLabels,
      if (dishName != null && dishName.isNotEmpty) dishName,
    };
    final dishGroups = query.kind == 'dish_photo'
        ? await _lookupDishRecipes(api, recipeLabels, dishName)
        : null;
    final candidates = job.candidateTitles;
    final batches =
        dishGroups?.values ??
        await Future.wait([
          // A shared video names DB menus of the same identity; show only those.
          for (final label
              in candidates.isEmpty
                  ? recognizedMenus
                  : candidates.values.toSet())
            api.getCatalogRecipes(label),
        ]);
    final related = <String, _Data>{};
    for (final recipe in batches.expand((batch) => batch)) {
      if (recipe['recipe_id'] case String id
          when candidates.isEmpty || candidates.containsKey(id)) {
        related[id] = recipe;
      }
    }
    final retake = job.retake;
    final advice = ingredientRetakeCopy[retake?.reasonCode];
    return {
      'ingredients': job.detectedIngredients,
      if (query.kind == 'link')
        'videoUrl': _youtubeWatchLink(Uri.parse(query.value))?.toString(),
      'uncertain': [
        for (final item in job.uncertainIngredients)
          {'name': item.name, 'reason': item.reason},
      ],
      'recognized': recognizedMenus.isNotEmpty,
      'dishName': dishName,
      if (job.notice case String notice) 'notice': notice,
      if (dishGroups != null)
        'dishGroups': [
          for (final group in dishGroups.entries)
            {'name': group.key, 'items': group.value},
        ],
      'items': dishGroups == null
          ? _storeReferenceRecipes(related.values)
          : related.values.toList(),
      if (retake != null)
        'retake': {
          'code': retake.reasonCode,
          'reason': retake.reason,
          'guidance': retake.guidance,
          if (advice != null) 'title': advice.title,
          if (advice != null) 'tips': advice.tips,
        },
      if (includePhoto && photo != null) 'photo': await _preview(photo),
    };
  }

  Future<Map<String, List<_Data>>> _lookupDishRecipes(
    MenuRecognitionApi api,
    Set<String> recipeLabels,
    String? dishName,
  ) async {
    Future<Map<String, List<_Data>>> lookup(Set<String> labels) async {
      final groups = await Future.wait([
        for (final label in labels)
          api
              .getCatalogRecipes(label)
              .then(
                (recipes) => MapEntry(label, _storeReferenceRecipes(recipes)),
              ),
      ]);
      return Map.fromEntries(groups);
    }

    if (recipeLabels.length > 1) return lookup(recipeLabels);
    if (dishName == null || dishName.isEmpty) return lookup(recipeLabels);

    final labels = dishName
        .split(_dishSeparator)
        .map((name) => name.trim())
        .where((name) => name.isNotEmpty)
        .toSet();
    if (labels.length > 1) return lookup(labels);

    final possibleLabels = dishName.split(_attachedDishConjunction).toSet();
    if (possibleLabels.length > 1) {
      final groups = await lookup(possibleLabels);
      if (groups.values.every((items) => items.isNotEmpty)) return groups;
      final original = await lookup({dishName});
      if (original[dishName]!.isNotEmpty) return original;
      if (groups.values.any((items) => items.isNotEmpty)) return groups;
      return original;
    }
    return lookup({dishName});
  }

  List<_Data> _recipeList(Map<String, String> labels) {
    _labels.addAll(labels);
    return [
      for (final recipe in labels.entries)
        {'id': recipe.key, 'label': recipe.value},
    ];
  }

  Future<T> _poll<T>(
    Future<T> Function() read,
    String Function(T) state,
  ) async {
    final end = DateTime.now().add(const Duration(seconds: 80));
    while (!_closed && DateTime.now().isBefore(end)) {
      final result = await read();
      final status = state(result);
      if (status != 'queued' &&
          status != 'processing' &&
          status != 'retrying') {
        return result;
      }
      final wake = Completer<void>();
      _pollWake = wake;
      try {
        await Future.any([
          wake.future,
          Future<void>.delayed(const Duration(seconds: 1)),
        ]);
      } finally {
        _pollWake = null;
      }
    }
    throw const FormatException('아직 처리 중이에요. 잠시 후 같은 화면에서 다시 확인해 주세요.');
  }

  Future<_Data> _createPlan(
    _Data data,
    void Function(String) updateProgress, {
    bool reference = false,
    bool detailed = false,
  }) async {
    final recipes = List<String>.from(data['recipes'] as List).toSet().toList();
    final applianceIds =
        List<String>.from(data['appliances'] as List? ?? const [])
            .where(
              detailed
                  ? _registeredApplianceIds.contains
                  : _appliances.contains,
            )
            .toSet()
            .toList();
    final servings = data['servings'];
    final spicy = data['spicy'];
    final salt = data['salt'];
    const tastes = {'low', 'normal', 'high'};
    if (recipes.isEmpty ||
        recipes.length > 2 ||
        !recipes.every(
          reference || detailed
              ? _referenceTitles.containsKey
              : _labels.containsKey,
        ) ||
        servings is! int ||
        servings < 1 ||
        servings > 4 ||
        spicy is! String ||
        salt is! String ||
        !tastes.contains(spicy) ||
        !tastes.contains(salt)) {
      throw const FormatException('메뉴와 인원·취향을 확인해 주세요.');
    }
    // User-confirmed servings of the original recipe, only when its source does not state them.
    final baseServings = data['baseServings'];
    if (baseServings != null &&
        (!detailed ||
            recipes.length != 1 ||
            baseServings is! int ||
            baseServings < 1 ||
            baseServings > 20)) {
      throw const FormatException('원본 레시피의 인분을 다시 선택해 주세요.');
    }
    if (_sessionId == null) {
      final active = await _readActiveSession();
      if (active != null) {
        _sessionId = _activeSessionId;
        _session = active;
        _meal = active.recipeIds;
      }
    }
    var old = _session;
    if (detailed && old?.state == 'ready') return _activeChoice(old);
    if (old?.state == 'cooking' ||
        old?.state == 'planning' && _planJob == null) {
      return _activeChoice(old);
    }
    final input = jsonEncode([
      recipes,
      servings,
      spicy,
      salt,
      applianceIds,
      reference,
      detailed,
      ?baseServings,
    ]);
    if (old?.state == 'ready' && input == _planInput) return _progress();
    if (_planJob != null && _planInput != input) {
      throw const FormatException('계획이 진행 중이에요. 기존 설정으로 결과를 먼저 확인해 주세요.');
    }
    final api = _plan;
    if (_planJob == null &&
        old != null &&
        (old.state == 'plan_failed' ||
            old.state == 'ready' && (reference || old.reference))) {
      final previousId = _sessionId!;
      await api.cancelSession(
        previousId,
        old.planVersion,
        _key('cancel:$previousId'),
      );
      _clearSession();
      old = null;
    }
    final key = _key('plan:$input');
    _planInput = input;
    if (_planJob == null && old?.state == 'ready') {
      if (jsonEncode(recipes) != jsonEncode(_meal)) {
        return _activeChoice(old);
      }
      _planJob = await api.replan(
        sessionId: _sessionId!,
        planVersion: old!.planVersion,
        servings: servings,
        requestKey: key,
        preferences: {
          for (final id in recipes) id: {'spicy': spicy, 'salt': salt},
        },
      );
    } else if (_planJob == null) {
      final ({String sessionId, String jobId}) created;
      try {
        created = await api.createMeal(
          recipeIds: recipes,
          servings: servings,
          spicy: spicy,
          salt: salt,
          requestKey: key,
          applianceIds: applianceIds,
          reference: reference,
          detailed: detailed,
          baseServings: {if (baseServings is int) recipes.single: baseServings},
        );
      } on CookingPlanException catch (error) {
        if (detailed && error.code == 'PLANNING_DISABLED') {
          throw const FormatException('시연 서버에서 맞춤 계획 미리보기가 아직 열리지 않았어요.');
        }
        if (error.code != 'ACTIVE_SESSION_EXISTS') rethrow;
        final me = await GuestAuthApi(client: _client).getMe(_token);
        _activeSessionId = me.activeSessionId;
        final active = await _readActiveSession();
        if (active == null) rethrow;
        return _activeChoice(active);
      }
      _sessionId = created.sessionId;
      _activeSessionId = created.sessionId;
      _planJob = created.jobId;
      _reviewId = null;
      _startedAt = null;
      _meal = recipes;
    }
    updateProgress('planning');
    final jobId = _planJob!;
    final job = await _poll(() => api.getPlanJob(jobId), (job) => job.status);
    final session = await api.getSession(_sessionId!);
    _session = session;
    _meal = session.recipeIds;
    _planJob = null;
    _keys.remove('plan:$input');
    final preview = session.planningResult;
    if (job.status == 'completed' &&
        session.state == 'ready' &&
        session.tasks.isNotEmpty &&
        (!detailed || _allowsDetailedStart(preview))) {
      return _progress();
    }
    final reason = job.errorCode == null
        ? '작업 상태 · ${job.status} / 세션 상태 · ${session.state} / 조리 단계 · ${session.tasks.length}개'
        : '오류 코드 · ${job.errorCode}';
    if (session.state == 'plan_failed') {
      try {
        await api.cancelSession(
          _sessionId!,
          session.planVersion,
          _key('cancel:$_sessionId'),
        );
        _clearSession();
      } on CookingPlanException {
        // Keep the failed session available for cleanup on the next attempt.
      }
    }
    if (detailed && job.status == 'completed' && preview != null) {
      return {'planningPreview': preview};
    }
    throw FormatException('실행 가능한 조리 계획을 받지 못했어요.\n$reason\n작업 ID · $jobId');
  }

  Future<_Data> _resume() async {
    final latest = await _readActiveSession();
    if (latest == null) {
      _clearSession();
      return _activeChoice(null);
    }
    if (latest.state != 'cooking' && latest.state != 'ready') {
      return _activeChoice(latest);
    }
    _sessionId = _activeSessionId;
    _session = latest;
    _meal = latest.recipeIds;
    _reviewId = null;
    if (!latest.reference) _labels.addAll(await _menu.getRecipeLabels());
    return _progress();
  }

  Future<_Data> _restartCooking() async {
    final session = await _readActiveSession();
    if (session != null) {
      final id = _activeSessionId!;
      final scope = 'cancel:$id:${session.planVersion}';
      await _plan.cancelSession(id, session.planVersion, _key(scope));
      _keys.remove(scope);
    }
    _clearSession();
    return {'cancelled': session != null, ..._activeChoice(null)};
  }

  void _clearSession() {
    _keys.remove('plan:$_planInput');
    _sessionId = null;
    _activeSessionId = null;
    _session = null;
    _planInput = null;
    _planJob = null;
    _reviewId = null;
    _meal = [];
    _startedAt = null;
    _taskPhoto = null;
    _photoTask = null;
    _photoJob = null;
    _retakeOf = null;
    _photoRetakes = 0;
    _photoResult = null;
  }

  CookingSession _requireSession() =>
      _session ?? (throw const FormatException('조리 계획을 먼저 만들어 주세요.'));

  CookingTask? get _active =>
      _session?.tasks.where((task) => task.state == 'active').firstOrNull;
  CookingTask? get _current => _reviewId == null
      ? _active
      : _session?.tasks.where((task) => task.id == _reviewId).firstOrNull;

  Future<CookingSession> _versioned(
    Future<CookingSession> Function() request,
  ) async {
    try {
      final next = await request();
      if (next.state == 'finished' || next.state == 'saved') {
        _activeSessionId = null;
      }
      return next;
    } on CookingPlanException catch (error) {
      if (error.statusCode != 409) rethrow;
      _session = await _plan.getSession(_sessionId!);
      _reviewId = null;
      if (_session!.state == 'finished' || _session!.state == 'saved') {
        _activeSessionId = null;
      }
      return _session!;
    }
  }

  bool _allowsDetailedStart(_Data? result) =>
      result?['plan_status'] == 'READY' && result?['start_allowed'] == true;

  bool _photoAllowed(CookingSession session, String? taskId) {
    if (session.reference) return session.photoTasks.contains(taskId);
    if (session.cooking == null) return false;
    final actions = session.cooking!['current_actions'] as List? ?? const [];
    return actions.any(
      (action) =>
          action['task_id'] == taskId && action['photo_allowed'] == true,
    );
  }

  _Data _progress() {
    final session = _requireSession();
    return {
      'sessionId': _sessionId,
      'state': session.state,
      'reference': session.reference,
      if (_allowsDetailedStart(session.planningResult))
        'detailedPlan': session.planningResult,
      if (session.externalSources.isNotEmpty)
        'externalSources': session.externalSources,
      'hold': session.hold,
      'active': _active?.id,
      'shown': _current?.id,
      'reviewing': _reviewId != null,
      'photoAllowed': _photoAllowed(session, _active?.id),
      'recipes': [
        for (final id in _meal)
          {
            'id': id,
            'label':
                (_meal.length == 1 ? session.recipeTitle : null) ??
                _labels[id] ??
                session.planTitles[id] ??
                id,
          },
      ],
      'tasks': [
        for (final task in session.tasks)
          {
            'id': task.id,
            'label': politeRecipeInstruction(task.label),
            'state': task.state,
            'recipeId': session.taskRecipes[task.id],
            if (session.taskCards[task.id]?.title case final String title)
              'title': title,
            if (session.taskCards[task.id]?.imageUrl case final String image)
              'imageUrl': image,
            if (session.taskCards[task.id]?.imageAlt case final String alt)
              'imageAlt': alt,
            if (session.taskCards[task.id]?.imageStatus case final String status)
              'imageStatus': status,
            if (session.taskCards[task.id] case CookingTaskCard(
              videoUrl: final String videoUrl,
              videoStartSec: final int start,
            )) ...{
              'videoUrl': videoUrl,
              'videoStartSec': start,
              // F25: the scene's end, so playback stops when this step's scene ends.
              if (session.taskCards[task.id]?.videoEndSec case final int end
                  when end > start)
                'videoEndSec': end,
            },
            if (session.taskCards[task.id]?.preferenceNotes case final notes?
                when notes.isNotEmpty)
              'preferenceNotes': notes,
            if (session.taskCards[task.id]?.ingredients case final ingredients?
                when ingredients.isNotEmpty)
              'ingredients': [
                for (final ingredient in ingredients)
                  {
                    'name': ingredient.name,
                    'amount_text': ingredient.amountText,
                  },
              ],
          },
      ],
      'elapsedSeconds': _elapsedSeconds(session),
      'canSave': _historyAllowed,
    };
  }

  /// Total cooking time: the server's start and end of Agent cooking (kept
  /// across a resumed session), else the time this app saw cooking start.
  int? _elapsedSeconds(CookingSession session) {
    final cooking = session.cooking;
    final started = DateTime.tryParse('${cooking?['started_at'] ?? ''}');
    if (started != null) {
      final ended = DateTime.tryParse('${cooking?['ended_at'] ?? ''}');
      final seconds = (ended ?? DateTime.now()).difference(started).inSeconds;
      return seconds < 0 ? 0 : seconds;
    }
    final local = _startedAt;
    return local == null ? null : DateTime.now().difference(local).inSeconds;
  }

  _Data _previous() {
    final session = _requireSession();
    final current = _current;
    final index =
        current == null &&
            session.state == 'cooking' &&
            session.tasks.every((task) => task.state == 'done')
        ? session.tasks.length
        : session.tasks.indexWhere((task) => task.id == current?.id);
    if (index > 0) _reviewId = session.tasks[index - 1].id;
    return _progress();
  }

  Future<_Data> _next([_Data data = const {}]) async {
    final session = _requireSession();
    if (_reviewId != null) {
      final index = session.tasks.indexWhere((task) => task.id == _reviewId);
      final next = index >= 0 && index + 1 < session.tasks.length
          ? session.tasks[index + 1]
          : null;
      _reviewId = next?.id == _active?.id ? null : next?.id;
      return _progress();
    }
    final task = _active;
    if (session.state != 'cooking' || task == null) return _progress();
    if (session.hold != 'none') {
      throw const FormatException('사진 결과나 안전 안내를 먼저 확인해 주세요.');
    }
    // Agent Cooking: a safety step needs an explicit confirmation or a thermometer reading.
    final required = {
      for (final check in session.requiredConfirmations)
        check['requires'] as String: check['instruction'] as String? ?? '',
    };
    final safetyConfirmed = data['safetyConfirmed'] == true;
    final reading = data['measurement'];
    final measurement = reading is Map
        ? (
            temperatureC: (reading['temperatureC'] as num).toDouble(),
            heldSec: (reading['heldSec'] as num).toInt(),
          )
        : null;
    if ((required.containsKey('SAFETY_CONFIRMATION') && !safetyConfirmed) ||
        (required.containsKey('MEASUREMENT') && measurement == null)) {
      return {
        ..._progress(),
        'confirmation': {
          'kind': required.containsKey('MEASUREMENT')
              ? 'MEASUREMENT'
              : 'SAFETY_CONFIRMATION',
          'instruction':
              required['MEASUREMENT'] ?? required['SAFETY_CONFIRMATION'],
        },
      };
    }
    final scope =
        '$_sessionId:${session.planVersion}:${task.id}'
        '${measurement == null ? '' : ':${measurement.temperatureC}:${measurement.heldSec}'}';
    _session = await _versioned(
      () => _plan.completeTask(
        sessionId: _sessionId!,
        planVersion: session.planVersion,
        taskId: task.id,
        eventId: _key('step-event:$scope'),
        requestKey: _key('step:$scope'),
        safetyConfirmed: safetyConfirmed,
        measurement: measurement,
      ),
    );
    return _progress();
  }

  Future<_Data> _speak() async {
    final task = _current;
    if (task == null) throw const FormatException('읽을 조리 단계가 없어요.');
    return {'voice': await _speech.speak(politeRecipeInstruction(task.label))};
  }

  List<_Data> _storeReferenceRecipes(Iterable<_Data> recipes) {
    final items = <_Data>[];
    for (final recipe in recipes) {
      final id = recipe['recipe_id'];
      final steps = recipe['steps'];
      if (id is! String ||
          steps is! List ||
          !steps.any(
            (step) => switch (step) {
              {'instruction': String text} => text.trim().isNotEmpty,
              _ => false,
            },
          )) {
        continue;
      }
      final item = _displayRecipe(recipe);
      _referenceSteps[id] = item['steps'] as List;
      if (item['title'] case final String title) _referenceTitles[id] = title;
      items.add(item);
    }
    return items;
  }

  _Data _displayRecipe(_Data recipe) {
    final steps = recipe['steps'];
    if (steps is! List) return recipe;
    return {
      ...recipe,
      'steps': [
        for (final step in steps)
          if (step is _Data && step['instruction'] is String)
            {
              ...step,
              'instruction': politeRecipeInstruction(
                step['instruction'] as String,
              ),
            }
          else
            step,
      ],
    };
  }

  Future<_Data> _speakReference(_Data data) async {
    final steps = _referenceSteps[data['recipeId']];
    final index = data['stepIndex'];
    if (steps == null || index is! int || index < 0 || index >= steps.length) {
      throw const FormatException('기준 레시피를 다시 열어 주세요.');
    }
    final step = steps[index];
    final instruction = step is _Data ? step['instruction'] : null;
    if (instruction is! String || instruction.trim().isEmpty) {
      throw const FormatException('읽을 조리 설명이 없어요.');
    }
    return {'voice': await _speech.speak(instruction)};
  }

  Future<_Data> _videoSelection(_Data data, {required bool save}) async {
    final sessionId = _sessionId;
    if (sessionId == null || data['sessionId'] != sessionId) {
      return {'videos': []};
    }
    if (save) {
      final videos = (data['videos'] as List? ?? const [])
          .whereType<_Data>()
          .take(10);
      final selections = [
        for (final video in videos)
          if (video['recipeId'] case final String recipeId
              when _session?.recipeIds.contains(recipeId) == true)
            if (video['url'] case final String url when url.length <= 2048)
              if (findCookingVideo(url) != null)
                if (video['title'] case final String title
                    when title.length <= 300)
                  {'recipeId': recipeId, 'url': url, 'title': title},
      ];
      await writeVideoSelection?.call(
        jsonEncode({'sessionId': sessionId, 'videos': selections}),
      );
      return {'videos': selections};
    }
    final stored = await readVideoSelection?.call();
    if (stored == null) return {'videos': []};
    if (jsonDecode(stored)
        case {'sessionId': final String savedId, 'videos': final List videos}
        when savedId == sessionId) {
      return {'videos': videos};
    }
    return {'videos': []};
  }

  Future<void> stopVoice() async {
    _voiceRevision++;
    await _tts?.stop();
  }

  SttService get speechInput => _stt ??= SttService();

  Future<_Data> _listen(
    void Function(String)? update, {
    bool reference = false,
  }) async {
    final revision = _voiceRevision;
    String? status;
    final words = await speechInput.listen(
      shouldListen: () => !_closed && revision == _voiceRevision,
      onStatus: (text) {
        final message = politeRecipeInstruction(text);
        status = message;
        update?.call(message);
      },
      onWords: (text) => update?.call('인식한 말 · $text'),
    );
    if (_closed || revision != _voiceRevision) return {};
    if (words == null) return {'voice': status};
    return _handleCookingVoice(words, update, reference: reference);
  }

  Future<_Data> _handleCookingVoice(
    String words,
    void Function(String)? update, {
    bool reference = false,
    bool narrationEnabled = true,
  }) async {
    final revision = _voiceRevision;
    final sessionId = _sessionId;
    final command = await resolveCookingVoiceCommand(
      words,
      classifyOnServer: (text) async {
        if (reference || sessionId == null || _session?.state != 'cooking') {
          return null;
        }
        update?.call('음성 명령을 확인하고 있어요…');
        return _plan.getVoiceIntent(sessionId: sessionId, text: text);
      },
    );
    if (_closed || revision != _voiceRevision) return {};
    switch (command) {
      case CookingVoiceCommand.next:
        if (reference) return {'command': 'next'};
        return {'progress': await _next()};
      case CookingVoiceCommand.confirmNext:
        return {'command': 'confirmNext'};
      case CookingVoiceCommand.openVideo:
        return {'command': 'openVideo'};
      case CookingVoiceCommand.closeVideo:
        return {'command': 'closeVideo'};
      case CookingVoiceCommand.previous:
        if (reference) return {'command': 'previous'};
        return {'progress': _previous()};
      case CookingVoiceCommand.repeat:
        if (!narrationEnabled) return {'voice': '조리법 읽어주기가 꺼져 있어요.'};
        if (reference) return {'command': 'repeat'};
        update?.call('음성 안내 중이에요. 호출어는 안내가 끝나면 사용할 수 있어요.');
        final result = await _speak();
        return {'voiceStatus': result['voice']};
      case CookingVoiceCommand.photoCheck:
        if (reference) return {'command': 'photo'};
        if (!_photoAllowed(_requireSession(), _active?.id) ||
            _reviewId != null) {
          return {'voice': '이 단계에서는 사진으로 상태를 확인할 수 없어요.'};
        }
        return {'camera': true};
      case CookingVoiceCommand.openPreparationHelp:
        return {'command': 'preparationHelp'};
      case CookingVoiceCommand.stepQuestion:
        if (sessionId == null || _session?.state != 'cooking') {
          return {'voice': '조리를 시작한 뒤 현재 단계나 다음 단계를 물어봐 주세요.'};
        }
        update?.call('조리 단계 질문을 확인하고 있어요…');
        final details = await _plan.askQuestionDetails(
          sessionId: sessionId,
          question: words,
          taskId: _current?.id,
        );
        final answer = politeRecipeInstruction(details.answer);
        if (_closed || revision != _voiceRevision) return {};
        if (narrationEnabled) {
          update?.call('답변을 읽고 있어요. 호출어는 안내가 끝나면 사용할 수 있어요.');
        }
        final status = narrationEnabled ? await _speech.speak(answer) : null;
        return {
          'answer': answer,
          'voiceStatus': status,
          if (details.help != null || details.suggestedEvent != null)
            'answerDetails': {
              'answer': answer,
              'help': ?details.help,
              'imageUrl': ?details.imageUrl,
              'suggested': ?details.suggestedEvent,
            },
        };
      case CookingVoiceCommand.unknown:
        return {'voice': '현재 단계를 유지했어요. 필요한 동작은 화면의 버튼을 이용해 주세요.'};
    }
  }

  Future<_Data> _checkTaskPhoto(
    _Data data,
    void Function(String) updateProgress,
  ) async {
    final session = _requireSession();
    final task = _active;
    if (session.state != 'cooking' || task == null) {
      throw const FormatException('먼저 조리를 시작해 주세요.');
    }
    if (!_photoAllowed(session, task.id)) {
      throw const FormatException('이 단계는 사진으로 확인할 수 없어요.');
    }
    if (_photoTask != task.id) _retakeOf = null;
    if (data['retry'] != true) {
      final capture = captureTaskPhoto;
      if (capture == null) throw const FormatException('카메라를 열 수 없어요.');
      final bytes = await capture();
      if (bytes == null || _closed) return {'cancelled': true};
      if (bytes.isEmpty || bytes.length > 5 * 1024 * 1024) {
        throw const FormatException('찍은 사진을 처리할 수 없어요. 다시 찍어 주세요.');
      }
      final png =
          bytes.length >= 4 &&
          bytes[0] == 0x89 &&
          bytes[1] == 0x50 &&
          bytes[2] == 0x4e &&
          bytes[3] == 0x47;
      _taskPhoto = (
        bytes: bytes,
        name: png ? 'cooking.png' : 'cooking.jpg',
        mime: png ? 'image/png' : 'image/jpeg',
      );
      _photoTask = task.id;
      _photoJob = null;
      _photoResult = null;
      _keys.remove('task-photo');
    }
    final photo = _taskPhoto;
    if (photo == null || _photoTask != task.id) {
      throw const FormatException('확인할 사진을 다시 찍어 주세요.');
    }
    updateProgress(_photoJob == null ? 'uploading' : 'checking');
    if (_photoJob == null) {
      _photoJob = await _plan.submitPhoto(
        sessionId: _sessionId!,
        planVersion: session.planVersion,
        taskId: task.id,
        requestKey: _key('task-photo'),
        bytes: photo.bytes,
        name: photo.name,
        mime: photo.mime,
        retakeOf: _retakeOf,
      );
      _photoRetakes = _retakeOf == null ? 0 : _photoRetakes + 1;
    }
    updateProgress('checking');
    return _waitPhoto();
  }

  Future<_Data> _waitPhoto() async {
    final id = _photoJob!;
    final job = await _poll(
      () => _plan.getJob(id),
      (job) => job['status'] as String,
    );
    if (job['status'] != 'completed' && job['status'] != 'waiting_input') {
      _photoJob = null;
      _keys.remove('task-photo');
      throw const FormatException('사진 확인을 완료하지 못했어요.');
    }
    _session = await _plan.getSession(_sessionId!);
    _photoResult = job['result'] as _Data;
    _retakeOf = _photoResult!['next_action'] == 'RETAKE' ? id : null;
    return {
      ..._photoResult!,
      'retakeCount': _photoRetakes,
      if (_taskPhoto != null) 'photo': await _preview(_taskPhoto!),
    };
  }

  Future<_Data> _answerPhoto(String answer) async {
    final question = _photoResult?['question'] as _Data?;
    final id = _photoJob;
    if (question == null || id == null) {
      throw const FormatException('답할 질문이 없어요.');
    }
    final scope = '$id:$answer';
    _session = await _plan.photoEvent(
      sessionId: _sessionId!,
      taskId: _photoTask!,
      jobId: id,
      planVersion: _requireSession().planVersion,
      eventId: _key('answer-event:$scope'),
      requestKey: _key('answer:$scope'),
      questionId: question['question_id'] as String,
      answer: answer,
    );
    return _waitPhoto();
  }

  Future<_Data> _closePhotoResult() async {
    final id = _photoJob;
    final action = _photoResult?['next_action'];
    if (id != null && action != null) {
      _session = await _plan.photoEvent(
        sessionId: _sessionId!,
        taskId: _photoTask!,
        jobId: id,
        planVersion: _requireSession().planVersion,
        eventId: _key('ack-event:$id'),
        requestKey: _key('ack:$id'),
      );
      _photoJob = null;
      _photoResult = null;
    }
    return action == 'GO_NEXT' ? _next() : _progress();
  }

  Future<_Data> _history() async {
    final items = await _plan.getHistory();
    if (items.isEmpty) return {'items': []};
    final labels = await _menu.getRecipeLabels();
    final details = await Future.wait(
      items.map((item) => _plan.getSession(item['session_id'] as String)),
    );
    for (final detail in details) {
      _referenceTitles.addAll(detail.planTitles);
      if (detail.recipeTitle case final String title when detail.reference) {
        _referenceTitles[detail.recipeIds.single] = title;
      }
    }
    return {
      'items': [
        for (var index = 0; index < items.length; index++)
          {
            'sessionId': items[index]['session_id'],
            'savedAt': items[index]['saved_at'],
            'reference': details[index].reference,
            'recipes': _recipeList({
              for (final id in details[index].recipeIds)
                id:
                    details[index].recipeTitle ??
                    labels[id] ??
                    // A detailed plan stores its recipe titles in the planning result.
                    details[index].planTitles[id] ??
                    id,
            }),
          },
      ],
    };
  }

  void dispose() {
    _closed = true;
    if (_ownsClient) _client.close();
    unawaited(_stt?.dispose());
    unawaited(_tts?.dispose());
  }
}
