(() => {
  let api;

  function loadApi() {
    if (window.YT?.Player) return Promise.resolve(window.YT);
    if (api) return api;
    api = new Promise((resolve) => {
      window.onYouTubeIframeAPIReady = () => resolve(window.YT);
      const script = document.createElement('script');
      script.src = 'https://www.youtube.com/iframe_api';
      script.onerror = () => {
        script.remove();
        api = undefined;
        resolve(null);
      };
      document.head.append(script);
    });
    return api;
  }

  // The step scene in the embed URL (`start`/`end`, seconds of the original video). The embed parameters
  // already make the first load start there; the player API keeps the scene after that, because YouTube drops
  // `end` once the video is sought or replayed, and a resumed or user-sought position may leave the scene.
  function sceneOf(iframe) {
    try {
      const params = new URL(iframe.src).searchParams;
      const start = Number.parseInt(params.get('start') ?? '', 10);
      const end = Number.parseInt(params.get('end') ?? '', 10);
      const hasStart = Number.isInteger(start) && start >= 0;
      return {
        start: hasStart ? start : null,
        end: hasStart && Number.isInteger(end) && end > start ? end : null,
      };
    } catch {
      return {start: null, end: null};
    }
  }

  // Seeking lands on the nearest keyframe, so a scene start may be reached up to about a second early.
  const START_TOLERANCE_SEC = 1.5;
  const END_CHECK_MS = 200;

  window.oneCookYouTubePlayer = (iframe, onPosition) => {
    const scene = sceneOf(iframe);
    let player, ready = false, disposed = false, hasPlayed = false, timer, lastPosition, finished = false;
    const now = () => {
      const seconds = player?.getCurrentTime?.();
      return Number.isFinite(seconds) ? seconds : null;
    };
    const reportPosition = () => {
      if (!ready || disposed || !hasPlayed) return;
      const seconds = now();
      if (seconds === null || seconds <= 0 || seconds === lastPosition) return;
      lastPosition = seconds;
      onPosition(seconds);
    };
    const seekToScene = () => {
      if (scene.start === null) return;
      finished = false;
      player.seekTo(scene.start, true);
    };
    // While playing: stop at the scene end, and bring a position outside the scene back to its start
    // (e.g. a replay after the end, which YouTube starts from 0 once `end` was dropped).
    const keepScene = () => {
      if (!ready || disposed || scene.start === null) return;
      const seconds = now();
      if (seconds === null) return;
      if (scene.end !== null && seconds >= scene.end) {
        finished = true;
        player.pauseVideo();
        return;
      }
      if (seconds < scene.start - START_TOLERANCE_SEC) seekToScene();
    };
    void loadApi().then((youtube) => {
      if (!youtube || disposed) return;
      player = new youtube.Player(iframe, {
        events: {
          onReady: () => {
            ready = true;
            // A player that was created before the API took over can sit outside the scene; put it back
            // only now, never before onReady (seekTo is not available yet then).
            const seconds = now();
            if (scene.start !== null && seconds !== null && seconds > 0 &&
                (seconds < scene.start - START_TOLERANCE_SEC || (scene.end !== null && seconds >= scene.end))) {
              seekToScene();
            }
          },
          onStateChange: ({data}) => {
            clearInterval(timer);
            if (data === 1) {
              hasPlayed = true;
              // Play pressed again after the scene ended: replay the scene, not the rest of the video.
              const seconds = now();
              if (finished || (scene.end !== null && seconds !== null && seconds >= scene.end - 0.5)) {
                seekToScene();
              } else {
                keepScene();
              }
            }
            if (data === 0 && scene.end !== null) finished = true;
            reportPosition();
            if (data === 1) {
              timer = setInterval(() => {
                keepScene();
                reportPosition();
              }, scene.end !== null ? END_CHECK_MS : 750);
            }
          },
        },
      });
    });
    const handle = {
      setPlaying(play) {
        if (!ready || disposed) return;
        const state = player.getPlayerState();
        const playing = state === 1 || state === 3;
        if (play && !playing) {
          if (finished) seekToScene();
          player.playVideo();
        }
        if (!play && playing) player.pauseVideo();
      },
      // For checks in a mobile browser emulator: where the player is and which scene it keeps.
      position() {
        return {ready, seconds: ready ? now() : null, start: scene.start, end: scene.end, finished};
      },
      destroy() {
        reportPosition();
        disposed = true;
        clearInterval(timer);
        player?.destroy();
        if (window.oneCookActiveVideo === handle) window.oneCookActiveVideo = undefined;
      },
    };
    window.oneCookActiveVideo = handle;
    return handle;
  };
})();
