(() => {
  const SpeechRecognition = window.SpeechRecognition ?? window.webkitSpeechRecognition;
  let enabled = false;
  let recognition;
  let closing;
  let restart;
  let commandTimeout;
  let interimTimeout;
  let audio;
  let emit;
  let captureRetries = 0;
  let checkingMic = false;
  let singleUtterance = false;
  const wakePrefix = /^(?:원샷\s*)?원\s*쿡(?:아)?(?:[\s.,!?…。，！？]+|(?=다음|확인|이전|다시|(?:참고|유튜브|동)?영상)|$)/u;
  const alternateWakePrefix = /^원\s*[국쿠][\s.,!?…。，！？]+(?=다음|확인|이전|다시)/u;
  const wakeOnly = /^(?:(?:원샷\s*)?원\s*쿡(?:아)?|원\s*[국쿠])[\s.!?,…]*$/u;

  function clearTimers() {
    clearTimeout(restart);
    clearTimeout(commandTimeout);
    clearTimeout(interimTimeout);
    commandTimeout = undefined;
  }

  function pause() {
    clearTimers();
    if (closing) return closing;
    if (!recognition) return Promise.resolve();
    const active = recognition;
    recognition = undefined;
    closing = new Promise((resolve) => {
      const done = () => {
        clearTimeout(timeout);
        resolve();
      };
      const timeout = setTimeout(done, 500);
      active.onend = done;
      active.onresult = null;
      active.onerror = null;
      try { active.abort(); } catch { done(); }
    }).finally(() => { closing = undefined; });
    return closing;
  }

  async function stop(message) {
    enabled = false;
    const currentAudio = audio;
    audio = undefined;
    if (message) emit?.('off', message);
    await pause();
    await currentAudio?.close().catch(() => {});
  }

  function cue() {
    if (audio?.state !== 'running') return;
    const oscillator = audio.createOscillator();
    const gain = audio.createGain();
    const now = audio.currentTime;
    oscillator.frequency.value = 660;
    gain.gain.setValueAtTime(.06, now);
    gain.gain.exponentialRampToValueAtTime(.001, now + .12);
    oscillator.connect(gain).connect(audio.destination);
    oscillator.start(now);
    oscillator.stop(now + .12);
  }

  function listenForCommand() {
    clearTimeout(commandTimeout);
    commandTimeout = setTimeout(() => {
      commandTimeout = undefined;
      emit('waiting', '“원쿡!”이라고 다시 말해 주세요.');
    }, 7000);
    cue();
    emit('listening', '듣고 있어요. 명령을 말해 주세요.');
  }

  async function resume() {
    if (closing) await closing;
    if (!enabled || checkingMic || recognition || document.hidden) return;
    clearTimeout(restart);
    const active = new SpeechRecognition();
    recognition = active;
    active.lang = 'ko-KR';
    // Retry with one utterance per session if continuous capture fails.
    active.continuous = !singleUtterance;
    active.interimResults = true;
    active.maxAlternatives = 3;
    let tentativeWake = false;
    active.onstart = () => {
      if (recognition !== active) return;
      if (commandTimeout) emit('listening', '듣고 있어요. 명령을 말해 주세요.');
      else emit('waiting', '“원쿡!”이라고 말해 주세요.');
    };
    active.onresult = async (event) => {
      captureRetries = 0;
      for (let index = event.resultIndex; index < event.results.length; index++) {
        if (recognition !== active) return;
        const result = event.results[index];
        const words = result[0].transcript.trim();
        const prefix = words.match(wakePrefix) ?? words.match(alternateWakePrefix);
        const wake = prefix || wakeOnly.test(words) || (!commandTimeout &&
          Array.from(result).some((alternative) => wakeOnly.test(alternative.transcript.trim())));
        const command = prefix ? words.slice(prefix[0].length).trim() : wake ? '' : words;
        if (!result.isFinal) {
          if (prefix && !command && !commandTimeout && !tentativeWake) {
            tentativeWake = true;
            emit('listening', '듣고 있어요. 명령을 말해 주세요.');
            interimTimeout = setTimeout(() => {
              tentativeWake = false;
              if (recognition === active) emit('waiting', '“원쿡!”이라고 다시 말해 주세요.');
            }, 7000);
          }
          if (command && (prefix || commandTimeout || tentativeWake)) emit('transcript', command);
          continue;
        }
        const wasTentative = tentativeWake;
        tentativeWake = false;
        clearTimeout(interimTimeout);
        if (wake && !command) {
          listenForCommand();
          continue;
        }
        if (!command || (!wake && !commandTimeout)) {
          if (wasTentative) emit('waiting', '호출어를 인식하지 못했어요. “원쿡!”이라고 다시 말해 주세요.');
          continue;
        }
        if (prefix && !commandTimeout) cue();
        await pause();
        if (enabled) emit('command', command);
        return;
      }
    };
    active.onerror = (event) => {
      if (recognition !== active || event.error === 'no-speech') return;
      if (event.error === 'audio-capture' && captureRetries < 2) {
        singleUtterance = true;
        const delay = ++captureRetries * 700;
        emit('waiting', '마이크를 다시 연결하고 있어요.');
        void pause().then(() => {
          if (enabled && !document.hidden) {
            restart = setTimeout(() => { void resume(); }, delay);
          }
        });
        return;
      }
      if (event.error === 'audio-capture') {
        void stop('마이크 입력을 시작하지 못했어요. 마이크를 쓰는 다른 앱이나 탭을 닫고 다시 시도해 주세요.');
        return;
      }
      void stop(`호출어 모드를 계속 사용할 수 없어요 (${event.error}). 화면의 이전·다음 버튼을 이용해 주세요.`);
    };
    active.onend = () => {
      if (recognition !== active) return;
      recognition = undefined;
      if (enabled && !document.hidden) restart = setTimeout(() => { void resume(); }, 350);
    };
    try { active.start(); }
    catch { void stop('호출어 모드를 시작할 수 없어요. 마이크 권한을 확인해 주세요.'); }
  }

  window.oneCookWakeControl = async (action, callback) => {
    switch (action) {
      case 'start': {
        emit = callback;
        if (!SpeechRecognition) {
          emit('off', '이 브라우저에서는 호출어를 사용할 수 없어요. 화면의 이전·다음 버튼을 이용해 주세요.');
          return;
        }
        enabled = true;
        captureRetries = 0;
        singleUtterance = false;
        checkingMic = true;
        try {
          const stream = await navigator.mediaDevices.getUserMedia({audio: true});
          // Release the test stream before SpeechRecognition opens its own mic.
          stream.getTracks().forEach((track) => track.stop());
        } catch (error) {
          if (!enabled) return;
          const message = error.name === 'NotAllowedError'
            ? '마이크 권한이 필요해요. 사이트 설정에서 마이크를 허용한 뒤 다시 켜 주세요.'
            : error.name === 'NotFoundError'
              ? '기기에서 사용할 수 있는 마이크를 찾지 못했어요.'
              : '마이크를 열지 못했어요. 마이크를 쓰는 다른 앱이나 탭을 닫고 다시 켜 주세요.';
          await stop(message);
          return;
        } finally {
          checkingMic = false;
        }
        if (!enabled) return;
        const AudioContext = window.AudioContext ?? window.webkitAudioContext;
        if (AudioContext && !audio) {
          try {
            audio = new AudioContext();
            void audio.resume().catch(() => {});
          } catch { /* 화면으로 듣기 상태를 표시한다. */ }
        }
        await resume();
        break;
      }
      case 'pause': await pause(); break;
      case 'resume': await resume(); break;
      case 'stop': await stop(); break;
    }
  };

  document.addEventListener('visibilitychange', () => {
    if (document.hidden && enabled) void stop('호출어 모드가 꺼졌어요.');
  });
  window.addEventListener('pagehide', () => { void stop(); });
})();
