import 'dart:async';
import 'dart:typed_data';

import 'package:camera/camera.dart';
import 'package:flutter/foundation.dart' show kIsWeb, visibleForTesting;
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

final _virtualCameraName = RegExp(r'\bvirtual\b', caseSensitive: false);

@visibleForTesting
CameraDescription preferredCookingCamera(
  List<CameraDescription> cameras, {
  required bool isWeb,
}) {
  final physical = isWeb
      ? cameras.where((camera) => !_virtualCameraName.hasMatch(camera.name))
      : cameras;
  final candidates = physical.isEmpty ? cameras : physical;
  return candidates.firstWhere(
    (camera) => camera.lensDirection == CameraLensDirection.back,
    orElse: () => candidates.first,
  );
}

class CookingPhotoPage extends StatefulWidget {
  const CookingPhotoPage({
    super.key,
    required this.guideText,
    this.returnPhoto = false,
  });

  final String guideText;
  final bool returnPhoto;

  static Future<Uint8List?> capture(BuildContext context) {
    return Navigator.of(context).push<Uint8List>(
      MaterialPageRoute(
        builder: (_) => const CookingPhotoPage(
          guideText: '음식이나 조리 도구가 화면 가운데에 오도록 찍어 주세요.',
          returnPhoto: true,
        ),
      ),
    );
  }

  @override
  State<CookingPhotoPage> createState() => _CookingPhotoPageState();
}

class _CookingPhotoPageState extends State<CookingPhotoPage>
    with WidgetsBindingObserver {
  CameraController? _camera;
  List<CameraDescription> _cameras = [];
  CameraDescription? _selectedCamera;
  Uint8List? _photo;
  String? _message;
  bool _loading = false;
  bool _takingPhoto = false;
  bool _inForeground = true;

  Future<void> _cameraWork = Future<void>.value();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _openCamera();
  }

  void _queueCameraWork(Future<void> Function() work) {
    _cameraWork = _cameraWork.then((_) => work());
  }

  void _openCamera([CameraDescription? requestedCamera]) {
    if (_loading || _takingPhoto || !_inForeground) return;

    setState(() {
      _loading = true;
      _photo = null;
      _message = null;
    });

    _queueCameraWork(() async {
      try {
        if (!mounted || !_inForeground) return;

        await _closeCamera();
        if (!mounted || !_inForeground) return;

        final cameras = (await availableCameras()).toSet().toList();
        if (!mounted || !_inForeground) return;

        if (cameras.isEmpty) {
          setState(() {
            _cameras = [];
            _selectedCamera = null;
            _message = '사용할 수 있는 카메라가 없어요.';
          });
          return;
        }

        final preferred = requestedCamera ?? _selectedCamera;
        final selectedCamera = preferred != null && cameras.contains(preferred)
            ? preferred
            : preferredCookingCamera(cameras, isWeb: kIsWeb);
        setState(() {
          _cameras = cameras;
          _selectedCamera = selectedCamera;
        });

        final controller = CameraController(
          selectedCamera,
          ResolutionPreset.medium,
          enableAudio: false,
        );
        _camera = controller;
        await controller.initialize();

        if (!mounted || !_inForeground) {
          await _closeCamera();
        }
      } on CameraException catch (error) {
        await _closeCamera();
        debugPrint('카메라 초기화 오류: ${error.code} · ${error.description}');
        if (!mounted) return;

        setState(() {
          _message = switch (error.code) {
            'CameraAccessDenied' ||
            'CameraAccessDeniedWithoutPrompt' ||
            'CameraAccessRestricted' ||
            'permissionDenied' => '기기 또는 브라우저 설정에서 카메라 권한을 확인해 주세요.',
            _ => '카메라를 열지 못했어요. 다시 시도해 주세요.',
          };
        });
      } catch (error) {
        await _closeCamera();
        debugPrint('카메라 초기화 오류: $error');
        if (mounted) {
          setState(() => _message = '카메라를 열지 못했어요.');
        }
      } finally {
        if (mounted) setState(() => _loading = false);
      }
    });
  }

  void _takePhoto() {
    final controller = _camera;
    if (controller == null ||
        !controller.value.isInitialized ||
        _takingPhoto ||
        !_inForeground) {
      return;
    }

    setState(() {
      _takingPhoto = true;
      _message = null;
    });

    _queueCameraWork(() async {
      try {
        if (!mounted || !_inForeground || _camera != controller) return;

        final file = await controller.takePicture();
        final bytes = await file.readAsBytes();
        if (!mounted || !_inForeground) return;

        setState(() => _photo = bytes);
        await _closeCamera();
      } catch (error) {
        debugPrint('사진 촬영 오류: $error');
        if (mounted) {
          setState(() => _message = '사진을 찍지 못했어요. 다시 눌러 주세요.');
        }
      } finally {
        if (mounted) setState(() => _takingPhoto = false);
      }
    });
  }

  Future<void> _closeCamera() async {
    final controller = _camera;
    _camera = null;

    try {
      await controller?.dispose();
    } catch (error) {
      debugPrint('카메라 해제 오류: $error');
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.hidden ||
        state == AppLifecycleState.paused ||
        state == AppLifecycleState.detached) {
      _inForeground = false;
      _queueCameraWork(_closeCamera);
    } else if (state == AppLifecycleState.resumed && !_inForeground) {
      _inForeground = true;
      _queueCameraWork(() async {
        if (mounted && _photo == null && _message == null) {
          _openCamera();
        }
      });
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _queueCameraWork(_closeCamera);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final controller = _camera;
    final photo = _photo;
    final cameraReady = controller != null && controller.value.isInitialized;

    final previewHeight = (MediaQuery.sizeOf(context).height * 0.50).clamp(
      220.0,
      480.0,
    );
    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        leading: BackButton(onPressed: () => Navigator.of(context).pop()),
        backgroundColor: AppColors.background,
        foregroundColor: AppColors.text,
        centerTitle: true,
        title: Text(
          '상태 확인 촬영',
          style: AppText.bodyBold.copyWith(color: AppColors.text),
        ),
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(AppSizes.pagePadding),
          children: [
            Container(
              decoration: BoxDecoration(
                color: AppColors.primarySoft,
                borderRadius: BorderRadius.circular(AppSizes.cardRadius),
              ),
              padding: const EdgeInsets.all(14),
              child: Text(widget.guideText, style: AppText.body),
            ),
            const SizedBox(height: 16),
            if (kIsWeb && photo == null && _cameras.length > 1) ...[
              DropdownButton<CameraDescription>(
                value: _selectedCamera,
                isExpanded: true,
                dropdownColor: AppColors.surface,
                style: AppText.body.copyWith(color: AppColors.text),
                items: [
                  for (final (index, camera) in _cameras.indexed)
                    DropdownMenuItem(
                      value: camera,
                      child: Text(
                        camera.name.isEmpty ? '카메라 ${index + 1}' : camera.name,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                ],
                onChanged: _loading || _takingPhoto
                    ? null
                    : (camera) {
                        if (camera != null && camera != _selectedCamera) {
                          _openCamera(camera);
                        }
                      },
              ),
              const SizedBox(height: 12),
            ],
            if (_loading)
              const Center(child: CircularProgressIndicator())
            else if (photo != null)
              ClipRRect(
                borderRadius: BorderRadius.circular(AppSizes.cardRadius),
                child: Image.memory(
                  photo,
                  height: previewHeight,
                  fit: BoxFit.contain,
                  semanticLabel: '촬영한 조리 상태 사진',
                ),
              )
            else if (cameraReady)
              SizedBox(
                height: previewHeight,
                child: Center(
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(AppSizes.cardRadius),
                    child: CameraPreview(controller),
                  ),
                ),
              ),
            if (_message case final message?) ...[
              const SizedBox(height: 12),
              Text(
                message,
                style: AppText.body.copyWith(color: AppColors.text),
              ),
            ],
            const SizedBox(height: 16),
            if (photo != null && widget.returnPhoto)
              FilledButton(
                onPressed: _takingPhoto
                    ? null
                    : () => Navigator.of(context).pop(photo),
                child: const Text('이 사진으로 확인'),
              ),
            if (photo != null)
              OutlinedButton(
                onPressed: _takingPhoto ? null : _openCamera,
                child: const Text('다시 찍기'),
              )
            else if (!_loading && cameraReady)
              Center(
                child: IconButton.filled(
                  tooltip: _takingPhoto ? '촬영 중…' : '촬영',
                  style: IconButton.styleFrom(
                    minimumSize: const Size.square(72),
                    side: const BorderSide(
                      color: AppColors.primarySoft,
                      width: 5,
                    ),
                  ),
                  onPressed: _takingPhoto ? null : _takePhoto,
                  icon: const Icon(Icons.camera_alt_outlined, size: 32),
                ),
              )
            else if (!_loading && _message != null)
              OutlinedButton(
                onPressed: _openCamera,
                child: const Text('카메라 다시 열기'),
              ),
          ],
        ),
      ),
    );
  }
}
