import 'package:camera/camera.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:onecook/cooking/cooking_photo_page.dart';

void main() {
  const virtual = CameraDescription(
    name: 'Mirametrix Virtual Camera',
    lensDirection: CameraLensDirection.external,
    sensorOrientation: 0,
  );
  const webcam = CameraDescription(
    name: 'USB webcam',
    lensDirection: CameraLensDirection.external,
    sensorOrientation: 0,
  );
  const rear = CameraDescription(
    name: 'Rear camera',
    lensDirection: CameraLensDirection.back,
    sensorOrientation: 0,
  );

  test('웹에서 실제 웹캠과 가상 카메라가 있으면 실제 웹캠을 고른다', () {
    expect(preferredCookingCamera([virtual, webcam], isWeb: true), webcam);
    expect(preferredCookingCamera([virtual], isWeb: true), virtual);
  });

  test('후면 카메라가 있으면 조리 촬영에 우선 사용한다', () {
    expect(preferredCookingCamera([webcam, rear], isWeb: true), rear);
    expect(preferredCookingCamera([webcam, rear], isWeb: false), rear);
  });
}
