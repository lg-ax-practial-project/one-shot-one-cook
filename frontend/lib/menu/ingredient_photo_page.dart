import 'dart:typed_data';

import 'package:flutter/foundation.dart' show kDebugMode, kIsWeb;
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:image_picker/image_picker.dart';
import 'package:uuid/uuid.dart';

import '../share/menu_recognition_api.dart';
import '../theme/app_theme.dart';

import 'ingredient_retake_copy.dart';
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
              _analysisMessage = _retake != null
                  ? null
                  : '재료 ${_ingredients.length}개를 찾았어요';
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

  Future<void> _pickPhoto({ImageSource source = ImageSource.gallery}) async {
    if (_busy) return;

    final replacingRetake = _retake != null;
    setState(() {
      _picking = true;
      _error = null;
    });

    try {
      final photo = await _picker.pickImage(source: source);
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

    if (mounted && replacingRetake && _retake == null) {
      await _analyzePhoto();
    }
  }

  Future<void> _chooseReplacementPhoto() async {
    final source = await showModalBottomSheet<ImageSource>(
      context: context,
      builder: (sheetContext) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text('새 사진 선택', style: AppText.title),
            ListTile(
              leading: const Icon(Icons.camera_alt_outlined),
              title: const Text('지금 다시 찍기'),
              onTap: () => Navigator.pop(sheetContext, ImageSource.camera),
            ),
            ListTile(
              leading: const Icon(Icons.photo_library_outlined),
              title: const Text('앨범에서 고르기'),
              onTap: () => Navigator.pop(sheetContext, ImageSource.gallery),
            ),
            TextButton(
              onPressed: () => Navigator.pop(sheetContext),
              child: const Text('취소'),
            ),
          ],
        ),
      ),
    );
    if (mounted && source != null) await _pickPhoto(source: source);
  }

  void _enterIngredientsManually() {
    setState(() {
      _retake = null;
      _photo = null;
      _photoBytes = null;
      _hasAnalysisResult = true;
      _analysisMessage = '재료 이름을 입력해 주세요.';
    });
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
    final retakeCopy = ingredientRetakeCopy[retake?.reasonCode];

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
        padding: const EdgeInsets.all(AppSizes.pagePadding),
        children: [
          Text(
            _analyzing ? '사진 속 재료를\n찾고 있어요' : '있는 재료를 알려주세요',
            style: AppText.step,
          ),
          const SizedBox(height: AppSizes.gap),
          if (_analyzing) ...[
            const StatusChip('분석 중'),
            const SizedBox(height: AppSizes.gap),
            const LinearProgressIndicator(),
            const SizedBox(height: AppSizes.gap),
          ],
          if (photoBytes != null)
            ClipRRect(
              borderRadius: BorderRadius.circular(AppSizes.cardRadius),
              child: Image.memory(
                photoBytes,
                height: 240,
                fit: BoxFit.contain,
                semanticLabel: '선택한 재료 사진',
                errorBuilder: (_, _, _) =>
                    const Text('미리볼 수 없는 사진이야. 다른 사진을 선택해줘.'),
              ),
            ),
          if (_error != null) Text(_error!),
          const SizedBox(height: 16),
          FilledButton(
            onPressed: _busy
                ? null
                : retake == null
                ? () => _pickPhoto()
                : _chooseReplacementPhoto,
            child: Text(
              retake != null
                  ? '새 사진 선택'
                  : (photoBytes == null ? '사진 선택' : '다른 사진 선택'),
            ),
          ),
          if (photoBytes != null && retake == null)
            FilledButton(
              onPressed: _busy ? null : _analyzePhoto,
              child: Text(_jobId == null ? '재료 분석하기' : '결과 다시 확인'),
            ),
          if (_analysisMessage != null) Text(_analysisMessage!),
          if (retake != null) ...[
            const SizedBox(height: AppSizes.gap),
            Card(
              color: AppColors.primarySoft,
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const StatusChip('다시 찍어 주세요'),
                    const SizedBox(height: 8),
                    Text(
                      retakeCopy?.title ?? retake.reason,
                      style: AppText.title,
                    ),
                    if (retakeCopy != null) Text(retake.reason),
                    const SizedBox(height: 8),
                    if (retakeCopy == null)
                      Text(retake.guidance, style: AppText.sub)
                    else ...[
                      const Text('이렇게 찍어 주세요', style: AppText.bodyBold),
                      for (final tip in retakeCopy.tips)
                        Text('• $tip', style: AppText.sub),
                    ],
                  ],
                ),
              ),
            ),
          ],
          if (!_hasAnalysisResult && !_analyzing)
            TextButton(
              onPressed: _busy ? null : _enterIngredientsManually,
              child: const Text('사진 없이 재료 직접 입력'),
            ),
          if (_hasAnalysisResult) ...[
            if (_ingredients.isNotEmpty)
              const StatusChip('찾은 재료', kind: StatusChipKind.ok),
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
            if (_uncertainIngredients.isNotEmpty) const StatusChip('확실하지 않아요'),
            for (final candidate in _uncertainIngredients)
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(candidate.name, style: AppText.bodyBold),
                      Text(candidate.reason, style: AppText.sub),
                      Wrap(
                        spacing: 8,
                        children: [
                          TextButton(
                            onPressed: _busy || _ingredients.length >= 60
                                ? null
                                : () => setState(() {
                                    if (!_ingredients.contains(
                                      candidate.name,
                                    )) {
                                      _ingredients.add(candidate.name);
                                    }
                                    _uncertainIngredients.remove(candidate);
                                    _clearRecommendations();
                                  }),
                            child: const Text('있어요'),
                          ),
                          TextButton(
                            onPressed: _busy
                                ? null
                                : () => setState(
                                    () =>
                                        _uncertainIngredients.remove(candidate),
                                  ),
                            child: const Text('없어요'),
                          ),
                        ],
                      ),
                    ],
                  ),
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
