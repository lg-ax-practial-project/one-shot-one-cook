import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import 'package:flutter/foundation.dart' show kDebugMode, kIsWeb;
import 'package:http/http.dart' as http;
import 'package:uuid/uuid.dart';

import '../share/menu_recognition_api.dart';

class IngredientPhotoPage extends StatefulWidget {
  const IngredientPhotoPage({super.key});

  @override
  State<IngredientPhotoPage> createState() => _IngredientPhotoPageState();
}

class _IngredientPhotoPageState extends State<IngredientPhotoPage> {
  final _picker = ImagePicker();
  Uint8List? _photoBytes;
  bool _picking = false;
  String? _error;

  static const _useLocalProxy = bool.fromEnvironment('USE_LOCAL_API_PROXY');

  final _client = http.Client();
  XFile? _photo;
  bool _analyzing = false;
  String? _requestKey;
  String? _jobId;
  String? _analysisMessage;
  List<String> _ingredients = [];

  Future<void> _analyzePhoto() async {
    final photo = _photo;
    final bytes = _photoBytes;
    if (_analyzing || _picking || photo == null || bytes == null) return;

    if (!(kIsWeb && kDebugMode && _useLocalProxy)) {
      setState(() => _analysisMessage = '로컬 테스트 서버로 접속해줘.');
      return;
    }

    final filename = photo.name.toLowerCase();
    final mimeType = filename.endsWith('.png') ? 'image/png' : 'image/jpeg';

    setState(() {
      _analyzing = true;
      _analysisMessage = '분석 중…';
      _ingredients = [];
    });

    final api = MenuRecognitionApi(client: _client);

    try {
      final jobId = _jobId ??= await api.submitIngredientPhoto(
        bytes: bytes,
        filename: photo.name,
        mimeType: mimeType,
        requestKey: _requestKey ??= const Uuid().v4(),
      );

      for (var attempt = 0; attempt < 60 && mounted; attempt++) {
        final job = await api.getJob(jobId);
        if (!mounted) return;

        switch (job.status) {
          case 'completed':
            setState(() {
              _ingredients = job.detectedIngredients;
              _analysisMessage = _ingredients.isEmpty
                  ? '인식된 재료가 없어.'
                  : '인식된 재료';
              _requestKey = null;
              _jobId = null;
            });
            return;
          case 'failed':
            _requestKey = null;
            _jobId = null;
            throw const MenuApiException('재료 분석에 실패했어. 다시 시도해줘.');
          case 'queued':
          case 'processing':
            await Future<void>.delayed(const Duration(seconds: 1));
          default:
            throw const MenuApiException('분석 상태를 확인할 수 없어.');
        }
      }

      if (mounted) {
        setState(() => _analysisMessage = '분석이 길어지고 있어. 결과를 다시 확인해줘.');
      }
    } on MenuApiException catch (error) {
      if (mounted) setState(() => _analysisMessage = error.message);
    } catch (_) {
      if (mounted) {
        setState(() => _analysisMessage = '서버 응답을 확인하지 못했어. 다시 시도해줘.');
      }
    } finally {
      if (mounted) setState(() => _analyzing = false);
    }
  }

  @override
  void dispose() {
    _client.close();
    super.dispose();
  }

  Future<void> _pickPhoto() async {
    setState(() {
      _picking = true;
      _error = null;
    });

    try {
      final photo = await _picker.pickImage(source: ImageSource.gallery);
      if (photo == null || !mounted) return;

      final bytes = await photo.readAsBytes();
      if (!mounted) return;

      final filename = photo.name.toLowerCase();
      if (!filename.endsWith('.jpg') &&
          !filename.endsWith('.jpeg') &&
          !filename.endsWith('.png')) {
        setState(() => _error = 'JPG 또는 PNG 사진을 선택해줘.');
        return;
      }

      setState(() {
        _photo = photo;
        _photoBytes = bytes;
        _requestKey = null;
        _jobId = null;
        _analysisMessage = null;
        _ingredients = [];
      });
    } catch (_) {
      if (mounted) {
        setState(() => _error = '사진을 열지 못했어. 다시 선택해줘.');
      }
    } finally {
      if (mounted) setState(() => _picking = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final photoBytes = _photoBytes;

    return Scaffold(
      appBar: AppBar(title: const Text('재료 사진')),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          if (photoBytes != null)
            Image.memory(
              photoBytes,
              height: 240,
              fit: BoxFit.contain,
              semanticLabel: '선택한 재료 사진',
              errorBuilder: (_, _, _) =>
                  const Text('미리볼 수 없는 사진이야. 다른 사진을 선택해줘.'),
            ),
          if (_error != null) Text(_error!),
          const SizedBox(height: 16),
          FilledButton(
            onPressed: _picking || _analyzing ? null : _pickPhoto,
            child: Text(photoBytes == null ? '사진 선택' : '다른 사진 선택'),
          ),
          if (photoBytes != null)
            FilledButton(
              onPressed: _picking || _analyzing ? null : _analyzePhoto,
              child: Text(_jobId == null ? '재료 분석하기' : '결과 다시 확인'),
            ),
          if (_analysisMessage != null) Text(_analysisMessage!),
          for (final ingredient in _ingredients)
            ListTile(title: Text(ingredient)),
        ],
      ),
    );
  }
}
