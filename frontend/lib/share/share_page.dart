import 'dart:typed_data';

import 'package:flutter/foundation.dart' show kDebugMode, kIsWeb;
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:image_picker/image_picker.dart';
import 'package:uuid/uuid.dart';

import '../auth/guest_photo_entry_page.dart';
import '../menu/meal_preferences_page.dart';
import '../theme/app_theme.dart';
import 'menu_recognition_api.dart';

Uri? findSharedYouTubeUrl(Uri pageUri) {
  final params = pageUri.queryParameters;
  final pattern = RegExp(r'https?://[^\s<>"“”]+', caseSensitive: false);

  for (final value in [params['url'], params['text']]) {
    if (value == null) continue;

    for (final match in pattern.allMatches(value)) {
      final candidate = match
          .group(0)!
          .replaceFirst(RegExp(r'[.,!?;:)\]}]+$'), '');
      final uri = Uri.tryParse(candidate);
      if (uri == null) continue;

      final host = uri.host.toLowerCase();
      if (host == 'youtu.be' ||
          host == 'youtube.com' ||
          host.endsWith('.youtube.com')) {
        return uri;
      }
    }
  }

  return null;
}

enum MenuInput { video, dishPhoto, recipeName }

class SharePage extends StatefulWidget {
  const SharePage({
    super.key,
    required this.pageUri,
    this.api,
    this.token,
    this.input = MenuInput.video,
  });

  final Uri pageUri;
  final MenuRecognitionApi? api;
  final String? token;
  final MenuInput input;

  @override
  State<SharePage> createState() => _SharePageState();
}

class _SharePageState extends State<SharePage> {
  final _input = TextEditingController();
  final _picker = ImagePicker();
  http.Client? _localClient;
  MenuRecognitionApi? _localApi;
  XFile? _photo;
  Uint8List? _photoBytes;
  bool _picking = false;

  @override
  void initState() {
    super.initState();

    const useLocalProxy = bool.fromEnvironment('USE_LOCAL_API_PROXY');

    if (widget.api == null &&
        (widget.token != null || (kIsWeb && kDebugMode && useLocalProxy))) {
      final client = http.Client();
      _localClient = client;
      _localApi = MenuRecognitionApi(client: client, token: widget.token);
    }
  }

  @override
  void dispose() {
    _input.dispose();
    _localClient?.close();
    super.dispose();
  }

  bool _loading = false;
  String? _message;
  Map<String, String> _recipes = {};

  String? _requestKey;
  String? _jobId;

  void _resetResults() {
    _message = null;
    _recipes = {};
    _requestKey = null;
    _jobId = null;
  }

  Future<void> _pickDishPhoto(ImageSource source) async {
    if (_picking || _loading) return;
    setState(() => _picking = true);
    try {
      final photo = await _picker.pickImage(source: source);
      if (photo == null || !mounted) return;
      final name = photo.name.toLowerCase();
      if (!name.endsWith('.jpg') &&
          !name.endsWith('.jpeg') &&
          !name.endsWith('.png')) {
        setState(() => _message = 'JPG 또는 PNG 사진을 선택해 주세요.');
        return;
      }
      final bytes = await photo.readAsBytes();
      if (!mounted) return;
      setState(() {
        _photo = photo;
        _photoBytes = bytes;
        _resetResults();
      });
    } catch (_) {
      if (mounted) setState(() => _message = '사진을 열지 못했어요.');
    } finally {
      if (mounted) setState(() => _picking = false);
    }
  }

  Future<void> _analyze({Uri? link}) async {
    if (_loading) return;

    final api = widget.api ?? _localApi;
    if (api == null) {
      Navigator.of(context).push<void>(
        MaterialPageRoute<void>(
          builder: (_) => GuestPhotoEntryPage(
            destination: (token) => SharePage(
              pageUri: link == null
                  ? widget.pageUri
                  : Uri(path: '/share', queryParameters: {'url': '$link'}),
              token: token,
              input: widget.input,
            ),
          ),
        ),
      );
      return;
    }

    setState(() {
      _loading = true;
      _message = widget.input == MenuInput.recipeName ? '찾는 중…' : '분석 중…';
      _recipes = {};
    });

    try {
      if (widget.input == MenuInput.recipeName) {
        final recipes = await api.getRecipeLabels(query: _input.text.trim());
        if (!mounted) return;
        setState(() {
          _recipes = recipes;
          _message = recipes.isEmpty ? '메뉴를 찾지 못했어요.' : '찾은 메뉴';
        });
        return;
      }

      final key = _requestKey ??= const Uuid().v4();
      final jobId = _jobId ??= link != null
          ? await api.submitLink(link: link, requestKey: key)
          : await api.submitDishPhoto(
              bytes: _photoBytes!,
              filename: _photo!.name,
              mimeType: _photo!.name.toLowerCase().endsWith('.png')
                  ? 'image/png'
                  : 'image/jpeg',
              requestKey: key,
            );

      for (var attempt = 0; attempt < 60; attempt++) {
        if (!mounted) return;
        final job = await api.getJob(jobId);
        if (!mounted) return;

        switch (job.status) {
          case 'queued':
          case 'processing':
            await Future<void>.delayed(const Duration(seconds: 1));
            continue;

          case 'completed':
            final recipes = <String, String>{};

            if (job.recipeIds.isNotEmpty) {
              final catalog = await api.getRecipeLabels();
              if (!mounted) return;

              for (final id in job.recipeIds) {
                final label = catalog[id];
                if (label != null) recipes[id] = label;
              }
            }

            setState(() {
              _recipes = recipes;
              _message = recipes.isNotEmpty
                  ? '메뉴 후보'
                  : job.recipeIds.isEmpty
                  ? '메뉴 후보를 찾지 못했어.'
                  : '후보의 메뉴 이름을 확인할 수 없어.';
            });
            _jobId = null;
            _requestKey = null;
            return;

          case 'failed':
            _jobId = null;
            _requestKey = null;
            throw const MenuApiException('분석에 실패했어. 다시 시도해줘.');

          default:
            throw const MenuApiException('분석을 계속할 수 없어. 상태를 다시 확인해줘.');
        }
      }

      throw const MenuApiException('분석이 길어지고 있어. 잠시 뒤 다시 확인해줘.');
    } on MenuApiException catch (error) {
      if (mounted) setState(() => _message = error.message);
    } catch (error) {
      debugPrint('메뉴 분석 요청 오류: $error');
      if (mounted) {
        setState(() => _message = '서버 응답을 확인하지 못했어. 다시 시도해줘.');
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final input = widget.input;
    final link = input == MenuInput.video
        ? findSharedYouTubeUrl(widget.pageUri)
        : null;

    final (title, heading) = switch (input) {
      MenuInput.video => ('공유받은 영상', '영상에서 메뉴 찾기'),
      MenuInput.dishPhoto => ('완성 요리 사진', '사진에서 메뉴 찾기'),
      MenuInput.recipeName => ('메뉴 직접 입력', '어떤 요리를 만들까요?'),
    };

    return Scaffold(
      appBar: AppBar(title: Text(title)),
      body: ListView(
        padding: const EdgeInsets.all(AppSizes.pagePadding),
        children: [
          Text(heading, style: AppText.step),
          const SizedBox(height: 16),
          if (link != null)
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: SelectableText(link.toString()),
              ),
            )
          else if (input == MenuInput.dishPhoto)
            ..._dishPhotoInput()
          else ...[
            if (input == MenuInput.video && widget.pageUri.path == '/share')
              const Text('공유 내용에서 유튜브 링크를 찾지 못했어요.'),
            TextField(
              controller: _input,
              enabled: !_loading,
              keyboardType: input == MenuInput.video ? TextInputType.url : null,
              maxLength: input == MenuInput.recipeName ? 100 : null,
              decoration: InputDecoration(
                labelText: input == MenuInput.video ? '유튜브 링크' : '메뉴 이름',
              ),
              onChanged: (_) => setState(_resetResults),
            ),
          ],
          _submitButton(link),
          if (_message != null) ...[
            const SizedBox(height: 16),
            Text(_message!),
          ],
          for (final recipe in _recipes.entries)
            Card(
              child: ListTile(
                leading: const Icon(Icons.restaurant_outlined),
                title: Text(recipe.value),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => Navigator.of(context).push<void>(
                  MaterialPageRoute<void>(
                    builder: (_) => MealPreferencesPage(
                      recipe: (
                        recipeId: recipe.key,
                        label: recipe.value,
                        missing: const <String>[],
                      ),
                      token: widget.token ?? widget.api?.token,
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }

  List<Widget> _dishPhotoInput() => [
    if (_photoBytes != null)
      ClipRRect(
        borderRadius: BorderRadius.circular(AppSizes.cardRadius),
        child: Image.memory(_photoBytes!, height: 200, fit: BoxFit.cover),
      ),
    Wrap(
      spacing: AppSizes.gap,
      children: [
        OutlinedButton.icon(
          onPressed: _loading || _picking
              ? null
              : () => _pickDishPhoto(ImageSource.camera),
          icon: const Icon(Icons.photo_camera_outlined),
          label: const Text('촬영하기'),
        ),
        OutlinedButton.icon(
          onPressed: _loading || _picking
              ? null
              : () => _pickDishPhoto(ImageSource.gallery),
          icon: const Icon(Icons.photo_library_outlined),
          label: const Text('앨범에서 선택'),
        ),
      ],
    ),
  ];

  Widget _submitButton(Uri? sharedLink) {
    final input = widget.input;
    final link = input == MenuInput.video
        ? sharedLink ??
              findSharedYouTubeUrl(Uri(queryParameters: {'url': _input.text}))
        : null;
    final canSubmit = switch (input) {
      MenuInput.video => link != null,
      MenuInput.dishPhoto => _photoBytes != null && !_picking,
      MenuInput.recipeName => _input.text.trim().isNotEmpty,
    };
    return Padding(
      padding: const EdgeInsets.only(top: 16),
      child: FilledButton(
        onPressed: _loading || !canSubmit ? null : () => _analyze(link: link),
        child: Text(
          input == MenuInput.recipeName
              ? '메뉴 검색'
              : _jobId != null && !_loading
              ? '결과 다시 확인'
              : '메뉴 분석하기',
        ),
      ),
    );
  }
}
