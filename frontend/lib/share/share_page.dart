import 'package:flutter/material.dart';

import 'package:uuid/uuid.dart';

import 'menu_recognition_api.dart';

import 'package:flutter/foundation.dart' show kDebugMode, kIsWeb;
import 'package:http/http.dart' as http;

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

class SharePage extends StatefulWidget {
  const SharePage({super.key, required this.pageUri, this.api});

  final Uri pageUri;
  final MenuRecognitionApi? api;

  @override
  State<SharePage> createState() => _SharePageState();
}

class _SharePageState extends State<SharePage> {
  http.Client? _localClient;
  MenuRecognitionApi? _localApi;

  @override
  void initState() {
    super.initState();

    const useLocalProxy = bool.fromEnvironment('USE_LOCAL_API_PROXY');

    if (widget.api == null && kIsWeb && kDebugMode && useLocalProxy) {
      final client = http.Client();
      _localClient = client;
      _localApi = MenuRecognitionApi(client: client);
    }
  }

  @override
  void dispose() {
    _localClient?.close();
    super.dispose();
  }

  bool _loading = false;
  String? _message;
  List<String> _labels = [];

  String? _requestKey;
  String? _jobId;

  Future<void> _analyze(Uri link) async {
    if (_loading) return;

    final api = widget.api ?? _localApi;
    if (api == null) {
      setState(() => _message = '분석 서버 연결 전이야.');
      return;
    }

    setState(() {
      _loading = true;
      _message = '분석 중…';
      _labels = [];
    });

    try {
      final key = _requestKey ??= const Uuid().v4();
      final jobId = _jobId ??= await api.submitLink(
        link: link,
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
            final labels = <String>[];

            if (job.recipeIds.isNotEmpty) {
              final catalog = await api.getRecipeLabels();
              if (!mounted) return;

              for (final id in job.recipeIds) {
                final label = catalog[id];
                if (label != null) labels.add(label);
              }
            }

            setState(() {
              _labels = labels;
              _message = labels.isNotEmpty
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
    final link = findSharedYouTubeUrl(widget.pageUri);

    return Scaffold(
      appBar: AppBar(title: const Text('공유받은 영상')),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          SelectableText(link?.toString() ?? '공유 내용에서 유튜브 링크를 찾지 못했어.'),
          if (link != null) ...[
            const SizedBox(height: 16),
            FilledButton(
              onPressed: _loading ? null : () => _analyze(link),
              child: Text(_jobId != null && !_loading ? '결과 다시 확인' : '메뉴 분석하기'),
            ),
          ],
          if (_message != null) ...[
            const SizedBox(height: 16),
            Text(_message!),
          ],
          for (final label in _labels) ListTile(title: Text(label)),
        ],
      ),
    );
  }
}
