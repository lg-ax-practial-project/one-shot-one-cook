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
  final _recommendationContextId = const Uuid().v4();
  int _recommendationRevision = 0;
  String? _selectionMode;
  final _mainIngredients = <String>{};
  Map<String, dynamic>? _recommendationPage;
  final _recommendationDetails = <String, Map<String, dynamic>>{};
  String? _selectedRecipeId;

  bool get _busy => _picking || _analyzing || _recommending;

  void _clearRecommendations({bool invalidateSelection = true}) {
    _recommendationRevision++;
    _recommendationPage = null;
    _recommendationDetails.clear();
    if (invalidateSelection) {
      _selectionMode = null;
      _mainIngredients.clear();
      if (_ingredients.isNotEmpty) _mainIngredients.add(_ingredients.first);
    }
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
    if (_ingredients.length > 1 && _selectionMode == null) {
      setState(
        () => _recommendationMessage = '꼭 사용하고 싶은 재료 선택 또는 전체 활용을 선택해 주세요.',
      );
      return;
    }
    final mode = _ingredients.length == 1 ? 'MAIN_SELECTED' : _selectionMode;
    final mains = mode == 'MAIN_SELECTED'
        ? (_ingredients.length == 1 ? _ingredients : _mainIngredients.toList())
        : <String>[];
    if (mode == 'MAIN_SELECTED' && mains.isEmpty) {
      setState(() => _recommendationMessage = '꼭 사용하고 싶은 재료를 선택해 주세요.');
      return;
    }
    final revision = ++_recommendationRevision;

    setState(() {
      _recommending = true;
      _recommendationMessage = '추천 중…';
      _recommendations = [];
      _selectedRecipeId = null;
    });

    try {
      final api = MenuRecognitionApi(client: _client, token: widget.token);
      final page = await api.submitRecommendation(
        input: {
          'request_context_id': _recommendationContextId,
          'request_revision': revision,
          'confirmed_ingredients': List<String>.of(_ingredients),
          'selection_mode': mode,
          'main_ingredients': mains,
        },
        requestKey: _recommendationKey ??= const Uuid().v4(),
      );
      if (!mounted || revision != _recommendationRevision) return;

      setState(() {
        _recommendationPage = page;
        _setRecommendationItems(page, append: false);
        _recommendationMessage = _recommendations.isEmpty
            ? '추천 조건이나 재료 역할을 확인해 주세요.'
            : '추천 메뉴 · 추정 표시와 부족 재료를 확인해 주세요.';
        _recommendationKey = null;
      });
    } on MenuApiException catch (error) {
      if (mounted) setState(() => _recommendationMessage = error.message);
    } catch (_) {
      if (mounted) {
        setState(() => _recommendationMessage = '추천에 실패했어. 다시 시도해줘.');
      }
    } finally {
      if (mounted) {
        setState(() {
          _recommending = false;
          _recommendationKey = null;
        });
      }
    }
  }

  void _setRecommendationItems(
    Map<String, dynamic> page, {
    required bool append,
  }) {
    if (!append) {
      _recommendations = [];
      _recommendationDetails.clear();
    }
    final ids = _recommendations.map((r) => r.recipeId).toSet();
    for (final row in (page['items'] as List).cast<Map<String, dynamic>>()) {
      final id = row['recipe_id'] as String;
      if (!ids.add(id)) continue;
      _recommendationDetails[id] = row;
      _recommendations.add((
        recipeId: id,
        label: row['menu_name'] as String,
        missing: List<String>.from(row['missing_ingredients'] as List),
      ));
    }
  }

  Future<void> _moreRecommendations() async {
    final page = _recommendationPage;
    if (_busy || page == null || page['has_more'] != true) return;
    final revision = _recommendationRevision;
    setState(() => _recommending = true);
    try {
      final next =
          await MenuRecognitionApi(
            client: _client,
            token: widget.token,
          ).getRecommendationPage(
            page['recommendation_set_id'] as String,
            page['next_cursor'] as String,
          );
      if (!mounted || revision != _recommendationRevision) return;
      setState(() {
        _recommendationPage = next;
        _setRecommendationItems(next, append: true);
      });
    } on MenuApiException catch (error) {
      if (mounted) setState(() => _recommendationMessage = error.message);
    } catch (_) {
      if (mounted) {
        setState(() => _recommendationMessage = '더 보기를 불러오지 못했어요. 다시 시도해 주세요.');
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
            if (_ingredients.length > 1) ...[
              const Text('재료 활용 방식'),
              DropdownButton<String>(
                value: _selectionMode,
                hint: const Text('활용 방식을 선택해 주세요'),
                items: const [
                  DropdownMenuItem(
                    value: 'MAIN_SELECTED',
                    child: Text('꼭 사용하고 싶은 재료 선택'),
                  ),
                  DropdownMenuItem(
                    value: 'ALL_AVAILABLE',
                    child: Text('전체 보유 재료 활용'),
                  ),
                ],
                onChanged: _busy
                    ? null
                    : (value) => setState(() {
                        _clearRecommendations(invalidateSelection: false);
                        _selectionMode = value;
                      }),
              ),
              if (_selectionMode == 'MAIN_SELECTED')
                for (final name in _ingredients)
                  CheckboxListTile(
                    title: Text(name),
                    value: _mainIngredients.contains(name),
                    onChanged: _busy
                        ? null
                        : (selected) => setState(() {
                            _clearRecommendations(invalidateSelection: false);
                            if (selected == true) {
                              _mainIngredients.add(name);
                            } else {
                              _mainIngredients.remove(name);
                            }
                          }),
                  ),
            ],
            if (_recommendationMessage != null) Text(_recommendationMessage!),
            if (_recommendationPage?['safety_notice'] is String)
              Text(
                '${_recommendationPage!['safety_notice']} 확인 필요 메뉴: '
                '${((_recommendationPage!['allergy_check_candidates'] as List?) ?? []).map((r) => (r as Map)['menu_name']).join(', ')}',
              ),

            for (final recipe in _recommendations)
              ListTile(
                title: Text(recipe.label),
                subtitle: Text(
                  '${_recommendationDetails[recipe.recipeId]?['recommendation_status'] == 'ESTIMATED' ? '역할·필수 여부 추정 · ' : ''}'
                  '${(_recommendationDetails[recipe.recipeId]?['reasons'] as List? ?? []).join(' · ')}\n'
                  '${recipe.missing.isEmpty ? '등록 재료 기준 부족 항목 없음 · 수량 확인 필요' : '부족한 재료 · ${recipe.missing.join(', ')}'}',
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
            if (_recommendationPage?['has_more'] == true)
              OutlinedButton(
                onPressed: _busy ? null : _moreRecommendations,
                child: const Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text('다음 5개 더 보기'),
                    SizedBox(width: 6),
                    ExcludeSemantics(child: Text('▼')),
                  ],
                ),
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
