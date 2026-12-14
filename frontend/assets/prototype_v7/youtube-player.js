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

  window.oneCookYouTubePlayer = (iframe, onPosition) => {
    let player, ready = false, disposed = false, hasPlayed = false, timer, lastPosition;
    const reportPosition = () => {
      if (!ready || disposed || !hasPlayed) return;
      const seconds = player.getCurrentTime();
      if (!Number.isFinite(seconds) || seconds <= 0 || seconds === lastPosition) return;
      lastPosition = seconds;
      onPosition(seconds);
    };
    void loadApi().then((youtube) => {
      if (!youtube || disposed) return;
      player = new youtube.Player(iframe, {
        events: {
          onReady: () => { ready = true; },
          onStateChange: ({data}) => {
            clearInterval(timer);
            if (data === 1) hasPlayed = true;
            reportPosition();
            if (data === 1) timer = setInterval(reportPosition, 750);
          },
        },
      });
    });
    return {
      setPlaying(play) {
        if (!ready || disposed) return;
        const state = player.getPlayerState();
        const playing = state === 1 || state === 3;
        if (play && !playing) player.playVideo();
        if (!play && playing) player.pauseVideo();
      },
      destroy() {
        reportPosition();
        disposed = true;
        clearInterval(timer);
        player?.destroy();
      },
    };
  };
})();
