(() => {
  const SpeechRecognition = window.SpeechRecognition ?? window.webkitSpeechRecognition;
  let enabled = false;
  let recognition;
  let closing;
  let restart;
  let commandTimeout;
  let watchdog;
  let tentativeWake = false;
  let paused = false;
  let generation = 0;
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
    clearTimeout(watchdog);
    restart = undefined;
    tentativeWake = false;
    commandTimeout = undefined;
  }

  function pause() {
    paused = true;
    clearTimers();
    return release();
  }

  function release() {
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
    generation++;
    checkingMic = false;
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

  function listenForCommand(tentative = false) {
    clearTimeout(commandTimeout);
    tentativeWake = tentative;
    commandTimeout = setTimeout(() => {
      tentativeWake = false;
      commandTimeout = undefined;
      if (recognition) emit('waiting', '“원쿡!”이라고 다시 말해 주세요.');
    }, 7000);
    if (!tentative) cue();
    emit('listening', '듣고 있어요. 명령을 말해 주세요.');
  }

  // Secondary and provisional matches must never authorize safety confirmation.
  const simpleCommand = /^(?:다음(?:으로)?(?:넘어가(?:자|줘)?)?|이전(?:으로)?|다시(?:듣기|읽어줘)|뭐라고|(?:참고|유튜브|동)?영상(?:닫아|꺼|켜|보여)(?:줘)?)$/u;
  const compact = (text) => text.replace(/[\s.,!?…。，！？]/gu, '');

  function parseResult(result) {
    const words = result[0].transcript.trim();
    const prefix = words.match(wakePrefix) ?? words.match(alternateWakePrefix);
    if (prefix) return {wake: true, command: words.slice(prefix[0].length).trim()};
    if (wakeOnly.test(words)) return {wake: true, command: ''};
    if (!commandTimeout) {
      for (const choice of Array.from(result).slice(1, 3)) {
        const alt = choice.transcript.trim();
        if (wakeOnly.test(alt)) return {wake: true, command: '', secondary: true};
        const match = alt.match(wakePrefix);
        if (!match) continue;
        const command = alt.slice(match[0].length).trim();
        const key = compact(command);
        if (simpleCommand.test(key) && compact(words).endsWith(key)) return {wake: true, command};
      }
    }
    return {wake: false, command: words};
  }

  function canListen() {
    return enabled && !paused && !checkingMic && !document.hidden;
  }

  function reconnect(failed) {
    clearTimeout(watchdog);
    if (!canListen() || restart) return;
    if (failed && ++captureRetries > 2) {
      void stop('호출어 연결이 끊겼어요. 마이크와 네트워크를 확인한 뒤 다시 시도해 주세요.');
      return;
    }
    emit('waiting', '마이크를 다시 연결하고 있어요.');
    void release();
    restart = setTimeout(() => {
      restart = undefined;
      void resume();
    }, failed ? captureRetries * 700 : 350);
  }

  async function resume() {
    const id = generation;
    if (closing) await closing;
    if (id !== generation || !canListen() || recognition || restart) return;
    let active;
    try { active = new SpeechRecognition(); }
    catch { reconnect(true); return; }
    recognition = active;
    active.lang = 'ko-KR';
    active.continuous = !singleUtterance;
    active.interimResults = true;
    active.maxAlternatives = 3;
    let startedAt;
    // Watch missing start/end events without interrupting normal silence.
    const guard = (ms) => {
      clearTimeout(watchdog);
      watchdog = setTimeout(() => {
        if (recognition === active) reconnect(true);
      }, ms);
    };
    guard(8000);
    const markReady = () => {
      if (recognition !== active || startedAt !== undefined) return;
      startedAt = Date.now();
      clearTimeout(watchdog);
      if (commandTimeout) emit('listening', '듣고 있어요. 명령을 말해 주세요.');
      else emit('waiting', '“원쿡!”이라고 말해 주세요.');
    };
    // Some implementations expose only start, others signal audio capture separately.
    if ('onaudiostart' in active) active.onaudiostart = markReady;
    if (!('onaudiostart' in active) || captureRetries > 0) active.onstart = markReady;
    active.onaudioend = () => {
      if (recognition !== active) return;
      if (!commandTimeout) emit('waiting', '음성 인식 결과를 기다리고 있어요.');
      guard(2500);
    };
    active.onresult = async (event) => {
      if (recognition !== active) return;
      markReady();
      captureRetries = 0;
      for (let index = event.resultIndex; index < event.results.length; index++) {
        const result = event.results[index];
        if (!result.length) continue;
        const {wake, command, secondary} = parseResult(result);
        if (!result.isFinal) {
          if (wake && !commandTimeout && wakePrefix.test(result[0].transcript.trim())) {
            listenForCommand(true);
          }
          if (command && (wake || commandTimeout)) emit('transcript', command);
          continue;
        }
        if (wake && !command) {
          listenForCommand(secondary);
          continue;
        }
        if (!command || (!wake && !commandTimeout)) continue;
        if (!wake && tentativeWake && !simpleCommand.test(compact(command))) continue;
        if (wake && (!commandTimeout || tentativeWake)) cue();
        await pause();
        if (enabled && generation === id && !document.hidden) emit('command', command);
        return;
      }
    };
    active.onerror = (event) => {
      if (recognition !== active) return;
      if (event.error === 'no-speech') {
        guard(1500);
        return;
      }
      if (['audio-capture', 'network', 'aborted'].includes(event.error)) {
        if (event.error === 'audio-capture') singleUtterance = true;
        reconnect(true);
        return;
      }
      void stop('호출어를 사용할 수 없어요 (' + event.error + '). 마이크 권한을 확인해 주세요.');
    };
    active.onend = () => {
      if (recognition !== active) return;
      recognition = undefined;
      reconnect(startedAt === undefined || Date.now() - startedAt < 500);
    };
    try { active.start(); }
    catch (error) {
      if (error.name === 'NotAllowedError') void stop('마이크 권한을 확인해 주세요.');
      else reconnect(true);
    }
  }

  window.oneCookWakeControl = async (action, callback) => {
    switch (action) {
      case 'start': {
        emit = callback;
        if (!SpeechRecognition) {
          emit('off', '이 브라우저에서는 호출어를 사용할 수 없어요. 화면의 이전·다음 버튼을 이용해 주세요.');
          return;
        }
        const id = ++generation;
        enabled = true;
        paused = false;
        captureRetries = 0;
        singleUtterance = false;
        checkingMic = true;
        try {
          const stream = await navigator.mediaDevices.getUserMedia({audio: true});
          // Release the test stream before SpeechRecognition opens its own mic.
          stream.getTracks().forEach((track) => track.stop());
        } catch (error) {
          if (!enabled || id !== generation) return;
          const message = error.name === 'NotAllowedError'
            ? '마이크 권한이 필요해요. 사이트 설정에서 마이크를 허용한 뒤 다시 켜 주세요.'
            : error.name === 'NotFoundError'
              ? '기기에서 사용할 수 있는 마이크를 찾지 못했어요.'
              : '마이크를 열지 못했어요. 마이크를 쓰는 다른 앱이나 탭을 닫고 다시 켜 주세요.';
          await stop(message);
          return;
        } finally {
          if (id === generation) checkingMic = false;
        }
        if (!enabled || id !== generation) return;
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
      case 'resume': paused = false; await resume(); break;
      case 'stop': await stop(); break;
    }
  };

  document.addEventListener('visibilitychange', () => {
    if (document.hidden && enabled) void stop('호출어 모드가 꺼졌어요.');
  });
  window.addEventListener('pagehide', () => { void stop(); });
})();
