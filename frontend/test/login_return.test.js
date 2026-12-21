const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const assert = require('node:assert/strict');

const nav = readFileSync(join(__dirname, '../assets/prototype_v7/navigation.js'), 'utf8');
const startup = [
  nav.slice(nav.indexOf('async function run('), nav.indexOf('function handleSafetyVoice')),
  nav.slice(nav.indexOf('function finishLogin('), nav.indexOf('for (const [label, action]')),
  nav.slice(nav.lastIndexOf("show('s00');")),
].join('\n');

function launch(t, returning) {
  t.mock.timers.enable({apis: ['setTimeout']});
  const splash = {style: {}};
  const history = [];
  const response = Promise.withResolvers();
  const ui = {
    location: {search: returning ? '?resumeLogin=1' : ''}, URLSearchParams, setTimeout,
    busy: false, screenRevision: 0, loading: false, history, response,
    show: id => { ui.screenId = id; history.push(id); },
    go: id => ui.show(id),
    $: () => splash, control: (_, handler) => { ui.tap = handler; },
    callFlutter: action => { assert.equal(action, 'resumeLogin'); return response.promise; },
    showRequestLoading: () => {
      ui.loading = true;
      return {remove() { ui.loading = false; }};
    },
    showKitchen() {}, loadKitchen() {}, resumeWakeListening() {},
    activateCookingModes() {}, openSharedVideo() {}, notice(text) { ui.error = text; },
  };
  vm.runInNewContext(startup, ui);
  return ui;
}

for (const consented of [true, false]) {
  test('slow redirect goes directly to ' + (consented ? 'home' : 'consent'), async t => {
    const ui = launch(t, true);
    t.mock.timers.tick(5000);
    ui.tap();
    assert.equal(ui.loading, true);
    assert.deepEqual(ui.history, ['s00']);
    ui.response.resolve({loggedIn: true, consented});
    await new Promise(setImmediate);
    assert.equal(ui.loading, false);
    assert.deepEqual(ui.history, ['s00', consented ? 's03' : 's01']);
  });
}

test('failed return permits another login and keeps the error visible', async t => {
  const ui = launch(t, true);
  ui.response.reject(new Error('다시 시도해 주세요.'));
  await new Promise(setImmediate);
  assert.equal(ui.loading, false);
  assert.equal(ui.busy, false);
  assert.equal(ui.screenId, 'login');
  assert.equal(ui.error, '다시 시도해 주세요.');
});

test('ordinary launch keeps the splash timer', t => {
  const ui = launch(t, false);
  assert.equal(ui.loading, false);
  t.mock.timers.tick(2100);
  assert.deepEqual(ui.history, ['s00', 'login']);
});
