(() => {
  const visionPackage = 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.32';
  const modelPath = 'https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task';
  const virtualCamera = /\bvirtual\b/i;
  let generation = 0;
  let stream, preview, frame, recognizer, emit;

  function stop(message) {
    generation++;
    cancelAnimationFrame(frame);
    stream?.getTracks().forEach(track => track.stop());
    stream = undefined;
    if (preview) {
      preview.srcObject = null;
      preview.remove();
      preview = undefined;
    }
    if (message) emit?.('off', message);
  }

  function loadRecognizer() {
    return recognizer ??= (async () => {
      try {
        const {FilesetResolver, GestureRecognizer} = await import(visionPackage + '/vision_bundle.mjs');
        const vision = await FilesetResolver.forVisionTasks(visionPackage + '/wasm');
        return await GestureRecognizer.createFromOptions(vision, {
          baseOptions: {modelAssetPath: modelPath},
          runningMode: 'VIDEO',
          numHands: 2,
          minHandDetectionConfidence: .40,
          minHandPresenceConfidence: .45,
        });
      } catch (error) {
        recognizer = undefined;
        throw error;
      }
    })();
  }

  async function openCamera(deviceId) {
    return navigator.mediaDevices.getUserMedia({
      audio: false,
      video: {
        ...(deviceId ? {deviceId: {exact: deviceId}} : {facingMode: {ideal: 'user'}}),
        width: {ideal: 1280},
        height: {ideal: 720},
      },
    });
  }

  function createGestureGate() {
    let candidate, candidateAt, releasedAt, lastAt, lastAction;
    return (action, now) => {
      if (lastAt !== undefined && now - lastAt > 350) {
        candidate = undefined;
        releasedAt = undefined;
      }
      lastAt = now;
      if (!action) {
        candidate = undefined;
        releasedAt ??= now;
        if (now - releasedAt >= 300) lastAction = undefined;
        return false;
      }
      releasedAt = undefined;
      if (candidate !== action) {
        candidate = action;
        candidateAt = now;
      }
      const holdMs = action === 'playVideo' ? 300 : 450;
      if (action === lastAction || now - candidateAt < holdMs) return false;
      lastAction = action;
      return true;
    };
  }

  function isOpenPalm(points) {
    if (!points || points.length < 21) return false;
    const distance = (left, right) => Math.hypot(left.x - right.x, left.y - right.y);
    const wrist = points[0];
    // Finger extension depends on distances, so handedness and mirroring do not affect it.
    return [5, 9, 13, 17].every((base) => {
      const [root, joint, end, tip] = points.slice(base, base + 4);
      const length = distance(root, joint) + distance(joint, end) + distance(end, tip);
      return length > 0 &&
        distance(root, tip) >= length * .83 &&
        distance(wrist, tip) > distance(wrist, joint) * 1.12;
    });
  }

  function recognizedAction(result) {
    const actions = {Thumb_Up: 'next', Thumb_Down: 'previous', Closed_Fist: 'pauseVideo', Open_Palm: 'playVideo'};
    let best, score = 0;
    for (const [gesture] of result.gestures) {
      if (!gesture) continue;
      const action = actions[gesture.categoryName];
      const threshold = action === 'playVideo' ? .60 : action === 'next' ? .65 : .75;
      if (action && gesture.score >= threshold && gesture.score > score) {
        best = action;
        score = gesture.score;
      }
    }
    if ((!best || best === 'pauseVideo') && result.landmarks.some(isThumbUp)) return 'next';
    return best ?? (result.landmarks.some(isOpenPalm) ? 'playVideo' : null);
  }

  function isThumbUp(points) {
    if (!points || points.length < 21) return false;
    const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y, (a.z ?? 0) - (b.z ?? 0));
    const wrist = points[0];
    const palm = distance(wrist, points[9]);
    const joint = points[2];
    const tip = points[4];
    const rise = joint.y - tip.y;
    if (palm <= 0 || rise < palm * .28 ||
        rise < Math.abs(tip.x - joint.x) * .4 ||
        distance(joint, tip) < palm * .45 ||
        distance(joint, tip) < (distance(joint, points[3]) + distance(points[3], tip)) * .82) return false;

    // Keep an open hand or an index-pointing gesture from moving to the next step.
    return [5, 9, 13, 17].every((base) => {
      const [root, middle, end, fingerTip] = points.slice(base, base + 4);
      const length = distance(root, middle) + distance(middle, end) + distance(end, fingerTip);
      return length > 0 && distance(root, fingerTip) <= length * .79;
    });
  }

  function watchFrames(engine, id) {
    const gestureGate = createGestureGate();
    let lastSample = -Infinity;
    let lastVideoTime = -1;
    function watch(now) {
      if (id !== generation) return;
      try {
        if (now - lastSample >= 100 && preview.readyState >= 2 && preview.currentTime !== lastVideoTime) {
          lastSample = now;
          lastVideoTime = preview.currentTime;
          const action = recognizedAction(engine.recognizeForVideo(preview, now));
          if (gestureGate(action, now)) {
            emit(action, '');
          }
        }
        frame = requestAnimationFrame(watch);
      } catch (error) {
        console.warn('Hand gesture recognition failed', error.name);
        stop('손동작을 인식할 수 없어요. 다음 버튼을 이용해 주세요.');
      }
    }
    frame = requestAnimationFrame(watch);
  }

  async function start(callback) {
    stop();
    emit = callback;
    const id = generation;
    if (!navigator.mediaDevices?.getUserMedia) {
      stop('이 브라우저에서는 카메라를 열 수 없어요.');
      return;
    }
    const engineReady = loadRecognizer().catch(() => null);
    try {
      const opened = await openCamera();
      if (id !== generation) {
        opened.getTracks().forEach(track => track.stop());
        return;
      }
      stream = opened;
      const physical = virtualCamera.test(opened.getVideoTracks()[0].label)
        ? (await navigator.mediaDevices.enumerateDevices()).find(device =>
          device.kind === 'videoinput' && device.deviceId && device.label && !virtualCamera.test(device.label))
        : null;
      if (id !== generation) return;
      if (physical) {
        stream.getTracks().forEach(track => track.stop());
        stream = undefined;
        const replacement = await openCamera(physical.deviceId);
        if (id !== generation) {
          replacement.getTracks().forEach(track => track.stop());
          return;
        }
        stream = replacement;
      }
      const track = stream.getVideoTracks()[0];
      track.addEventListener('ended', () => {
        if (id === generation) stop('카메라 연결이 끊겼어요.');
      });
      preview = document.createElement('video');
      preview.className = 'hand-gesture-preview';
      preview.muted = true;
      preview.playsInline = true;
      preview.setAttribute('aria-label', '손동작 모드 카메라 미리보기');
      preview.srcObject = stream;
      document.body.append(preview);
      await preview.play();
      if (id !== generation) return;
      const engine = await engineReady;
      if (id !== generation) return;
      if (!engine) throw new Error('Gesture recognizer could not load');
      preview.classList.add('is-ready');
      emit('ready', '👍 다음 단계 · 👎 이전 단계');
      watchFrames(engine, id);
    } catch (error) {
      if (id !== generation) return;
      console.warn('Hand gesture mode could not start', error.name);
      stop(error.name === 'NotAllowedError'
        ? '브라우저에서 카메라를 허용해 주세요.'
        : '손동작 모드를 시작할 수 없어요. 카메라와 인터넷 연결을 확인해 주세요.');
    }
  }

  window.oneCookPositionGesturePreview = (x, y, width) => {
    if (!preview) return;
    preview.style.left = x + 'px';
    preview.style.top = y + 'px';
    preview.style.width = width + 'px';
    preview.classList.toggle('is-positioned', width > 0);
  };

  window.oneCookGestureControl = async (action, callback) => {
    if (action === 'stop') stop();
    if (action !== 'start') return;
    if (document.hidden) {
      callback('off', '조리 화면을 열고 손동작 모드를 켜 주세요.');
      return;
    }
    await start(callback);
  };
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) stop('탭을 벗어나 손동작 모드를 껐어요.');
  });
  window.addEventListener('pagehide', () => stop());
})();
