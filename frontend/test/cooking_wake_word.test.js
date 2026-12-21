// Run with node --test test/cooking_wake_word.test.js from frontend.
const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

const script = readFileSync(join(__dirname, '../web/cooking_wake_word.js'), 'utf8');

function browser(t, {auto = true, getUserMedia, audioEvents = false} = {}) {
  t.mock.timers.enable({apis: ['setTimeout', 'Date']});
  const events = [];
  const sessions = [];
  const listeners = {};
  class Recognition {
    constructor() {
      if (audioEvents) this.onaudiostart = null;
    }
    start() {
      sessions.push(this);
      if (auto) this.onstart?.();
    }
    abort() { this.aborted = true; this.onend(); }
  }
  const document = {hidden: false, addEventListener(key, fn) { listeners[key] = fn; }};
  const window = {SpeechRecognition: Recognition, addEventListener: document.addEventListener};
  const navigator = {mediaDevices: {getUserMedia: getUserMedia ?? (async () => ({getTracks: () => []}))}};
  vm.runInNewContext(script, {window, document, navigator, setTimeout, clearTimeout, Date});
  return {
    events, sessions, document, listeners,
    get current() { return sessions.at(-1); },
    get commands() { return events.filter(([type]) => type === 'command').map(([, text]) => text); },
    control(action) { return window.oneCookWakeControl(action, (...args) => events.push(args)); },
    async tick(ms) {
      t.mock.timers.tick(ms);
      await new Promise(setImmediate);
    },
    say(words, isFinal = true) {
      const result = [words].flat().map(transcript => ({transcript}));
      result.isFinal = isFinal;
      return this.current.onresult({resultIndex: 0, results: [result]});
    },
  };
}

test('a corrected wake and a split command dispatch only once', async t => {
  const b = browser(t);
  await b.control('start');
  await b.say('원쿡', false);
  await b.say('다음');
  await b.control('resume');
  await b.say('원쿡');
  await b.say('이전');
  await b.control('resume');
  await b.say('원쿡 다음으로 넘어가자');
  assert.deepEqual(b.commands, ['다음', '이전', '다음으로 넘어가자']);
});

test('use the third candidate only for a matching short command', async t => {
  const b = browser(t);
  await b.control('start');
  await b.say(['다른 말', '원쿡 다음']);
  await b.say(['원 콕 다음', '원 공 다음', '원쿡 다음']);
  assert.deepEqual(b.commands, ['다음']);
});

test('neither interim nor secondary guesses can confirm safety', async t => {
  const b = browser(t);
  await b.control('start');
  await b.say(['원 콕 확인했어', '원쿡 확인했어']);
  await b.say('원쿡', false);
  await b.say('확인했어');
  assert.deepEqual(b.commands, []);
  await b.say('원쿡 확인했어');
  assert.deepEqual(b.commands, ['확인했어']);
});

test('command window expires even when the recognizer restarts', async t => {
  const b = browser(t);
  await b.control('start');
  await b.say('원쿡');
  await b.tick(1000);
  b.current.onend();
  await b.tick(350);
  assert.equal(b.events.at(-1)[0], 'listening');
  await b.tick(6000);
  await b.say('다음');
  assert.deepEqual(b.commands, []);
});

test('wait for capture when available and recover a missing end event', async t => {
  const b = browser(t, {audioEvents: true});
  await b.control('start');
  assert.equal(b.events.length, 0);
  b.current.onaudiostart();
  assert.equal(b.events.at(-1)[0], 'waiting');
  await b.tick(60000);
  assert.equal(b.sessions.length, 1);
  b.current.onaudioend();
  await b.tick(2500);
  await b.tick(700);
  assert.equal(b.sessions.length, 2);
});

test('missing startup is bounded and can be retried manually', async t => {
  const b = browser(t, {auto: false});
  await b.control('start');
  for (const delay of [700, 1400, 0]) {
    await b.tick(8000);
    await b.tick(delay);
  }
  assert.equal(b.sessions.length, 3);
  assert.equal(b.events.at(-1)[0], 'off');
  await b.control('start');
  b.current.onstart();
  assert.equal(b.events.at(-1)[0], 'waiting');
});

test('capture failure falls back, pausing cancels a pending retry', async t => {
  const b = browser(t);
  await b.control('start');
  b.current.onerror({error: 'audio-capture'});
  await b.tick(700);
  assert.equal(b.current.continuous, false);
  b.current.onerror({error: 'network'});
  await b.control('pause');
  await b.tick(5000);
  assert.equal(b.sessions.length, 2);
  await b.control('resume');
  await b.control('resume');
  assert.equal(b.sessions.length, 3);
});

test('an old permission response cannot stop the resumed session', async t => {
  let reject;
  const pending = new Promise((_, fail) => { reject = fail; });
  let first = true;
  const b = browser(t, {getUserMedia() {
    if (first) { first = false; return pending; }
    return {getTracks: () => []};
  }});
  const start = b.control('start');
  await b.control('stop');
  await b.control('start');
  reject({name: 'NotAllowedError'});
  await start;
  await b.say('원쿡 영상 닫아줘');
  assert.deepEqual(b.commands, ['영상 닫아줘']);
});

test('permission refusal does not cause a retry loop', async t => {
  const b = browser(t, {getUserMedia: async () => { throw {name: 'NotAllowedError'}; }});
  await b.control('start');
  await b.tick(30000);
  assert.equal(b.events.at(-1)[0], 'off');
  assert.equal(b.sessions.length, 0);
});

// Exercise the actual cooking screen handlers with a small stand-in for Flutter.
test('ordinary dialog, narration and returning to cooking restore one listener', async t => {
  const b = browser(t);
  const nav = readFileSync(join(__dirname, '../assets/prototype_v7/navigation.js'), 'utf8')
    .replaceAll('\r\n', '\n');
  const dialog = {
    open: false, dataset: {},
    showModal() { this.open = true; },
    addEventListener(_, fn) { this.close = () => { this.open = false; fn(); }; },
  };
  const screen = {
    screenId: 's07', cookingScreen: 's07', session: {active: 'task1', hold: 'none'},
    nativeHost: false, document: b.document, cookingModesSupported: true,
    dialog, busy: false, voicePlaying: false, voiceOverlay: null,
    triedWake: false, triedGesture: false, gestureEnabled: false, wakeEnabled: false,
    $: key => key.startsWith('#') ? {checked: key === '#profile-wake'} : null,
    hideVoiceOverlay() {}, renderWakeStatus() {}, updateGesturePreviewPosition() {},
    stopVoice: async () => {}, openSharedVideo() {}, controlWake: b.control,
  };
  const functions = ['isCookingScreen', 'activateCookingModes', 'showAppDialog',
    'wakeDialogAllowed', 'resumeWakeListening', 'startWakeListening',
    'stopWakeListening', 'syncCookingVisibility'].map(name => {
    const at = nav.indexOf('function ' + name + '(');
    assert.notEqual(at, -1);
    return nav.slice(nav.lastIndexOf('\n', at) + 1, nav.indexOf('\n}', at) + 2);
  });
  const close = nav.indexOf("\ndialog.addEventListener('close', () => {");
  functions.push(nav.slice(close, nav.indexOf('\n});', close) + 4));
  vm.runInNewContext(functions.join('\n'), screen);
  screen.activateCookingModes();
  await b.tick(0);
  screen.showAppDialog();
  assert.equal(b.current.aborted, true);
  dialog.close();
  await b.tick(0);
  assert.equal(b.sessions.length, 2);
  screen.voicePlaying = true;
  await b.control('pause');
  screen.resumeWakeListening();
  assert.equal(b.sessions.length, 2);
  screen.voicePlaying = false;
  screen.resumeWakeListening();
  await b.tick(0);
  assert.equal(b.sessions.length, 3);
  screen.syncCookingVisibility(true);
  assert.equal(b.current.aborted, true);
  screen.syncCookingVisibility(false);
  screen.syncCookingVisibility(false);
  await b.tick(0);
  assert.equal(b.sessions.length, 4);
  dialog.dataset.voiceConfirm = 'next';
  screen.showAppDialog();
  assert.equal(b.current.aborted, undefined);
});
