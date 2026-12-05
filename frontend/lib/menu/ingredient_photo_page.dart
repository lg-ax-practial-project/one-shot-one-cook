import 'dart:typed_data';

import 'package:flutter/foundation.dart' show kDebugMode, kIsWeb;
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:image_picker/image_picker.dart';
import 'package:uuid/uuid.dart';

import '../share/menu_recognition_api.dart';

import 'meal_preferences_page.dart';

class IngredientPhotoPage extends StatefulWidget {
  const IngredientPhotoPage({super.key, this.token});

  final String? token;

  @override
  State<IngredientPhotoPage> createState() => _IngredientPhotoPageState();
}

class _IngredientPhotoPageState extends State<IngredientPhotoPage> {
  static const _useLocalProxy = bool.fromEnvironment('USE_LOCAL_API_PROXY');

  final _picker = ImagePicker();
  final _client = http.Client();
  final _ingredientInput = TextEditingController();

  XFile? _photo;
  Uint8List? _photoBytes;
  bool _picking = false;
  bool _analyzing = false;
  bool _recommending = false;
  String? _error;

  String? _requestKey;
  String? _jobId;
  String? _analysisMessage;
  bool _hasAnalysisResult = false;
  List<String> _ingredients = [];
  List<UncertainIngredient> _uncertainIngredients = [];
  IngredientRetake? _retake;

  String? _recommendationKey;
  String? _recommendationMessage;
  List<RecommendedRecipe> _recommendations = [];
  String? _selectedRecipeId;

  bool get _busy => _picking || _analyzing || _recommending;

  void _clearRecommendations() {
    _recommendationKey = null;
    _recommendationMessage = null;
    _recommendations = [];
    _selectedRecipeId = null;
  }

  void _addIngredient() {
    final name = _ingredientInput.text.trim();
    if (_busy ||
        name.isEmpty ||
        name.runes.length > 60 ||
        _ingredients.length >= 60 ||
        _ingredients.contains(name)) {
      return;
    }

    setState(() {
      _ingredients.add(name);
      _uncertainIngredients.removeWhere((item) => item.name == name);
      _clearRecommendations();
    });
    _ingredientInput.clear();
  }

  Future<void> _recommendRecipes() async {
    if (_busy || _ingredients.isEmpty) return;

    setState(() {
      _recommending = true;
      _recommendationMessage = '추천 중…';
      _recommendations = [];
      _selectedRecipeId = null;
    });

    try {
      final api = MenuRecognitionApi(client: _client, token: widget.token);
      final items = await api.recommendRecipes(
        ingredients: List<String>.of(_ingredients),
        requestKey: _recommendationKey ??= const Uuid().v4(),
      );
      if (!mounted) return;

      setState(() {
        _recommendations = items;
        _recommendationMessage = items.isEmpty ? '추천할 메뉴를 찾지 못했어.' : '추천 메뉴';
        _recommendationKey = null;
      });
    } on MenuApiException catch (error) {
      if (mounted) setState(() => _recommendationMessage = error.message);
    } catch (_) {
      if (mounted) {
        setState(() => _recommendationMessage = '추천에 실패했어. 다시 시도해줘.');
      }
    } finally {
      if (mounted) setState(() => _recommending = false);
    }
  }

  Future<void> _analyzePhoto() async {
    final photo = _photo;
    final bytes = _photoBytes;
    if (_busy || photo == null || bytes == null || _retake != null) return;

    final hasToken = widget.token?.isNotEmpty ?? false;
    final usesLocalProxy = kIsWeb && kDebugMode && _useLocalProxy;

    if (!hasToken && !usesLocalProxy) {
      setState(() => _analysisMessage = '체험을 시작한 뒤 사진을 분석해줘.');
      return;
    }

    final filename = photo.name.toLowerCase();
    final mimeType = filename.endsWith('.png') ? 'image/png' : 'image/jpeg';

    setState(() {
      _analyzing = true;
      _analysisMessage = '분석 중…';
      _ingredients = [];
      _uncertainIngredients = [];
      _hasAnalysisResult = false;
      _clearRecommendations();
      _ingredientInput.clear();
    });

    final api = MenuRecognitionApi(client: _client, token: widget.token);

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
              _ingredients = List<String>.of(job.detectedIngredients);
              _uncertainIngredients = List.of(job.uncertainIngredients);
              _retake = job.retake;
              _hasAnalysisResult = _retake == null;
              _analysisMessage =
                  _retake?.reason ??
                  (_ingredients.isEmpty ? '인식된 재료가 없어.' : '인식된 재료');
              _requestKey = null;
              _jobId = null;
            });
            return;
          case 'failed':
            _requestKey = null;
            _jobId = null;
            throw MenuApiException(job.errorMessage ?? '재료 분석에 실패했어. 다시 시도해줘.');
          case 'queued':
          case 'processing':
            await Future<void>.delayed(const Duration(seconds: 1));
            continue;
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

  Future<void> _pickPhoto() async {
    if (_busy) return;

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
        _uncertainIngredients = [];
        _retake = null;
        _hasAnalysisResult = false;
        _clearRecommendations();
        _ingredientInput.clear();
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
  void dispose() {
    _client.close();
    _ingredientInput.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final photoBytes = _photoBytes;
    final retake = _retake;

    RecommendedRecipe? selectedRecipe;
    for (final recipe in _recommendations) {
      if (recipe.recipeId == _selectedRecipeId) {
        selectedRecipe = recipe;
        break;
      }
    }
    final recipeToPlan = selectedRecipe;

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
            onPressed: _busy ? null : _pickPhoto,
            child: Text(
              retake != null
                  ? '다시 찍은 사진 선택'
                  : (photoBytes == null ? '사진 선택' : '다른 사진 선택'),
            ),
          ),
          if (photoBytes != null && retake == null)
            FilledButton(
              onPressed: _busy ? null : _analyzePhoto,
              child: Text(_jobId == null ? '재료 분석하기' : '결과 다시 확인'),
            ),
          if (_analysisMessage != null) Text(_analysisMessage!),
          if (retake != null) Text(retake.guidance),
          if (_hasAnalysisResult) ...[
            for (final ingredient in _ingredients)
              ListTile(
                title: Text(ingredient),
                trailing: IconButton(
                  tooltip: '$ingredient 삭제',
                  icon: const Icon(Icons.close),
                  onPressed: _busy
                      ? null
                      : () => setState(() {
                          _ingredients.remove(ingredient);
                          _clearRecommendations();
                        }),
                ),
              ),
            if (_uncertainIngredients.isNotEmpty) const Text('사진에서 확실하지 않은 재료'),
            for (final candidate in _uncertainIngredients)
              ListTile(
                title: Text(candidate.name),
                subtitle: Text(candidate.reason),
                trailing: TextButton(
                  onPressed: _busy || _ingredients.length >= 60
                      ? null
                      : () => setState(() {
                          _ingredients.add(candidate.name);
                          _uncertainIngredients.remove(candidate);
                          _clearRecommendations();
                        }),
                  child: const Text('있어요'),
                ),
              ),
            TextField(
              controller: _ingredientInput,
              enabled: !_busy,
              decoration: const InputDecoration(labelText: '추가할 재료'),
              textInputAction: TextInputAction.done,
              onSubmitted: (_) => _addIngredient(),
            ),
            OutlinedButton(
              onPressed: _busy ? null : _addIngredient,
              child: const Text('재료 추가'),
            ),
            FilledButton(
              onPressed: _busy || _ingredients.isEmpty
                  ? null
                  : _recommendRecipes,
              child: const Text('이 재료로 메뉴 추천'),
            ),
            if (_recommendationMessage != null) Text(_recommendationMessage!),

            for (final recipe in _recommendations)
              ListTile(
                title: Text(recipe.label),
                subtitle: Text(
                  recipe.missing.isEmpty
                      ? '필요한 재료가 모두 있어.'
                      : '부족한 재료 · ${recipe.missing.join(', ')}',
                ),
                selected: _selectedRecipeId == recipe.recipeId,
                trailing: _selectedRecipeId == recipe.recipeId
                    ? const Text('선택됨')
                    : null,
                onTap: _busy
                    ? null
                    : () {
                        setState(() {
                          _selectedRecipeId =
                              _selectedRecipeId == recipe.recipeId
                              ? null
                              : recipe.recipeId;
                        });
                      },
              ),
            if (recipeToPlan != null)
              FilledButton(
                onPressed: _busy
                    ? null
                    : () {
                        Navigator.of(context).push(
                          MaterialPageRoute<void>(
                            builder: (_) => MealPreferencesPage(
                              recipe: recipeToPlan,
                              token: widget.token,
                            ),
                          ),
                        );
                      },
                child: const Text('인원·취향 설정'),
              ),
          ],
        ],
      ),
    );
  }
}
