const screens = new Map([...document.querySelectorAll('.scrn')].map((node) => [node.id, node]));
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const flash = $('#flash');
const dialog = $('#app-dialog');
let pendingSharedVideo = new URLSearchParams(location.search).get('shared');
let cookingTutorialPending = new URLSearchParams(location.search).get('cookingTutorial') === '1';
let screenId;
let screenRevision = 0;
let noticeTimer;
let busy = false;
let appliances = [];
let kitchenReturn = 'profile';
let kitchenRevision = 0;
let canResumeCooking = false;
let activeSessionState;
let chosenAppliances = new Set();
let photoKind = 'ingredients_photo';
let photoReturn = 's03';
let menuPhoto;
let ingredients = [];
const mainIngredientNames = new Set();
let firstIngredientRecipe;
let uncertain = [];
let selected = [];
let servings = 2;
let spicy = 'normal';
let salt = 'low';
let session;
const cookingScreen = 's07';
const voicePlayingMessage = '음성 안내 중이에요.';
let voicePlaying = false;
let cookingVideoOpen = false;
let voiceRun = 0;
let wakeEnabled = false;
let gestureEnabled = false;
let gestureStopPending;
let gesturePreparationOverlay;
let voiceOverlay;
let historyItems = [];
let referenceGuide;
let preferenceGuide;
const sessionVideos = new Map();
// P0 TASK 2: per picked video (session + recipe), whether its step scenes are still being found.
const videoSceneJobs = new Map();
let cameraScrollPosition;
let cookingModesSupported = !nativeHost;
let triedWake = false;
let triedGesture = false;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function button(text, className, action) {
  const node = el('button', className, text);
  node.type = 'button';
  node.addEventListener('click', action);
  return node;
}

function control(node, action, label) {
  if (!node) throw new Error(`화면에서 버튼을 찾을 수 없어요: ${label ?? screenId}`);
  if (node.tagName !== 'BUTTON') {
    node.tabIndex = 0;
    node.setAttribute('role', 'button');
    if (label) node.setAttribute('aria-label', label);
    node.addEventListener('keydown', (event) => {
      if (event.target !== node || !['Enter', ' '].includes(event.key)) return;
      event.preventDefault();
      action();
    });
  }
  node.addEventListener('click', action);
}

function textButton(id, label) {
  return $$('button', screens.get(id)).find((node) => node.textContent.trim().includes(label));
}

function on(id, label, action) {
  control(textButton(id, label), action);
}

function photoControl(node, source, onPhoto, label = node.textContent.trim()) {
  if (nativeHost) {
    control(node, () => onPhoto({ source }), label);
    return;
  }
  const picker = el('label', `${node.className} photo-control`);
  for (const attr of node.attributes) {
    if (attr.name === 'style') picker.setAttribute(attr.name, attr.value);
  }
  const input = el('input');
  input.type = 'file';
  input.accept = 'image/jpeg,image/png,image/webp';
  input.setAttribute('aria-label', label);
  if (source === 'camera') input.setAttribute('capture', 'environment');
  picker.append(...node.childNodes, input);
  node.replaceWith(picker);
  input.addEventListener('change', async () => {
    const file = input.files[0];
    input.value = '';
    if (!file) return;
    try { await onPhoto({ ...await readWebPhoto(file), source }); }
    catch (error) { notice(error.message); }
  });
}

function notice(message, duration = 3500) {
  clearTimeout(noticeTimer);
  $('#ftxt').textContent = message;
  flash.classList.add('on');
  noticeTimer = setTimeout(() => flash.classList.remove('on'), duration);
}

let requestOverlay;

function show(id) {
  if (!screens.has(id)) return;
  if (id === 's03') firstIngredientRecipe = undefined;
  if (screenId === 's09' && !isCookingScreen(id)) cameraScrollPosition = null;
  if (id === 's03c') $('#s03c .page-head b').textContent = recipeRetryScreen === 's03k' ? '메뉴 추천' : '메뉴 확인';
  if (id !== screenId && isCookingScreen(screenId)) {
    void stopVoice(true).catch(() => {});
  }
  hideVoiceOverlay();
  if (wakeEnabled && !isCookingScreen(id)) void stopWakeListening();
  if (gestureEnabled && !isCookingScreen(id)) void stopGestureMode();
  if (!isCookingScreen(id)) {
    triedWake = false;
    triedGesture = false;
  }
  if (screenId === 's05' && id !== screenId) planLoading?.remove();
  if (screenId === 's09' && id !== screenId) {
    photoLoading?.remove();
    photoLoading = null;
    resetPhotoResult();
  }
  if (dialog.open) dialog.close();
  flash.classList.remove('on');
  screenRevision++;
  screenId = id;
  for (const [key, node] of screens) {
    node.classList.toggle('on', key === id);
    node.inert = key !== id;
  }
  if (requestOverlay) $('.ph', screens.get(id)).append(requestOverlay);
  const content = $('.scr', screens.get(id));
  if (content) {
    const returningToStep = isCookingScreen(id) && cameraScrollPosition && cameraScrollPosition.step === session?.shown;
    content.scrollTop = returningToStep ? cameraScrollPosition.top : 0;
    if (isCookingScreen(id)) cameraScrollPosition = null;
  }
  document.title = `원샷원쿡 · ${screens.get(id).dataset.cap}`;
  updateGesturePreviewPosition();
  queueMicrotask(() => { activateCookingModes(); openSharedVideo(); });
}

const visited = new Set(['s00', 'login']);
function go(id, replace = false) {
  if (screenId === id) return;
  visited.add(id);
  show(id);
  if (replace) location.replace(`#${id}`);
  else location.hash = id;
}

window.addEventListener('hashchange', () => {
  const id = location.hash.slice(1) || 'login';
  if (visited.has(id) && id !== screenId) show(id);
});

function showRequestLoading(message = '불러오는 중이에요') {
  const screen = screens.get(screenId);
  const overlay = el('div', 'request-loading');
  const status = el('div', 'request-loading-status');
  status.setAttribute('role', 'status');
  const spinner = el('span', 'request-loading-spinner');
  spinner.setAttribute('aria-hidden', 'true');
  status.append(spinner, el('span', '', message));
  overlay.append(status);
  $('.ph', screen).append(overlay);
  return overlay;
}

async function run(operation, { loading, failed, onError, showSpinner = !loading } = {}) {
  if (busy) return;
  if (loading) go(loading);
  busy = true;
  const revision = screenRevision;
  const overlay = showSpinner ? showRequestLoading() : null;
  requestOverlay = overlay;
  const hideSpinner = () => {
    overlay?.remove();
    if (requestOverlay === overlay) requestOverlay = null;
  };
  try {
    await operation(() => revision === screenRevision, hideSpinner);
  } catch (error) {
    hideSpinner();
    if (revision === screenRevision) {
      if (failed) go(failed, true);
      if (onError) onError(error);
      else notice(error.message || '다시 시도해 주세요.');
    }
  } finally {
    hideSpinner();
    busy = false;
    resumeWakeListening();
    activateCookingModes();
    openSharedVideo();
  }
}

function handleSafetyVoice(words) {
  if (busy || !wakeEnabled || !dialog.open) return;
  const status = $('.safety-voice-status', dialog);
  if (!status) { resumeWakeListening(); return; }
  delete status.dataset.listening;
  const command = words.normalize('NFKC').replace(/\s+/g, '').replace(/[.!。！]+$/g, '');
  if (/^(?:(?:네|응),?)?(?:직접)?확인(?:했어|했어요|했습니다|완료)?$/.test(command)) {
    dialog.close();
    void sessionAction('next', {safetyConfirmed: true});
    return;
  }
  status.textContent = '확인 후 “원쿡, 확인했어”라고 말해 주세요.';
  resumeWakeListening();
}

function askSafetyConfirmation({kind, instruction}) {
  const text = el('p', 'safety-confirmation-copy', formatSafetyInstruction(
    instruction || '현재 단계의 안전 기준을 직접 확인해 주세요.',
  ));
  if (kind !== 'MEASUREMENT') {
    const voiceStatus = el('p', 'safety-voice-status');
    voiceStatus.setAttribute('role', 'status');
    voiceStatus.textContent = '음성으로 확인 · “원쿡, 확인했어”';
    openDialog('안전 확인', [text, ...(wakeEnabled ? [voiceStatus] : []), button('직접 확인했어요', 'btn', () => {
      dialog.close();
      sessionAction('next', {safetyConfirmed: true});
    })]);
    speakSafetyNotice();
    return;
  }
  const field = (label, max, step) => {
    const input = el('input', 'design-input');
    input.type = 'number';
    input.inputMode = 'decimal';
    input.min = '0';
    input.max = String(max);
    input.step = String(step);
    input.placeholder = label;
    input.setAttribute('aria-label', label);
    return input;
  };
  const temperature = field('중심온도(℃)', 300, 0.5);
  const held = field('그 온도로 유지한 시간(초)', 7200, 1);
  openDialog('중심온도 측정', [text, temperature, held, button('측정값 입력', 'btn', () => {
    const temperatureC = Number(temperature.value);
    const heldSec = Math.round(Number(held.value));
    if (!temperature.value || !held.value || !Number.isFinite(temperatureC) || !Number.isFinite(heldSec)) {
      (temperature.value ? held : temperature).focus();
      return;
    }
    dialog.close();
    sessionAction('next', {measurement: {temperatureC, heldSec}});
  })]);
  speakSafetyNotice();
}

function openDialog(title, children, closeLabel = '취소') {
  const header = el('div', 'hd', title);
  header.id = 'dialog-title';
  dialog.replaceChildren(header, ...children, button(closeLabel, 'btn t', () => dialog.close()));
  if (!dialog.open) showAppDialog();
}

function showCookingTutorial() {
  if (!cookingTutorialPending || dialog.open) return false;
  const heading = el('h2', 'hd cooking-tutorial-title', '음성·손동작으로 조리하기');
  heading.id = 'dialog-title';
  const intro = el('p', 'mu cooking-tutorial-intro', '마이페이지에서 호출어와 손동작 인식을 켤 수 있어요.');
  const modes = [
    ['#i-voice-mode', '음성 모드', '“원쿡!”을 부른 뒤 “다음으로 넘어가자”처럼 말해 주세요.'],
    ['#i-hand-mode', '손동작 모드', '👍 엄지를 올리면 다음 단계, 👎 내리면 이전 설명을 봐요.'],
  ].map(([icon, name, description]) => {
    const row = el('div', 'cooking-tutorial-row');
    const badge = el('span', 'cooking-tutorial-icon');
    badge.innerHTML = `<svg aria-hidden="true"><use href="${icon}"/></svg>`;
    const content = el('div');
    content.append(el('b', '', name), el('p', 'mu', description));
    row.append(badge, content);
    return row;
  });
  const done = button('알겠어요', 'btn', () => dialog.close());
  const revision = screenRevision;
  dialog.replaceChildren(heading, intro, ...modes, done);
  dialog.addEventListener('close', () => {
    if (revision !== screenRevision) return;
    cookingTutorialPending = false;
    void callFlutter('dismiss', {}, undefined, 'oneCookCookingTutorial').catch(() => {});
    if (narrationSetting.checked) void speak();
  }, {once: true});
  showAppDialog();
  done.focus();
  return true;
}

function inputDialog(title, label, value, submit, limit) {
  const input = el('input', 'design-input');
  input.placeholder = label;
  input.setAttribute('aria-label', label);
  input.value = value;
  input.maxLength = limit;
  const apply = () => {
    if (!input.value.trim()) { input.focus(); return; }
    dialog.close();
    submit(input.value.trim());
  };
  input.addEventListener('keydown', (event) => { if (event.key === 'Enter') apply(); });
  openDialog(title, [input, button('확인', 'btn', apply)]);
}

function finishLogin(result, replace = false) {
  session = null;
  ingredients = [];
  selected = [];
  if (result.consented) showKitchen(result);
  go(result.consented ? 's03' : 's01', replace);
  if (result.consented) void loadKitchen();
}

for (const [label, action] of [['Google로 로그인', 'googleLogin'], ['카카오로 로그인', 'kakaoLogin']]) {
  on('login', label, () => run(async (current) => {
    const result = await callFlutter(action);
    if (current()) finishLogin(result);
  }));
}

on('login', '체험 시작하기', () => run(async (current) => {
  const result = await callFlutter('restoreGuest');
  if (!current()) return;
  if (!result.restored) go('s01');
  else {
    showKitchen(result);
    go('s03');
    void loadKitchen();
    openSharedVideo();
  }
}));
on('s01', '동의하고 시작', () => {
  if (!$('#privacy').checked) { notice('개인정보 처리에 동의해 주세요.'); return; }
  run(async (current) => {
    const result = await callFlutter('consent', {
      privacy: true, history: $('#history-consent').checked, testPhoto: $('#photo-consent').checked,
    });
    if (!current()) return;
    showKitchen(result);
    go('s03');
    void loadKitchen();
  });
});

control($('#member-logout'), () => run(async (current) => {
  await callFlutter('logout');
  if (!current()) return;
  session = null;
  ingredients = [];
  selected = [];
  showKitchen({});
  visited.clear();
  visited.add('s00');
  visited.add('login');
  go('login', true);
}));

function showKitchen(result) {
  const name = $('#member-name');
  name.textContent = result.displayName ? result.displayName + '님' : (result.memberLabel ?? '');
  $('#member-profile').hidden = !result.memberLabel;
  appliances = [];
  chosenAppliances.clear();
  kitchenRevision++;
  updateActiveSession(result.activeSessionState);
  renderKitchen();
}

const applianceCode = $('#appliance-model-code');
const applianceModelList = $('#appliance-model-list');
const applianceStatus = $('#appliance-status');

function renderKitchen() {
  $('#registered-appliances').replaceChildren(...appliances.map((item) => {
    const id = item.appliance_id;
    const choice = button(item.display_name, 'btn g', () => {
      if (chosenAppliances.has(id)) chosenAppliances.delete(id);
      else if (chosenAppliances.size < 8) chosenAppliances.add(id);
      else return notice('가전은 최대 8개까지 선택해 주세요.');
      choice.setAttribute('aria-pressed', String(chosenAppliances.has(id)));
      updateKitchenAction();
    });
    choice.append(el('span', 'mu', item.is_demo ? item.model_code + ' · 시연용 · 실물 미연결'
      : item.connection === 'not_connected' ? '기기 미연결' : item.model_code));
    choice.setAttribute('aria-pressed', String(chosenAppliances.has(id)));
    return choice;
  }));
  updateKitchenAction();
}

function updateKitchenAction() {
  $('#s02 .ft .btn').textContent = chosenAppliances.size ? '이 가전으로 계속' : '가전 없이 계속';
}

async function loadKitchen() {
  const revision = ++kitchenRevision;
  applianceStatus.textContent = '등록 가전을 불러오고 있어요.';
  const overlay = screenId === 's02' ? showRequestLoading('가전을 불러오는 중이에요') : null;
  const [registered, models] = await Promise.allSettled([
    callFlutter('userAppliances'), callFlutter('applianceModels'),
  ]).finally(() => overlay?.remove());
  if (revision !== kitchenRevision) return;
  if (registered.status === 'fulfilled') {
    const existing = new Set(appliances.map((item) => item.appliance_id));
    appliances = registered.value.items;
    chosenAppliances = new Set(appliances.filter((item) =>
      !existing.has(item.appliance_id) || chosenAppliances.has(item.appliance_id))
      .slice(0, 8).map((item) => item.appliance_id));
    applianceStatus.textContent = appliances.length ? '' : '등록된 가전이 없어요. 가전 없이도 계속할 수 있어요.';
    renderKitchen();
  } else {
    applianceStatus.textContent = '등록 가전 목록을 불러오지 못했어요. 가전 없이도 계속할 수 있어요.';
  }
  const items = models.status === 'fulfilled' ? models.value.items : [];
  applianceModelList.replaceChildren(new Option('모델 목록에서 고르기', ''),
    ...items.map((item) => new Option(item.display_name + ' · ' + item.model_code, item.model_code)));
  applianceModelList.hidden = !items.length;
}

applianceModelList.addEventListener('change', () => {
  if (applianceModelList.value) applianceCode.value = applianceModelList.value;
});
function registerAppliance() {
  const modelCode = applianceCode.value.trim();
  if (!modelCode) { applianceCode.focus(); return; }
  void run(async (current) => {
    const {item} = await callFlutter('registerAppliance', {modelCode});
    if (!current()) return;
    kitchenRevision++;
    if (!appliances.some((value) => value.appliance_id === item.appliance_id)) appliances.push(item);
    if (chosenAppliances.size < 8) chosenAppliances.add(item.appliance_id);
    applianceCode.value = '';
    applianceStatus.textContent = '가전 모델을 등록했어요.';
    renderKitchen();
  });
}
control($('#appliance-register'), registerAppliance);
applianceCode.addEventListener('keydown', (event) => {
  if (event.key !== 'Enter' || event.isComposing) return;
  event.preventDefault();
  registerAppliance();
});
for (const tab of $$('[data-tab="appliances"]')) control(tab, () => {
  kitchenReturn = screenId;
  go('s02');
  void loadKitchen();
});

control($('#s02 .ft .btn'), () => {
  go(kitchenReturn);
  openSharedVideo();
});
on('s02f', '다시 불러오기', () => { go('s02'); void loadKitchen(); });
on('s02f', 'ThinQ 앱 열기', () => notice('ThinQ 앱을 직접 열어 연결 상태를 확인해 주세요.'));


const resumeButton = button('', 'card resume-cooking', () => {
  if (session?.local && session.state === 'cooking') renderSession(session);
  else offerNewCooking(() => go('s03', true));
});
const resumeIcon = el('span', 'ico');
resumeIcon.innerHTML = '<svg aria-hidden="true"><use href="#i-play"/></svg>';
const resumeArrow = el('span', 'resume-arrow', '›');
resumeArrow.setAttribute('aria-hidden', 'true');
resumeButton.append(resumeIcon, el('b', '', '조리 이어하기'), resumeArrow);
resumeButton.hidden = true;
$('#menu-search').after(resumeButton);

function updateActiveSession(state) {
  activeSessionState = state;
  canResumeCooking = state === 'cooking';
  resumeButton.hidden = !canResumeCooking;
}

function offerNewCooking(proceed) {
  if (!activeSessionState) { proceed(); return; }
  const choices = [];
  if (['cooking', 'ready', 'planning'].includes(activeSessionState)) {
    choices.push(button('이어하기', 'btn', () => { dialog.close(); sessionAction('resume'); }));
  }
  choices.push(button('새로 하기', 'btn g', async () => {
    dialog.close();
    let restarted;
    await run(async (current) => {
      const result = await callFlutter('restartCooking');
      updateActiveSession(result.activeSessionState);
      session = null;
      sessionVideos.clear();
      if (current()) restarted = result;
    });
    if (!restarted) return;
    proceed();
    if (restarted.cancelled) notice('사용 중인 가전은 직접 꺼 주세요.');
  }));
  openDialog('진행 중인 요리가 있어요. 새로 시작하시겠어요?', [
    el('p', 'mu', '새로 하면 진행 중인 조리가 종료돼요.'),
    ...choices,
  ]);
}

function openSharedVideo() {
  if (!pendingSharedVideo || screenId !== 's03' || busy || dialog.open) return;
  const video = pendingSharedVideo;
  pendingSharedVideo = null;
  offerNewCooking(() => askVideo(video));
}

window.oneCookReceiveShare = (video) => {
  if (typeof video !== 'string' || !video) return;
  pendingSharedVideo = video;
  openSharedVideo();
};
dialog.addEventListener('close', () => {
  if (voiceOverlay) raiseVoiceOverlay();
  resumeWakeListening();
  activateCookingModes();
  openSharedVideo();
});

control($('#menu-link'), () => offerNewCooking(() => askVideo('')));
control($('#menu-dish'), () => offerNewCooking(() => photoSources('dish_photo', 's03')));
control($('#menu-ingredients'), () => offerNewCooking(() => photoSources('ingredients_photo', 's03')));
control($('#today-meal'), () => offerNewCooking(todayMeal));
$('#menu-query').addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.isComposing) submitMenu();
});
control($('#menu-search button'), submitMenu);
async function submitMenu() {
  if (busy) return;
  const field = $('#menu-query');
  const value = field.value.trim();
  if (!value) { field.focus(); return; }
  field.blur();
  if (!activeSessionState) {
    let checked = false;
    await run(async (current) => {
      const result = await callFlutter('activeCooking');
      if (!current()) return;
      updateActiveSession(result.activeSessionState);
      checked = true;
    });
    if (!checked || screenId !== 's03') return;
  }
  offerNewCooking(() => {
    if (/^(?:https?:\/\/|www\.|youtu\.be\/|(?:m\.)?youtube\.com\/)/i.test(value)) {
      submitLink(/^https?:/i.test(value) ? value : 'https://' + value);
    } else searchMenu(value);
  });
}
const dockScreens = ['s03', 's03c', 's04', 's05', 's06', 's07', 's11', 'profile', 's12', 's12e'];
for (const id of dockScreens) {
  const dock = el('nav', isCookingScreen(id) ? 'd2-dock d2-cooking-dock' : 'd2-dock');
  dock.setAttribute('aria-label', '주 메뉴');
  const tabs = [
    ['홈', 'home', () => {
      if (screenId === 's03') $('#s03 .scr').scrollTop = 0;
      else go('s03', true);
    }],
    ...(isCookingScreen(id) ? [['상태 확인', 'cam', openDockCamera]] : []),
    ['마이페이지', 'person', () => go('profile')],
  ];
  for (const [label, icon, action] of tabs) {
    const tab = button('', icon === 'cam' ? 'dock-camera' : '', () => {
      if (busy) return;
      if (icon !== 'cam' && isCookingScreen(screenId)) confirmLeaveCooking(action);
      else action();
    });
    tab.innerHTML = `<span class="dock-icon"><svg aria-hidden="true"><use href="#d1-${icon}"/></svg></span><span>${label}</span>`;
    if (icon === 'cam') tab.setAttribute('aria-disabled', 'true');
    if ((id === 's03' && icon === 'home') ||
        ((id === 'profile' || id.startsWith('s12')) && icon === 'person')) {
      tab.setAttribute('aria-current', 'page');
    }
    dock.append(tab);
  }
  $('.ph', screens.get(id)).append(dock);
}

function confirmLeaveCooking(action) {
  openDialog('조리 화면을 나갈까요?', [
    el('p', 'mu', '사용 중인 가전은 직접 확인해 주세요.'),
    button('화면 나가기', 'btn', () => { dialog.close(); action(); }),
  ]);
}

function openDockCamera() {
  if (canCheckCookingPhoto()) openCamera();
  else notice('이 단계에서는 사진으로 상태를 확인할 수 없어요.');
}

control($('#profile-history'), () => openHistory());
control($('#profile-external-recipes'), () => run(async (current) => {
  const {items} = await callFlutter('externalRecipes');
  if (!current()) return;
  renderExternalRecipes(items);
  go('external-recipes', true);
}));

function renderExternalRecipes(items) {
  $('#external-recipes-list').replaceChildren(
    ...(items.length ? items.map((recipe) => {
      const choice = button('', 'card hist history-choice', () => run(async (current) => {
        const detail = await callFlutter('externalRecipe', {recipeId: recipe.recipe_id});
        if (!current()) return;
        renderExternalRecipe(detail, items);
        go('external-recipe', true);
      }));
      choice.append(el('b', '', recipe.title),
        el('span', 'mu', recipe.origin === 'video' ? '영상 레시피' : '웹 레시피'));
      return choice;
    }) : [el('p', 'mu', '보관된 웹·영상 레시피가 없어요.')]),
  );
}

function renderExternalRecipe(recipe, items) {
  const ingredients = el('section', 'card recommendation-ingredients');
  const ingredientList = el('ul', '');
  for (const item of recipe.ingredients) {
    ingredientList.append(el('li', '', [item.name, item.amount_text].filter(Boolean).join(' ')));
  }
  ingredients.append(el('h2', '', '필요한 재료'),
    ingredientList.childElementCount ? ingredientList : el('p', 'mu', '재료 정보가 없어요.'));
  const steps = el('section', 'card recommendation-ingredients');
  const stepList = el('ol', '');
  for (const step of recipe.steps) stepList.append(el('li', '', step));
  steps.append(el('h2', '', '조리 순서'),
    stepList.childElementCount ? stepList : el('p', 'mu', '조리 순서 정보가 없어요.'));

  const remove = button('레시피 삭제', 'btn t', () => {
    if (busy) return;
    openDialog('레시피를 삭제할까요?', [
      el('p', 'mu', '보관함에서 삭제하면 되돌릴 수 없어요.'),
      button('삭제하기', 'btn', () => {
        dialog.close();
        run(async (current) => {
          await callFlutter('deleteExternalRecipe', {recipeId: recipe.recipe_id});
          if (!current()) return;
          renderExternalRecipes(items.filter((item) => item.recipe_id !== recipe.recipe_id));
          $('#external-recipe-detail').replaceChildren();
          go('external-recipes', true);
        });
      }),
    ]);
  });

  const actions = [];
  if (stepList.childElementCount && recipe.recipe_id?.startsWith('ext-')) {
    actions.push(button('이 레시피로 조리하기', 'btn', () => {
      const videoUrl = recipe.origin === 'video' ? recipe.source_url : undefined;
      openReferencePreferences({id: recipe.recipe_id, label: recipe.title}, 'external-recipe', null, videoUrl);
    }));
  }
  $('#external-recipe-detail').replaceChildren(
    el('h1', '', recipe.title), externalSourceCard(recipe), ingredients, steps, ...actions, remove,
  );
}

const cookingModeSettings = [
  ['profile-wake', 'onecook-cooking-wake'],
  ['profile-gesture', 'onecook-cooking-gesture'],
  ['profile-narration', 'onecook-cooking-narration'],
];
const narrationSetting = $('#profile-narration');
window.oneCookApplySettings = (settings) => {
  if (!/^[01]{3}$/.test(settings ?? '')) return;
  cookingModeSettings.forEach(([id], index) => {
    $('#' + id).checked = settings[index] === '1';
  });
  clearDisabledNarration();
  if (isCookingScreen(screenId)) {
    if (!$('#profile-wake').checked && wakeEnabled) {
      triedWake = false;
      void stopWakeListening();
    } else activateCookingModes();
  }
};
for (const [id, key] of cookingModeSettings) {
  const input = $('#' + id);
  if (input !== narrationSetting) input.disabled = !cookingModesSupported;
  try {
    const value = localStorage.getItem(key);
    if (value !== null) input.checked = value === 'on';
  } catch (_) {}
  input.addEventListener('change', () => {
    if (input === narrationSetting) clearDisabledNarration();
    try { localStorage.setItem(key, input.checked ? 'on' : 'off'); } catch (_) {}
    const settings = cookingModeSettings.map(([id]) => $('#' + id).checked ? '1' : '0').join('');
    void callFlutter('save', {settings}, undefined, 'oneCookCookingSettings')
      .catch(() => notice('조리 설정을 저장하지 못했어요.'));
  });
}
window.oneCookApplySettings(new URLSearchParams(location.search).get('cookingSettings'));

function activateCookingModes() {
  if (!cookingModesSupported || !isCookingScreen(screenId) ||
      !session?.active || (session.hold && session.hold !== 'none') ||
      busy || document.hidden) return;
  if (!dialog.open && $('#profile-gesture').checked && !gestureEnabled && !triedGesture) {
    triedGesture = true;
    void startGestureMode();
  }
  if (wakeDialogAllowed() && $('#profile-wake').checked && !wakeEnabled && !triedWake && !voicePlaying) {
    triedWake = true;
    void startWakeListening();
  }
}

// S03-1 progress rows: the first is done, the second is running (spinner).
function analysisSteps(done, active) {
  const [first, second] = $$('#s03i .card .li');
  if (first?.lastChild) first.lastChild.textContent = done;
  if (second?.lastChild) second.lastChild.textContent = active;
}

function askVideo(value) {
  inputDialog('영상 링크', '유튜브·인스타그램 영상 링크', value, submitLink, 2048);
}

function submitLink(link) {
  $('#s03i').classList.add('link-loading');
  setPhoto($('#s03i .pic'), null);
  $('#s03i .hd').textContent = '영상 속 레시피를 찾고 있어요';
  analysisSteps('영상 링크 확인', '영상 속 메뉴·레시피 찾는 중');
  run(async (current) => {
    const result = await callFlutter('videoAnalysis', { value: link });
    // A late video result must never replace a text search or another screen: show it only while its own
    // loading screen is still open.
    if (!current() || screenId !== 's03i') return;
    showVideoAnalysis(result);
  }, { loading: 's03i', failed: 's03' });
}

function showVideoAnalysis(result) {
  recipeRetryScreen = 's03';
  showPhotoRecommendation(recipeSheet, '', false);
  recipeSheet.hidden = false;
  chooseMenuAgain.textContent = '다른 영상 입력';
  const names = [...new Set(result.videoMenus ?? [])];
  const watch = result.videoUrl ? [button('입력한 영상 보기', result.videoRecipe ? 'btn g' : 'btn', () => run(() =>
    callFlutter('playCookingVideo', {url: result.videoUrl, stepLabel: names.join(' · ')}),
  {showSpinner: false}))] : [];
  const notices = result.notice ? [el('p', 'mu', result.notice)] : [];
  if (result.videoRecipe) {
    renderRecipeArtwork({title: result.videoRecipe.title});
    recipeChoices.replaceChildren(...videoRecipeSection(result.videoRecipe, result.videoUrl), ...watch, ...notices);
  } else {
    const list = el('ul', 'ingredient-list');
    list.append(...names.map((name) => el('li', '', name)));
    recipeChoices.replaceChildren(
      el('h1', 'hd', '영상에서 찾은 메뉴'),
      names.length ? list : el('p', 'mu', '영상에서 메뉴를 확인하지 못했어요.'),
      el('p', 'mu', '영상에서 따라 할 레시피를 읽지 못했어요.'),
      ...notices,
      ...watch,
    );
  }
  go('s03c', true);
}

function videoTime(sec) {
  return Number.isInteger(sec) ? `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}` : '';
}

// R04: the recipe read from the shared video (description or the video itself), not the catalog.
// Laid out like an ingredient-photo recommendation: title, ingredients, steps, then one start button.
function videoRecipeSection(recipe, videoUrl) {
  const info = [recipe.origin === 'video_description' ? '영상 설명란 레시피' : '영상 속 레시피'];
  info.push(Number.isInteger(recipe.base_servings) ? `기준 ${recipe.base_servings}인분` : '기준 인분 미확인');
  const title = el('h1', 'hd recommendation-title', recipe.title);
  const details = el('div', 'recommendation-content');
  details.append(el('p', 'mu', info.join(' · ')));
  const ingredients = (recipe.ingredients ?? []).filter((item) => item.name);
  const ingredientCard = el('section', 'card recommendation-ingredients');
  ingredientCard.append(el('h2', '', '필요한 재료'), ingredients.length
    ? ingredientList(ingredients.map((item) => ({name: item.name, amount_text: item.amount_text || '(분량 정보 없음)'})))
    : el('p', 'mu', '재료 정보가 없어요.'));
  details.append(ingredientCard);
  const steps = (recipe.steps ?? []).filter((step) => step.instruction);
  if (steps.length) {
    const stepCard = el('section', 'card recommendation-ingredients video-recipe-steps');
    const list = el('ol', 'plan-preview-steps');
    for (const step of steps) {
      const row = el('li', '', step.instruction);
      const at = videoTime(step.video_start_sec);
      if (at) row.append(el('small', 'mu', ' · 영상 ' + at));
      list.append(row);
    }
    stepCard.append(el('h2', '', `조리 순서 ${steps.length}단계`), list);
    details.append(stepCard);
  }
  details.append(el('p', 'mu', '영상에서 읽은 레시피라 검수 전이에요. 분량과 순서를 영상과 함께 확인해 주세요.'));
  const children = [title, details];
  if (typeof recipe.recipeId === 'string' && recipe.recipeId.startsWith('ext-')) {
    children.push(button('이 레시피로 할게요', 'btn', () =>
      openReferencePreferences({id: recipe.recipeId, label: recipe.title}, 's03c', null, videoUrl)));
  }
  return children;
}

function sameMenu(left, right) {
  return left.recipe_id === right.recipe_id || left.title?.trim() === right.title?.trim();
}

function chooseMeal(recipes) {
  if (new Set(recipes.map((recipe) => recipe.recipe_id)).size !== recipes.length) {
    notice('서로 다른 메뉴의 레시피를 선택해 주세요.');
    return;
  }
  if (recipes.some((recipe) => !recipe.recipe_id || !referenceSteps(recipe).length)) {
    notice('조리 단계가 있는 메뉴를 선택해 주세요.');
    return;
  }
  preferenceGuide = {menuScreen: 's03c'};
  selected = recipes.map((recipe) => ({id: recipe.recipe_id, label: recipe.title}));
  preferences();
}

function searchMenu(name, firstRecipe) {
  run(async (current) => {
    const result = await callFlutter('searchMenu', { query: name });
    if (!current()) return;
    if (!result.items.length) {
      // A sentence that names one menu the catalog lacks gets the same consented web search as a bare name.
      if (result.sentence && result.webSearch && typeof result.menu === 'string' && result.menu.trim()) {
        offerMenuPlan(result.menu.trim());
      } else if (result.message) notice(result.message);
      else if (result.sentence) notice('조건에 맞는 레시피를 찾지 못했어요. 재료나 조건을 바꿔 다시 적어 주세요.');
      else if (firstRecipe) notice('추가할 메뉴를 찾지 못했어요. 메뉴 이름을 바꿔 다시 검색해 주세요.');
      else offerMenuPlan(name);
      return;
    }
    showRecipeChoices(result.items, {textSearch: true, firstRecipe});
    if (result.safetyNotice) notice(result.safetyNotice);
  });
}

function photoSources(kind, from) {
  photoKind = kind;
  photoReturn = from;
  $('#s03rs .sheet > b').textContent = from === 's03' ? '사진 선택' : '새 사진 선택';
  const isDishPhoto = kind === 'dish_photo';
  $('#manual-photo-input').hidden = isDishPhoto;
  textButton('s03r', '사진 없이 재료 직접 입력').hidden = isDishPhoto;
  setPhoto($('#s03rs .pic'), from === 's03' ? null : menuPhoto);
  go('s03rs');
}

function setPhoto(container, src) {
  if (!container) return;
  const hasPhoto = /^data:image\/(jpeg|png|webp);base64,/.test(src ?? '');
  $('.actual-photo', container)?.remove();
  for (const icon of $$(':scope > svg', container)) icon.toggleAttribute('hidden', hasPhoto);
  if (!hasPhoto) return;
  const img = el('img', 'actual-photo');
  img.alt = '선택한 사진';
  img.src = src;
  container.prepend(img);
}

let pickingMenuPhoto = false;
async function reviewMenuPhoto(file) {
  if (screenId !== 's03rs' || busy || dialog.open || pickingMenuPhoto) return;

  const revision = screenRevision;
  if (nativeHost) {
    pickingMenuPhoto = true;
    try {
      const result = await callFlutter('pickMenuPhoto', {source: file.source});
      if (result.cancelled) return;
      if (revision !== screenRevision || dialog.open) {
        await callFlutter('discardMenuPhoto');
        return;
      }
      file = {...file, preview: result.photo, confirmedNativePhoto: true};
    } catch (error) {
      if (revision === screenRevision) notice(error.message);
      return;
    } finally {
      pickingMenuPhoto = false;
    }
  }
  const title = photoKind === 'dish_photo' ? '이 사진으로 메뉴를 찾을까요?' : '이 사진으로 재료를 찾을까요?';
  confirmSelectedPhoto(file.preview, title, '이 사진으로 분석하기',
    () => analyzePhoto(file),
    nativeHost ? () => callFlutter('discardMenuPhoto').catch(() => {}) : null);
}

function confirmSelectedPhoto(src, title, confirmLabel, onConfirm, onCancel) {
  const preview = el('div', 'photo-selection-review');
  setPhoto(preview, src);
  let confirmed = false;
  openDialog(title, [
    preview,
    button(confirmLabel, 'btn', () => {
      confirmed = true;
      dialog.close();
      void onConfirm();
    }),
  ], '다른 사진 고르기');
  if (onCancel) {
    dialog.addEventListener('close', () => {
      if (!confirmed) void onCancel();
    }, {once: true});
  }
}

photoControl(textButton('s03rs', '지금 다시 찍기'), 'camera', reviewMenuPhoto);
photoControl(textButton('s03rs', '앨범에서 고르기'), 'gallery', reviewMenuPhoto);
on('s03rs', '취소', () => go(photoReturn, true));
on('s03i', '다른 사진으로 바꾸기', () => {
  if (busy) { notice('지금 사진을 분석하고 있어요.'); return; }
  photoSources(photoKind, 's03i');
});
on('s03r', '새 사진 선택', () => photoSources(photoKind, 's03r'));
function manualPhotoInput() {
  if (photoKind === 'dish_photo') return;
  ingredients = [];
  resetIngredientSelection();
  uncertain = [];
  renderIngredients();
  go('s03k');
}
on('s03r', '사진 없이 재료 직접 입력', manualPhotoInput);
control($('#manual-photo-input'), manualPhotoInput);

const retakeRows = $$('#s03r .tip .li').map((row) => row.cloneNode(true));
async function analyzePhoto(file) {
  if (busy) return;
  $('#s03i').classList.remove('link-loading');
  menuPhoto = file.preview;
  setPhoto($('#s03i .pic'), menuPhoto);
  $('#s03i .hd').textContent = photoKind === 'dish_photo' ? '사진 속 메뉴를 찾고 있어요' : '사진 속 재료를 찾고 있어요';
  analysisSteps('사진 올리기', photoKind === 'dish_photo' ? '메뉴 찾는 중' : '재료 찾는 중');
  run(async (current) => {
    const result = await callFlutter('photoMenu', {
      kind: photoKind, source: file.source, bytes: file.bytes, name: file.name,
      confirmedNativePhoto: file.confirmedNativePhoto,
    });
    if (!current()) return;
    if (result.cancelled) { go('s03rs', true); return; }
    menuPhoto = result.photo ?? file.preview;
    if (result.retake || (photoKind === 'dish_photo' && !result.recognized)) {
      const retake = result.retake ?? { reason: '사진에서 메뉴를 찾지 못했어요.', guidance: '음식 전체가 보이게 다시 찍어 주세요.' };
      $('#s03r .why b').textContent = retake.title ?? retake.reason;
      $('#s03r .why .mu').textContent = retake.title ? retake.reason : '';
      const lines = retake.tips ?? [retake.guidance];
      $('#s03r .tip').replaceChildren(...lines.filter(Boolean).map((line, index) => {
        const row = retakeRows[index % retakeRows.length].cloneNode(true);
        row.replaceChildren(row.firstElementChild, document.createTextNode(line));
        return row;
      }));
      setPhoto($('#s03r .pic'), menuPhoto);
      go('s03r', true);
    } else if (photoKind === 'ingredients_photo') {
      ingredients = [...new Set(result.ingredients)];
      resetIngredientSelection();
      uncertain = result.uncertain;
      renderIngredients();
      go('s03k', true);
    } else {
      showDishPhotoResults(result.dishGroups);
    }
  }, { loading: 's03i', failed: 's03rs' });
}

const uncertainTemplate = $('#s03k .uns').cloneNode(true);
const uncertainAnchor = document.createComment('uncertain ingredients');
$('#s03k .uns').replaceWith(uncertainAnchor);
function resetIngredientSelection() {
  mainIngredientNames.clear();
}

function renderIngredients() {
  $('#ingredient-star-help').hidden = ingredients.length === 0;
  setPhoto($('#s03k .pic'), menuPhoto);
  $('#s03k .hd').textContent = ingredients.length ? `재료 ${ingredients.length}개를 찾았어요` : '재료를 입력해 주세요';
  $('#s03k .ing').replaceChildren(...ingredients.map((name) => {
    const item = el('div', 'ingredient-row');
    const selected = mainIngredientNames.has(name);
    const star = button(selected ? '★' : '☆', 'ingredient-star', () => {
      if (selected) mainIngredientNames.delete(name);
      else mainIngredientNames.add(name);
      renderIngredients();
      $('#s03k .ingredient-star')[ingredients.indexOf(name)]?.focus();
    });
    star.setAttribute('aria-label', name + ' 메인 재료');
    star.setAttribute('aria-pressed', String(selected));
    const badge = el('span', 'ingredient-main-badge', '메인');
    badge.hidden = !selected;
    const remove = button('✕', 'remove-ingredient', () => {
      ingredients = ingredients.filter((value) => value !== name);
      mainIngredientNames.delete(name);
      renderIngredients();
    });
    remove.setAttribute('aria-label', `${name} 삭제`);
    item.append(star, el("span", "ingredient-label", name), badge, remove);
    return item;
  }));
  $$('#s03k .uns').forEach((row) => row.remove());
  const chips = $$('#s03k .scr > .chip');
  chips[0].hidden = true;
  chips[1].hidden = uncertain.length === 0;
  for (const item of uncertain) {
    const row = uncertainTemplate.cloneNode(true);
    $('b', row).textContent = item.name;
    $('.mu', row).textContent = item.reason;
    const resolve = (include) => {
      if (include && !ingredients.includes(item.name) && ingredients.length < 60) ingredients.push(item.name);
      uncertain = uncertain.filter((value) => value.name !== item.name);
      renderIngredients();
    };
    const [yes, no] = $$('button', row);
    yes.addEventListener('click', () => resolve(true));
    no.addEventListener('click', () => resolve(false));
    uncertainAnchor.before(row);
  }
}

function addIngredient() {
  const input = $('#ingredient-name');
  const value = input.value.trim();
  if (!value) { input.focus(); return; }
  if (ingredients.length >= 60) { notice('재료는 60개까지 입력할 수 있어요.'); return; }
  if (!ingredients.includes(value)) ingredients.push(value);
  uncertain = uncertain.filter((item) => item.name !== value);
  input.value = '';
  renderIngredients();
}
on('s03k', '추가', addIngredient);
$('#ingredient-name').addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.isComposing) addIngredient();
});
on('s03k', '이 재료로 메뉴 추천받기', () => run(async (current) => {
  if ($('#ingredient-name').value.trim()) {
    addIngredient();
    if ($('#ingredient-name').value.trim()) return;
  }
  const mainIngredients = ingredients.filter((name) => mainIngredientNames.has(name));
  const selectionMode = mainIngredients.length ? 'MAIN_SELECTED' : 'ALL_AVAILABLE';
  const result = await callFlutter('recommend', { ingredients, selectionMode, mainIngredients });
  if (!current()) return;
  if (result.items.length && (!firstIngredientRecipe || result.items.some((item) => !sameMenu(item, firstIngredientRecipe)) || result.has_more)) {
    showIngredientRecommendations(result.items, result);
  } else if (firstIngredientRecipe) {
    notice('첫 메뉴와 다른 추천을 찾지 못했어요. 메인 재료를 바꿔 보세요.');
  }
  else notice(result.status === 'REVIEW_REQUIRED' ? '선택한 재료나 필수 조건을 확인할 수 없어요. 재료나 선택을 확인해 주세요.' : '이 재료에 맞는 기준 레시피가 없어요. 재료를 더 입력해 주세요.');
}));

const recipeChoices = $('#recipe-choices');
const chooseMenuAgain = $('#choose-menu-again');
const dishPhotoResults = $('#dish-photo-results');
const ingredientPhotoResults = $('#ingredient-photo-results');
const dishPhotoCandidates = $('#dish-photo-candidates');
const addPhotoDishButton = $('#add-photo-dish');
const cookPhotoDishesButton = $('#cook-photo-dishes');
const recipeSheet = $('#recipe-recommendation');

let dishPhotoGroups = [];
const checkedPhotoDishes = new Set();
let recipeRetryScreen = 's03';
control(chooseMenuAgain, () => go(recipeRetryScreen, true));

function showRecipeChoices(items, {
  videoUrl, replace = false, retryScreen = 's03', dishName, textSearch = false, firstRecipe,
} = {}) {
  if (firstRecipe) items = items.filter((item) => !sameMenu(item, firstRecipe));
  if (!items.length && firstRecipe) {
    notice('첫 메뉴와 다른 레시피를 검색해 주세요.');
    return;
  }
  if (!items.length) {
    if (replace) go(retryScreen, true);
    notice(retryScreen === 's03k'
      ? '이 재료에 맞는 기준 레시피가 없어요. 재료를 더 입력해 주세요.'
      : dishName
        ? `${dishName}(으)로 보여요. 조리 순서가 있는 레시피가 없어요. 다른 메뉴 이름으로 찾아보세요.`
        : '조리 순서가 있는 기준 레시피를 찾지 못했어요. 다른 사진이나 메뉴 이름으로 시도해 주세요.');
    return;
  }
  recipeRetryScreen = retryScreen;
  dishPhotoResults.hidden = true;
  ingredientPhotoResults.hidden = true;
  recipeSheet.hidden = false;
  chooseMenuAgain.textContent = retryScreen === 's03k' ? '재료 수정' : '다시 입력';
  const details = el('div', 'recommendation-content');
  recipeChoices.replaceChildren(
    ...(dishName ? [el('h1', 'hd', `사진 속 메뉴 후보 · ${dishName}`)] : []),
    ...(firstRecipe ? [el('p', 'mu', '첫 번째 메뉴 · ' + firstRecipe.title)] : []),
    ...recommendationContent(items, 'menu-recommendation', details, (recipe) => {
      renderRecipeArtwork(recipe);
      details.replaceChildren(...recipeMatch(recipe));
    }, (recipe) => firstRecipe ? chooseMeal([firstRecipe, recipe]) : selectReferenceRecipe(recipe, 's03c', videoUrl),
    5, textSearch ? {
      confirmLabel: firstRecipe ? '두 메뉴로 조리할게요' : undefined,
      label: firstRecipe ? '다른 메뉴 검색' : '추가할 메뉴가 있나요?',
      action: (recipe) => inputDialog('추가할 메뉴 검색', '메뉴 이름', '',
        (name) => searchMenu(name, firstRecipe ?? recipe), 100),
    } : undefined),
  );
  go('s03c', replace);
}

function moreRecommendationButton(label, action) {
  const control = button(label, 'btn g', action);
  const arrow = el('span', 'disclosure-arrow', '▼');
  arrow.setAttribute('aria-hidden', 'true');
  control.append(arrow);
  return control;
}

function catalogRecipeLabel(recipe) {
  const parts = [recipe.title];
  if (Number.isInteger(recipe.version)) parts.push(`v${recipe.version}`);
  if (Number.isInteger(recipe.base_servings)) parts.push(`기준 ${recipe.base_servings}인분`);
  else if (recipe.base_servings === null) parts.push('기준 인분 미확인');
  if (recipe.source?.scaling_mode === '고정') parts.push('분량 고정');
  return parts.join(' · ');
}

function recommendationContent(items, name, details, showDetails, confirm, initialVisible = 5, additional) {
  let selectedRecipe = items[0];
  showDetails(selectedRecipe);
  const submit = button(additional?.confirmLabel ?? '이 메뉴로 할게요', 'btn', () => confirm(selectedRecipe));
  const actions = [submit];
  if (additional?.action) actions.push(button(additional.label, 'btn g', () => additional.action(selectedRecipe)));
  if (items.length === 1) return [el('h1', 'hd recommendation-title', catalogRecipeLabel(selectedRecipe)), details, ...actions];

  const options = el('fieldset', 'recommendation-options');
  options.setAttribute('aria-label', '추천 메뉴');
  const pageSize = 5;
  let visibleCount = 0;
  const appendOptions = (count = pageSize) => {
    const page = items.slice(visibleCount, visibleCount + count);
    const rows = page.map((recipe, index) => {
      const option = el('label', 'recommendation-option');
      const radio = el('input');
      radio.type = 'radio';
      radio.name = name;
      radio.checked = visibleCount + index === 0;
      radio.addEventListener('change', () => {
        if (!radio.checked) return;
        selectedRecipe = recipe;
        showDetails(recipe);
      });
      const image = dishImage(recipe.title);
      if (image) option.append(illustration(image));
      const label = el('span', 'option-name', recipe.title);
      const info = catalogRecipeLabel(recipe).split(' · ').slice(1);
      if (recipe.missing?.length) info.push('더 필요한 재료 · ' + recipe.missing.join(', '));
      if (info.length) label.append(el('small', '', info.join(' · ')));
      option.append(label, radio);
      return option;
    });
    options.append(...rows);
    visibleCount += rows.length;
    return rows[0];
  };

  appendOptions(Math.max(pageSize, initialVisible));
  if (visibleCount === items.length) return [options, details, ...actions];

  const more = moreRecommendationButton('더보기', () => {
    const firstAdded = appendOptions();
    more.hidden = visibleCount === items.length;
    firstAdded?.querySelector('input').focus();
  });
  return [options, more, details, ...actions];
}

// D-1 editorial photos are illustrations only. IDs, quantities and steps come from the catalog.
function dishImage(name) {
  const key = (name ?? '').replace(/\s/g, '');
  if (/^(?:(?:치킨|소고기|돼지고기)?카레(?:라이스)?|커리라이스)$/.test(key)) return 'curry';
  if (/^(?:바삭한)?(?:치킨|닭고기|닭튀김)?가라아게$/.test(key)) return 'karaage';
  if (/^[자짜]장면$/.test(key)) return 'jjajang';
  if (/^(?:돼지|소)고기감자조림$/.test(key)) return 'stew';
  return null;
}

function illustration(key, alt = '') {
  const image = el('img', 'illustration');
  image.src = 'd1-' + key + '.jpg';
  image.alt = alt;
  return image;
}

function todayMeal() {
  run(async (current) => {
    const menu = [
      {query: '카레라이스', image: 'curry'},
      {query: '가라아게', image: 'karaage'},
    ];
    // Flutter accepts one catalog request at a time.
    const groups = [];
    for (const {query, image} of menu) {
      const {items} = await callFlutter('referenceRecipes', {query});
      if (!current()) return;
      groups.push({name: query, items: items.filter((item) => dishImage(item.title) === image)});
    }
    if (!groups.some((group) => group.items.length)) {
      notice('오늘의 메뉴를 찾지 못했어요. 메뉴 이름으로 검색해 주세요.');
      return;
    }
    showDishPhotoResults(groups, true);
  });
}

function renderRecipeArtwork(recipe) {
  const preview = $('#s03c .pic');
  setPhoto(preview, null);
  $('.illustration', preview)?.remove();
  const key = dishImage(recipe.title);
  preview.hidden = false;
  $('use', preview).setAttribute('href', '#mas');
  $('svg', preview).toggleAttribute('hidden', Boolean(key));
  if (key) preview.append(illustration(key, recipe.title));
}

function showDishPhotoResults(groups, featured = false) {
  recipeRetryScreen = featured ? 's03' : 's03rs';
  dishPhotoResults.classList.toggle('featured', featured);
  $('.hd', dishPhotoResults).textContent = featured ? '이렇게 같이 만들까요?' : '사진 속 메뉴 후보';
  $('#retake-dish-photo').textContent = featured ? '다시 입력' : '다른 사진 선택';
  dishPhotoGroups = groups.map(({name, items}) => ({name, items, recipe: items[0]}));
  checkedPhotoDishes.clear();
  if (dishPhotoGroups.length === 1 && dishPhotoGroups[0].recipe) {
    checkedPhotoDishes.add(dishPhotoGroups[0]);
  }
  if (featured) {
    for (const group of dishPhotoGroups) if (group.recipe) checkedPhotoDishes.add(group);
  }
  showPhotoRecommendation(dishPhotoResults, '업로드한 음식 사진', !featured);
  renderDishPhotoCandidates();
  go('s03c', true);
}

function showPhotoRecommendation(section, alt, usePhoto = true) {
  const preview = $('#s03c .pic');
  $('.illustration', preview)?.remove();
  setPhoto(preview, usePhoto ? menuPhoto : null);
  const uploadedPhoto = $('.actual-photo', preview);
  preview.hidden = !uploadedPhoto;
  if (uploadedPhoto) uploadedPhoto.alt = alt;
  recipeSheet.hidden = true;
  dishPhotoResults.hidden = section !== dishPhotoResults;
  ingredientPhotoResults.hidden = section !== ingredientPhotoResults;
}

function showIngredientRecommendations(items, page = {}) {
  const first = firstIngredientRecipe;
  const candidates = first ? items.filter((item) => !sameMenu(item, first)) : items;
  recipeRetryScreen = 's03k';
  showPhotoRecommendation(ingredientPhotoResults, '업로드한 재료 사진');
  const details = el('div', 'recommendation-content');
  ingredientPhotoResults.replaceChildren(
    ...(first ? [el('p', 'mu', '첫 번째 메뉴 · ' + first.title)] : []),
    ...(candidates.length ? recommendationContent(candidates, 'ingredient-recommendation', details, (recipe) => {
      details.replaceChildren(
        el('p', 'mu', `${recipe.recommendation_status === 'ESTIMATED' ? '역할·필수 여부 추정 · ' : ''}${recipe.fit_tier ?? ''}${recipe.fit_score != null ? ' · 적합도 ' + Math.round(recipe.fit_score) : ''}`),
        ...(typeof recipe.match_reason === 'string' && recipe.match_reason.trim()
          ? [el('p', '', recipe.match_reason.trim())]
          : (recipe.reasons?.length ? [el('p', 'mu', recipe.reasons.join(' · '))] : [])),
        ...(recipe.constraint_check
          ? [el('p', 'mu', `제외·매운맛 조건 확인 필요: ${(recipe.constraint_check.unknown ?? []).map((x) => x.split(':').pop()).join(', ')}`)]
          : []),
        recommendationIngredients(recipe, '사용할 재료', recipe.used, '일치하는 재료가 없어요.'),
        recommendationIngredients(recipe, '부족한 재료', recipe.missing, '부족한 재료가 없어요.'),
        ...(recipe.missing_seasonings?.length
          ? [recommendationIngredients(recipe, '집에 있는지 확인할 기본 양념', recipe.missing_seasonings, '')]
          : []),
      );
    }, (recipe) => first ? chooseMeal([first, recipe]) : selectReferenceRecipe(recipe, 's03c'), page.loaded ?? 5,
    first ? {confirmLabel: '두 메뉴로 조리할게요'} : {
      label: '한 가지 더 만들까요?',
      action: (recipe) => {
        firstIngredientRecipe = recipe;
        resetIngredientSelection();
        renderIngredients();
        go('s03k');
        notice('두 번째 메뉴의 메인 재료를 골라 주세요.');
      },
    }) : [el('p', 'mu', '첫 메뉴와 다른 후보가 아직 없어요.')]),
    ...(page.safety_notice
      ? [el('p', 'mu', `${page.safety_notice} 확인 필요 메뉴: ${(page.allergy_check_candidates ?? []).map((r) => r.menu_name).join(', ')}`)]
      : []),
    button('재료 수정', 'btn t', () => go('s03k', true)),
  );
  if (page.has_more && page.next_cursor) {
    const more = moreRecommendationButton('다음 5개 더 보기', () => run(async (current) => {
      more.disabled = true;
      try {
        const next = await callFlutter('recommendMore', {setId: page.recommendation_set_id, cursor: page.next_cursor});
        if (!current()) return;
        showIngredientRecommendations(items.concat(next.items), {...next, loaded: items.length + next.items.length});
      } finally { more.disabled = false; }
    }));
    ingredientPhotoResults.append(more);
  }
  go('s03c');
}

function recommendationIngredients(recipe, title, names, emptyText) {
  const section = el('section', 'card recommendation-ingredients');
  section.append(el('h2', '', title));
  const key = (name) => name.normalize('NFKC').replace(/\s+/gu, '').toLowerCase();
  const amounts = new Map((recipe.ingredients ?? [])
    .filter((item) => item.name && typeof item.amount_text === 'string' && item.amount_text.trim())
    .map((item) => [key(item.name), item.amount_text.trim()]));
  if (names?.length) {
    section.append(ingredientList(names.map((name) => ({
      name, amount_text: amounts.get(key(name)) ?? '(분량 정보 없음)',
    }))));
  } else {
    section.append(el('p', 'mu', Array.isArray(names) ? emptyText : '재료 정보가 없어요.'));
  }
  return section;
}

function renderDishPhotoCandidates() {
  const cards = dishPhotoGroups.map((group) => {
    const {name, items, recipe} = group;
    const card = el('section', 'card dish-photo-candidate');
    if (!recipe) {
      card.append(el('h2', '', name));
      card.append(el('p', 'mu', '조리 단계가 있는 레시피를 찾지 못했어요.'));
      card.append(button('웹 레시피로 조리 계획 보기', 'btn g', () => menuPlanPreview(name)));
      return card;
    }

    const label = el('label', 'dish-photo-option');
    const checkbox = el('input');
    checkbox.type = 'checkbox';
    checkbox.checked = checkedPhotoDishes.has(group);
    checkbox.disabled = !checkbox.checked && checkedPhotoDishes.size >= 2;
    checkbox.addEventListener('change', () => {
      if (checkbox.checked) checkedPhotoDishes.add(group);
      else checkedPhotoDishes.delete(group);
      updatePhotoDishSelection();
    });
    const image = dishImage(recipe.title);
    if (image) label.append(illustration(image));
    const featured = dishPhotoResults.classList.contains('featured');
    const caption = el('b', '', featured ? recipe.title : name);
    if (featured) {
      const amount = recipe.base_servings;
      if (amount) caption.append(el('small', '', '기준 ' + amount + '인분'));
    }
    label.append(caption, checkbox);
    if (featured) {
      const pick = el('span', 'pick');
      pick.setAttribute('aria-hidden', 'true');
      label.append(pick);
    }
    card.append(label);
    const recipeLabel = catalogRecipeLabel(recipe);
    if (!featured && recipeLabel !== name) card.append(el('p', 'mu', recipeLabel));
    const ingredients = (recipe.ingredients ?? []).filter((item) => item.name);
    if (!featured) card.append(el('b', '', '필요한 재료'),
      ingredients.length ? ingredientList(ingredients) : el('p', 'mu', '등록된 재료 정보가 없어요.'));
    if (!featured) card.append(button('조리 순서 보기', 'btn g', () =>
      showReferenceRecipe(recipe, () => dialog.close(), {canStart: false})));
    if (items.length > 1) {
      card.append(button('다른 레시피 보기', 'btn t', () => {
        openDialog(name, items.map((item) => button(catalogRecipeLabel(item), 'btn g recipe-choice', () => {
          group.recipe = item;
          dialog.close();
          renderDishPhotoCandidates();
        })));
      }));
    }
    return card;
  });
  dishPhotoCandidates.replaceChildren(...cards);
  addPhotoDishButton.hidden = dishPhotoResults.classList.contains('featured') || dishPhotoGroups.filter((group) => group.recipe).length >= 2;
  updatePhotoDishSelection();
}

function updatePhotoDishSelection() {
  const count = checkedPhotoDishes.size;
  cookPhotoDishesButton.disabled = count === 0;
  cookPhotoDishesButton.textContent = dishPhotoResults.classList.contains('featured') ? '맞아요' : count > 1 ? '두 메뉴로 조리할게요' : '선택한 메뉴로 조리할게요';
  for (const checkbox of $$('input[type="checkbox"]', dishPhotoCandidates)) {
    checkbox.disabled = !checkbox.checked && count >= 2;
  }
}

control(addPhotoDishButton, () => inputDialog('사진 속 메뉴 추가', '메뉴 이름', '', (name) => {
  return run(async (current) => {
    const {items} = await callFlutter('referenceRecipes', {query: name});
    if (!current()) return;
    const used = new Set(dishPhotoGroups.map((group) => group.recipe?.recipe_id));
    const candidates = items.filter((item) => !used.has(item.recipe_id));
    if (!candidates.length) {
      notice('추가할 레시피를 찾지 못했어요. 메뉴 이름을 다시 확인해 주세요.');
      return;
    }
    const existing = dishPhotoGroups.find((group) => !group.recipe && group.name === name);
    if (existing) Object.assign(existing, {items: candidates, recipe: candidates[0]});
    else dishPhotoGroups.push({name, items: candidates, recipe: candidates[0]});
    renderDishPhotoCandidates();
  });
}, 100));
control($('#retake-dish-photo'), () => go(recipeRetryScreen, true));
control(cookPhotoDishesButton, () => {
  const recipes = dishPhotoGroups.filter((group) => checkedPhotoDishes.has(group))
    .map((group) => group.recipe);
  if (recipes.length === 1) selectReferenceRecipe(recipes[0], 's03c');
  if (recipes.length === 2) chooseMeal(recipes);
});

function recipeMatch(recipe) {
  if (!Array.isArray(recipe.missing)) return [];
  return [
    ...(recipe.used?.length ? [el('div', 'mu', `사용할 재료 · ${recipe.used.join(', ')}`)] : []),
    el('div', 'mu', recipe.missing.length ? `부족한 재료 · ${recipe.missing.join(', ')}` : '입력한 목록에 필요한 재료가 모두 있어요.'),
  ];
}
function preferences() {
  const cards = $$('#s04 .card');
  $('b', cards[1]).textContent = selected[0].label;
  cards[2].hidden = !selected[1];
  if (selected[1]) {
    $('b', cards[2]).textContent = selected[1].label;
    $('.mu', cards[2]).textContent = '함께 조리 계획에 포함돼요.';
  }
  $('#s04 .chip').textContent = '인원과 입맛을 선택해 주세요.';
  go('s04');
}

function setServings(count) {
  servings = Math.min(4, Math.max(1, count));
  $('#servings').textContent = `${servings}인`;
  $('#less').disabled = servings === 1;
  $('#more').disabled = servings === 4;
}
$('#less').addEventListener('click', () => setServings(servings - 1));
$('#more').addEventListener('click', () => setServings(servings + 1));
$$('#s04 .seg').forEach((segment, group) => {
  const choices = $$('span', segment);
  choices.forEach((choice, index) => control(choice, () => {
    const value = ['low', 'normal', 'high'][index];
    if (group === 0) spicy = value;
    else salt = value;
    choices.forEach((item, offset) => {
      item.classList.toggle('on', index === offset);
      item.setAttribute('aria-pressed', String(index === offset));
    });
  }));
});

const preferenceLabels = {
  spicy: { low: '순하게', normal: '보통', high: '맵게' },
  salt: { low: '싱겁게', normal: '보통', high: '짜게' },
};

function loadingView(title, steps, hint, recheck) {
  const view = el('section', 'loading-view');
  view.setAttribute('aria-busy', 'true');
  const mascot = el('div', 'loading-mascot');
  mascot.innerHTML = '<svg class="mas" viewBox="0 0 120 112" aria-hidden="true"><use href="#mas"/></svg>';
  const heading = el('div', 'hd', title);
  const list = el('ol', 'card loading-steps');
  const rows = steps.map((step) => {
    const row = el('li', 'loading-step');
    const mark = el('span', 'loading-mark');
    mark.setAttribute('aria-hidden', 'true');
    row.append(mark, el('span', '', step), el('small'));
    return row;
  });
  list.append(...rows);
  const status = el('p', 'mu', hint);
  status.setAttribute('role', 'status');
  const actions = el('div', 'loading-actions');
  view.append(mascot, heading, list, status, actions);
  const timer = setTimeout(() => {
    heading.textContent = '생각보다 오래 걸리고 있어요';
    status.textContent = '서버에서 결과를 계속 확인하고 있어요.';
    if (recheck) actions.append(button('다시 확인', 'btn g', async () => {
      try {
        await recheck();
        status.textContent = '결과를 다시 확인하고 있어요.';
      } catch (error) {
        status.textContent = error.message;
      }
    }));
  }, 60000);

  function setStep(index) {
    rows.forEach((row, i) => {
      const state = i < index ? 'done' : i === index ? 'active' : 'waiting';
      row.dataset.state = state;
      row.firstChild.textContent = state === 'done' ? '✓' : '';
      row.lastChild.textContent = {done: '완료', active: '진행 중', waiting: '대기'}[state];
    });
  }
  setStep(0);
  return {
    view,
    setStep,
    remove() {
      clearTimeout(timer);
      view.remove();
    },
    fail(error, retry, back) {
      clearTimeout(timer);
      view.removeAttribute('aria-busy');
      heading.textContent = '아직 결과를 확인하지 못했어요';
      status.textContent = error.message || '잠시 후 다시 확인해 주세요.';
      actions.replaceChildren(
        button('다시 확인', 'btn', retry),
        ...(back ? [button('돌아가기', 'btn t', back)] : []),
      );
    },
  };
}

let planLoading;
function requestPlan(action, payload, summary, from, guide) {
  if (busy) return;
  planLoading?.remove();
  const loading = loadingView('우리 집 주방에 맞게\n레시피를 짜고 있어요',
    ['계획 요청 보내기', '조리 계획 받기'], summary, () => callFlutter('recheck'));
  planLoading = loading;
  $('#s05 .scr').replaceChildren(loading.view);
  run(async (current) => {
    const result = await callFlutter(action, payload, (stage) => {
      if (current() && stage === 'planning') loading.setStep(1);
    });
    if (current()) {
      if (result.activeSessionState) {
        updateActiveSession(result.activeSessionState);
        go(from, true);
        return offerNewCooking(() => requestPlan(action, payload, summary, from, guide));
      }
      if (result.planningPreview) {
        session = {recipes: selected, tasks: [], planningPreview: result.planningPreview};
        const retryWithOriginalServings = (baseServings) =>
          requestPlan(action, {...payload, baseServings}, summary, from, guide);
        referenceGuide = guide;
        renderTimeline(session, retryWithOriginalServings);
        go('s06', true);
        return;
      }
      if (result.sessionId !== session?.sessionId) sessionVideos.clear();
      referenceGuide = guide;
      const videoRecipe = guide?.videoUrl && result.recipes?.find((recipe) => recipe.id === guide.recipeId);
      if (videoRecipe) {
        sessionVideos.set(sessionVideoKey(result, videoRecipe), {title: '공유한 YouTube 영상', url: guide.videoUrl});
        saveSessionVideos(result);
        linkStepVideo(result, videoRecipe.id, {url: guide.videoUrl});
      }
      renderSession(result, true);
    }
  }, {
    loading: 's05',
    onError: (error) => loading.fail(error,
      () => requestPlan(action, payload, summary, from, guide), () => {
        loading.remove();
        go(from, true);
      }),
  });
}
control($('#generate-cooking-plan'), generateSelectedPlan);
function generateSelectedPlan() {
  const plan = {
    recipes: selected.map((item) => item.id),
    appliances: [...chosenAppliances],
    servings,
    spicy,
    salt,
  };
  const summary = [
    plan.servings + '인분',
    '맵기 ' + preferenceLabels.spicy[plan.spicy],
    '짠맛 ' + preferenceLabels.salt[plan.salt],
  ].join(' · ');
  return requestPlan('createDetailedPlan', plan, summary, 's04', preferenceGuide);
}

const originalServingIssues = new Set([
  'BASE_SERVINGS_UNKNOWN', 'BASE_SERVINGS_MISSING', 'BASE_SERVINGS_UNVERIFIED',
  'BASE_SERVINGS_MISMATCH',
]);

function detailedPlanSummary({plan}) {
  const issues = plan.validation_issues ?? [];
  const originalAmounts = issues.some((issue) => originalServingIssues.has(issue.code));
  const messages = [...new Set(issues.map((issue) => originalServingIssues.has(issue.code)
    ? '레시피의 기준 인분을 확인할 수 없어 재료 분량은 원본 기준으로 보여드려요.'
    : issue.reason).filter(Boolean))];
  const servingsLabel = plan.target_servings
    ? originalAmounts ? '요청 ' + plan.target_servings + '인분 · 재료량은 원본 기준' : plan.target_servings + '인분'
    : '';
  // F05: the Korean display name the plan made for a foreign source name ("강력분" for "강력분 Flour(Strong)");
  // the source name stays in plan.ingredients[].source_name. F04: an AI-estimated amount is marked as such.
  const ingredients = (plan.ingredients ?? []).filter((item) => item.display_name || item.name).map((item) => {
    const amount = item.calculable && !item.reference_only && (item.display_text || item.adjusted_quantity != null)
      ? item.display_text || String(item.adjusted_quantity) + (item.unit ?? '')
      : item.amount_text ? item.amount_text + ' (원본)' : '분량 정보 없음';
    return {
      name: item.display_name || item.name,
      amount_text: item.amount_origin === 'estimated' && !amount.includes('(추정)') ? amount + ' (추정)' : amount,
    };
  });
  const steps = (plan.cooking_tasks ?? []).filter((task) => task.instruction);
  const stepsById = new Map(steps.map((task) => [task.task_id, task]));
  const orderedIds = new Set((plan.stages ?? []).flatMap((stage) => stage.task_ids ?? []));
  const orderedSteps = [
    ...[...orderedIds].map((id) => stepsById.get(id)).filter(Boolean),
    ...steps.filter((task) => !orderedIds.has(task.task_id)),
  ];
  const rowsByTask = new Map();
  const heatBasisByTask = new Map();
  const applianceRows = new Set();
  function addApplianceRow(row, taskIds) {
    const knownIds = taskIds.filter((id) => stepsById.has(id));
    if (!knownIds.length) applianceRows.add(row);
    for (const id of knownIds) {
      if (!rowsByTask.has(id)) rowsByTask.set(id, new Set());
      rowsByTask.get(id).add(row);
    }
  }

  for (const item of plan.appliance_settings ?? []) {
    const values = item.final_setting;
    if (!values) continue;
    const taskIds = item.task_ids ?? [];
    const origin = item.candidate_setting?.origin;
    const level = Number.isInteger(values.heat_level) ? values.heat_level : null;
    const levelLabel = origin === 'OFFICIAL_RANGE_START' ? '권장 시작 '
      : origin === 'USER_SELECTED' ? '선택한 화력 ' : '화력 ';
    const row = [
      level === null ? null : levelLabel + level + '단',
      values.temperature_c == null ? null : values.temperature_c + '℃',
      values.duration_sec == null ? null : values.duration_sec + '초',
    ].filter(Boolean);
    if (row.length) addApplianceRow([item.model_code, ...row].filter(Boolean).join(' · '), taskIds);
    if (level !== null && origin === 'OFFICIAL_RANGE_START') {
      for (const id of taskIds) {
        heatBasisByTask.set(id, ['권장 시작값은 서비스가 참고 범위의 가장 낮은 단수로 제안해요.']);
      }
    }
  }
  for (const analysis of plan.recipe_analysis ?? []) {
    for (const [taskId, item] of Object.entries(analysis.appliance_guidance?.tasks ?? {})) {
      const temperature = item.temperature?.status === 'VALIDATED' ? item.temperature.value_c : null;
      const heat = item.heat?.status === 'VALIDATED' ? item.heat.source_level : null;
      const duration = item.time?.status === 'VALIDATED' ? item.time.duration_sec : null;
      const id = item.task_id ?? taskId;
      const heatGuide = item.heat;
      if (heatGuide?.status === 'AI_SUGGESTED') {
        for (const phase of heatGuide.phases ?? []) {
          if (phase.level === 'TURBO') {
            const conditions = (phase.conditions ?? []).filter((condition) => typeof condition === 'string');
            addApplianceRow(['센 불(터보)', ...conditions].join(' · '), [id]);
          } else if (phase.level_min != null && phase.level_max != null) {
            const basis = phase.origin === 'APPROVED_SIMILAR_RULE' ? '유사 조리 참고 범위' : '제조사 참고 범위';
            addApplianceRow(basis + ' ' + phase.level_min + '~' + phase.level_max + '단', [id]);
          }
        }
      } else if (heatGuide?.status === 'MANUAL_GUIDANCE') {
        const words = (heatGuide.source_heat_words ?? []).filter((word) => typeof word === 'string' && word.trim());
        const original = words.length ? '레시피 불 세기 · ' + words.join(' / ') + ' · ' : '레시피의 불 세기를 참고해 ';
        addApplianceRow(original + '직접 조절해 주세요.', [id]);
      }
      const heatBasis = [...(heatBasisByTask.get(id) ?? [])];
      if (heatGuide?.status === 'AI_SUGGESTED' &&
          heatGuide.phases?.some((phase) => phase.origin === 'APPROVED_SIMILAR_RULE')) {
        heatBasis.push('개발팀이 승인한 유사 조리 규칙으로 제조사 가이드의 참고 범위를 연결했어요.');
      }
      if (typeof heatGuide?.basis?.excerpt === 'string' && heatGuide.basis.excerpt.trim()) {
        heatBasis.push('제조사 사용 설명서 · ' + heatGuide.basis.excerpt.trim());
      }
      if (heatBasis.length) heatBasisByTask.set(id, heatBasis);
      const values = [heat == null ? null : '화력 ' + heat + '단',
        temperature == null ? null : temperature + '℃',
        duration == null ? null : duration + '초',
      ].filter(Boolean);
      if (values.length) {
        addApplianceRow([item.model_code, ...values].filter(Boolean).join(' · '), [item.task_id ?? taskId]);
      }

    }
  }
  return {messages, servingsLabel, ingredients, orderedSteps, rowsByTask, heatBasisByTask, applianceRows};
}

function applianceGuideEvidence(lines) {
  if (!lines?.length) return null;
  const evidence = el('details', 'appliance-guide-basis');
  evidence.append(el('summary', '', '제안 근거'), ...lines.map((line) => el('p', '', line)));
  return evidence;
}

const editPlanButton = textButton('s06', '취향 수정');
control(editPlanButton, () => {
  if (session?.local) {
    go('s03c', true);
    return;
  }
  if (session?.reference && !referenceGuide) {
    go('s03');
    return;
  }
  preferenceGuide = (session?.reference || session?.detailedPlan || session?.planningPreview) ? referenceGuide : null;
  preferences();
});
const planStartButton = textButton('s06', '조리 시작');
control(planStartButton, startFromPlan);

function isConnectionTestPlan(data) {
  return Boolean(data?.tasks.length) && data.tasks.every(
    (task) => task.label.trim() === '연결 테스트용 확인 단계',
  );
}

const checkedTools = new Set();
const planToolsButton = button('', 'screen-back plan-tools-button', openPlanTools);
planToolsButton.setAttribute('aria-label', '조리 도구 체크리스트 열기');
planToolsButton.title = '조리 도구 체크리스트';
planToolsButton.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 3v5a3 3 0 0 0 6 0V3M7 3v18M19 21V3c-3 2-4 5-4 9h4"/></svg>';
planToolsButton.hidden = true;

function openPlanTools() {
  const tools = planTools(session);
  if (!tools.length || dialog.open) return;
  const header = el('div', 'tool-checklist-header');
  const title = el('h2', '', '도구를 먼저 꺼내 둘까요?');
  title.id = 'dialog-title';
  const close = button('×', 'screen-back tool-checklist-close', () => dialog.close());
  close.setAttribute('aria-label', '체크리스트 닫기');
  header.append(title, close);

  const list = el('div', 'tool-checks');
  const progress = el('span', 'chip ok');
  const updateProgress = () => {
    progress.textContent = `${tools.filter((tool) => checkedTools.has(tool.name)).length} / ${tools.length} 준비`;
  };
  for (const tool of tools) {
    const row = el('label', 'tool-check');
    const check = el('input');
    check.type = 'checkbox';
    check.checked = checkedTools.has(tool.name);
    check.addEventListener('change', () => {
      if (check.checked) checkedTools.add(tool.name);
      else checkedTools.delete(tool.name);
      updateProgress();
    });
    const description = el('span', 'tool-name', tool.name);
    if (tool.amount_text) description.append(el('small', '', tool.amount_text));
    row.append(check, description);
    list.append(row);
  }
  updateProgress();
  dialog.replaceChildren(
    header,
    el('p', 'mu', '조리에 필요한 도구예요. 챙긴 도구를 표시해 두면 편해요.'),
    progress,
    list,
    button('닫기', 'btn g', () => dialog.close()),
  );
  showAppDialog();
  close.focus();
}

function startFromPlan() {
  if (session?.planningPreview) return;
  if (session?.reference || !isConnectionTestPlan(session)) return sessionAction('start');
  const recipes = session.recipes;
  const openRecipe = (recipe) => referenceRecipes(recipe.label);
  if (recipes.length === 1) return openRecipe(recipes[0]);
  openDialog('따라 할 메뉴를 선택해 주세요', recipes.map((recipe) =>
    button(recipe.label, 'btn g', () => openRecipe(recipe))));
}

function groupTasks(data) {
  return data.recipes.map((recipe) => ({
    ...recipe,
    tasks: data.tasks.filter((task) => task.recipeId === recipe.id || data.recipes.length === 1),
  }));
}

function meter(value, total) {
  const bar = el('div', 'bar');
  const fill = el('i');
  fill.style.width = `${total ? Math.round(value / total * 100) : 0}%`;
  bar.append(fill);
  return bar;
}

function ingredientList(ingredients) {
  const list = el('ul', 'ingredient-list');
  list.setAttribute('aria-label', '필요한 재료');
  list.setAttribute('role', 'list');
  list.append(...ingredients.map((item) =>
    ingredientLine(item)));
  function ingredientLine(item) {
    const row = el('li');
    row.append(el('span', '', item.name));
    if (item.amount_text) row.append(el('span', 'amount', item.amount_text));
    return row;
  }
  return list;
}

function planTools(data) {
  const plan = (data.planningPreview ?? data.detailedPlan)?.plan;
  return (plan?.required_tools ?? []).filter((tool) => tool.name).map((tool) => ({
    name: tool.name, amount_text: tool.quantity ? tool.quantity + '개' : '',
    taskIds: tool.used_by ?? [],
  }));
}

function renderTimeline(data, retryWithOriginalServings) {
  checkedTools.clear();
  const reference = data.reference;
  $('#plan-videos')?.remove();
  $('#plan-start-notice')?.remove();
  const timelineCard = $('#plan-timeline');
  const stepsCard = $('#plan-steps');
  const ingredientsCard = $('#plan-ingredients');
  const title = data.recipes.map((recipe) => recipe.label).join(' · ');
  const heading = $('#s06 .hd');
  heading.textContent = title;
  $('#plan-summary')?.remove();
  $('.external-recipe-sources', screens.get('s06'))?.remove();
  if (data.externalSources?.length) {
    const sources = el('div', 'flow-list external-recipe-sources');
    sources.append(...data.externalSources.map(externalSourceCard));
    heading.after(sources);
  }
  const result = data.planningPreview ?? data.detailedPlan;
  const details = result ? detailedPlanSummary(result) : null;
  const summaryText = data.local ? '두 메뉴를 차례대로 만들어요.' : details?.servingsLabel;
  if (summaryText) {
    const description = el('p', 'mu', summaryText);
    description.id = 'plan-summary';
    heading.after(description);
  }
  planToolsButton.hidden = !planTools(data).length;
  planStartButton.disabled = Boolean(data.planningPreview);
  if (data.planningPreview) {
    const noticeCard = el('div', 'card');
    noticeCard.id = 'plan-start-notice';
    noticeCard.append(el('b', '', '현재 계획은 조리를 시작할 수 없어요'),
      ...details.messages.map((message) => el('p', 'mu', message)));
    if (retryWithOriginalServings && (result.plan.recipes ?? []).length === 1 &&
        (result.plan.validation_issues ?? []).some((issue) => issue.code === 'BASE_SERVINGS_UNKNOWN')) {
      noticeCard.append(button('원본 인분을 알고 있어요', 'btn g', () => {
        const choices = el('div', 'measure-choices');
        choices.append(...[1, 2, 3, 4, 6].map((count) => button(count + '인분', 'btn g', () => {
          dialog.close();
          retryWithOriginalServings(count);
        })));
        openDialog('원본 레시피는 몇 인분인가요?', [
          el('p', 'mu', '레시피 원문에 표시된 인분을 골라 주세요. 그 기준으로 분량을 다시 계산해요.'),
          choices,
        ]);
      }));
    }
    heading.after(noticeCard);
    data = {...data, tasks: details.orderedSteps.map((task) => ({
      id: task.task_id, label: task.instruction, recipeId: task.recipe_id,
      title: task.title, ingredients: task.ingredients,
    }))};
  }
  const connectionTest = !reference && isConnectionTestPlan(data);
  planStartButton.textContent = connectionTest ? '메뉴 다시 선택' : '조리 시작';
  editPlanButton.textContent = reference && !referenceGuide ? '메뉴 다시 선택' : '취향 수정';
  editPlanButton.hidden = connectionTest && data.state === 'cooking';
  if (connectionTest) {
    timelineCard.replaceChildren(el('p', 'mu', '메뉴를 다시 선택하면 맞춤 조리 계획을 만들 수 있어요.'));
    stepsCard.hidden = true;
    ingredientsCard.hidden = true;
    return;
  }
  const summary = el('div', 'timeline-summary');
  summary.append(el('b', '', '한 끼 타임라인'), el('span', 'chip ok', '전체 ' + data.tasks.length + '단계'));
  const axis = el('div', 'axis');
  axis.append(el('span', '', '시작'), el('span', '', '완성'));
  // Use the real step order. A step is not a duration estimate.
  timelineCard.replaceChildren(summary, ...groupTasks(data).map((recipe) => {
    const lane = el('div', 'lane', recipe.label);
    const track = el('div', 'trk');
    const members = new Set(recipe.tasks);
    for (const task of data.tasks) track.append(el('i', members.has(task) ? 'filled' : ''));
    lane.append(el('span', 'mu', recipe.tasks.length + '단계'), track);
    return lane;
  }), axis);
  stepsCard.hidden = !data.tasks.length;
  stepsCard.open = false;
  $('#plan-step-list').replaceChildren(...data.tasks.map((task, index) => {
    const row = el('div', 'li');
    const instruction = el('div', 'step-copy');
    if (task.title) instruction.append(el('b', '', task.title));
    const text = task.title ? cookingStepDetail(task) : task.label;
    if (text) instruction.append(el('div', task.title ? 'mu' : '', text));
    if (task.ingredients?.length) instruction.append(ingredientList(task.ingredients));
    for (const guidance of details?.rowsByTask.get(task.id) ?? []) {
      instruction.append(el('div', 'mu', guidance));
    }
    const evidence = applianceGuideEvidence(details?.heatBasisByTask.get(task.id));
    if (evidence) instruction.append(evidence);
    const artwork = stepArtwork(task);
    row.append(artwork ? illustration(artwork[1]) : el('span', 'ck off', String(index + 1)), instruction);
    return row;
  }));
  if (data.local) {
    ingredientsCard.hidden = false;
    ingredientsCard.replaceChildren(...data.recipes.map((recipe) => {
      const row = el('section', 'plan-ingredients');
      row.append(el('b', '', recipe.label), ingredientList(recipe.ingredients));
      return row;
    }));
  } else if (details) {
    ingredientsCard.hidden = !details.ingredients.length && !details.applianceRows.size;
    ingredientsCard.replaceChildren(
      ...(details.ingredients.length ? [el('b', '', '필요한 재료'), ingredientList(details.ingredients)] : []),
      ...[...details.applianceRows].map((row) => el('p', 'mu', row)),
    );
  } else if (reference) {
    const guide = matchingReferenceGuide(data, data.recipes[0]);
    const ingredients = (guide?.recipe?.ingredients ?? []).filter((item) => item.name);
    ingredientsCard.hidden = !ingredients.length;
    ingredientsCard.replaceChildren();
    if (ingredients.length) {
      const contents = el('div', 'plan-ingredients');
      contents.append(el('b', '', '필요한 재료'), ingredientList(ingredients));
      ingredientsCard.append(contents);
    }
  } else {
    ingredientsCard.hidden = false;
    ingredientsCard.replaceChildren(...data.recipes.map((recipe) =>
      button(`${recipe.label} 기준 레시피 보기`, 'btn t', () => referenceRecipes(recipe.label))));
  }
  renderPlanVideos(data, matchingReferenceGuide(data, data.recipes[0]));
}

function referenceRecipes(query) {
  if (dialog.open) dialog.close();
  run(async (current) => {
    const {items} = await callFlutter('referenceRecipes', {query});
    if (!current()) return;
    showReferenceChoices(`${query} 기준 레시피`, items);
  });
}

function showReferenceChoices(title, items) {
  const back = () => showReferenceChoices(title, items);
  openDialog(title, items.length
    ? items.map((recipe) => button(catalogRecipeLabel(recipe), 'btn g', () => showReferenceRecipe(recipe, back)))
    : [el('div', 'mu', '검색된 기준 레시피가 없어요.')]);
}

function offerMenuPlan(name) {
  openDialog(`${name} · 등록되지 않은 메뉴`, [
    el('div', 'mu', '등록된 기준 레시피가 없어요. 웹에서 레시피를 찾아 조리 계획을 미리 볼 수 있어요.'),
    button('웹 레시피로 조리 계획 보기', 'btn', () => menuPlanPreview(name)),
  ]);
}

const planStatusLabels = {
  READY: '조리 계획 준비됨', LIMITED: '일부 정보 부족 · 참고용', BLOCKED: '조리 계획을 만들 수 없음',
};

function menuPlanPreview(name) {
  openDialog('웹에서 레시피를 찾을까요?', [
    el('p', 'mu', '동의하면 입력한 메뉴 이름을 웹 검색에 사용하고, 찾은 레시피와 출처로 조리 계획을 미리 보여드려요.'),
    button('동의하고 웹에서 찾기', 'btn', () => {
      dialog.close();
      run(async (current) => {
        const preview = await callFlutter('menuPlanPreview', {menu: name, servings, allowExternal: true});
        if (current()) showMenuPlanPreview(preview);
      });
    }),
  ]);
}

function externalSourceCard(source) {
  const card = el('section', 'card external-recipe-source');
  const video = source.origin === 'video';
  card.append(el('b', '', video ? '영상 레시피 출처' : '웹 레시피 출처'));
  const url = source.source_url ?? source.url;
  try {
    const parsed = new URL(url);
    if (['https:', 'http:'].includes(parsed.protocol) && !parsed.username && !parsed.password) {
      const link = el('a', 'mu', source.source_title || source.page_title || parsed.href);
      link.href = parsed.href;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      card.append(link, el('small', '', parsed.href));
    }
  } catch {}
  const retrieved = new Date(source.retrieved_at ?? '');
  if (!Number.isNaN(retrieved.getTime())) {
    card.append(el('small', '', (video ? '분석 시각 · ' : '수집 시각 · ') + retrieved.toLocaleString('ko-KR')));
  }
  return card;
}

function showMenuPlanPreview(preview) {
  const children = [];
  const external = preview.external_source;
  const recipeId = preview.origin === 'external'
    ? (typeof preview.external_recipe_id === 'string' && preview.external_recipe_id.startsWith('ext-')
      ? preview.external_recipe_id : null)
    : preview.origin === 'db' && typeof preview.recipe_id === 'string' && preview.recipe_id.trim()
      ? preview.recipe_id : null;
  if (!preview.plan_status && !external && !recipeId) {
    const issues = new Set(preview.source_issues ?? []);
    const unavailable = preview.source_status === 'UNAVAILABLE';
    const incomplete = issues.has('BODY_INCOMPLETE') || preview.source_status === 'INSUFFICIENT';
    const failureMessages = {
      NO_SEARCH_RESULTS: '웹 검색 결과가 없었어요. 메뉴 이름을 바꿔 다시 검색해 주세요.',
      NO_MATCHING_RESULTS: '검색 결과에 입력한 메뉴와 같은 레시피가 없었어요.',
      API_FAILED: '지금은 웹 검색을 할 수 없어요. 잠시 후 다시 시도해 주세요.',
      EXTRACT_FAILED: '레시피 페이지를 찾았지만 본문을 읽지 못했어요. 잠시 후 다시 시도해 주세요.',
      VERIFICATION_REJECTED: '웹에서 후보를 찾았지만 같은 메뉴의 재료와 조리 순서를 원문에서 확인하지 못했어요.',
      INVALID_MENU: '메뉴 이름만 적어 주세요.',
    };
    const message = issues.has('URL_DNS_FAILED')
      ? '검색 결과의 일부 페이지에 연결하지 못했어요. 레시피 본문을 확인할 수 없었어요.'
      : failureMessages[preview.source_failure]
      ?? (unavailable ? '지금은 웹 검색 결과를 확인하기 어려워요. 잠시 후 다시 시도해 주세요.'
      : incomplete ? '웹에서 후보를 찾았지만 재료와 조리 순서를 충분히 확인하지 못했어요.'
      : '입력한 메뉴와 일치하는 레시피를 찾지 못했어요.');
    children.push(el('p', 'mu', message));
    const similar = (preview.db_partial_titles ?? []).map((item) => item.title).filter(Boolean);
    if (similar.length) children.push(el('div', 'mu', `비슷한 등록 메뉴 · ${similar.join(', ')}`));
    if (unavailable || issues.has('URL_DNS_FAILED') || ['API_FAILED', 'EXTRACT_FAILED'].includes(preview.source_failure)) {
      children.push(button('다시 검색', 'btn g', () => menuPlanPreview(preview.menu)));
    }
    children.push(button('메뉴 이름 바꾸기', 'btn g', () =>
      inputDialog('메뉴 이름 바꾸기', '검색할 메뉴 이름', preview.menu, menuPlanPreview, 60)));
    openDialog(preview.menu, children, '닫기');
    return;
  }
  const body = el('div', 'recipe-preview-body');
  const actions = el('div', 'recipe-preview-actions');
  children.push(el('span', 'chip', planStatusLabels[preview.plan_status] ?? '레시피 원문 확인'));
  children.push(el('div', 'mu', external
    ? '웹 레시피 · 검수 전 자료예요. 분량과 순서를 직접 확인해 주세요.'
    : '등록된 기준 레시피로 만든 계획이에요.'));
  if (external) children.push(externalSourceCard(external));
  for (const issue of preview.issues ?? []) children.push(el('div', 'mu', `· ${issue.reason || issue.code}`));
  const ingredients = (preview.ingredients ?? []).filter((item) => item.name);
  if (ingredients.length) {
    children.push(recipePreviewDisclosure('재료 분량', ingredientList(
      ingredients.map(({name, amount}) => ({name, amount_text: amount})),
    )));
  }
  if (preview.tools?.length) {
    children.push(recipePreviewDisclosure('필요한 도구', el('p', 'mu', preview.tools.join(', '))));
  }
  const tasks = preview.tasks ?? [];
  const lines = tasks.length ? tasks.map((task) => task.instruction || task.label) : (preview.source_steps ?? []);
  const steps = el('ol', 'plan-preview-steps');
  for (const line of lines) steps.append(el('li', 'mu', line));
  if (lines.length) {
    children.push(recipePreviewDisclosure(tasks.length ? `조리 순서 · ${tasks.length}단계` : '원문 레시피 순서', steps));
  } else {
    children.push(el('p', 'mu', '조리 순서를 만들지 못했어요.'));
  }
  if (preview.plan_status === 'BLOCKED') {
    children.push(el('p', 'mu', '위 안내를 확인해 주세요. 현재 이 레시피로는 조리를 시작할 수 없어요.'));
  } else if (recipeId) {
    actions.append(
      el('p', 'mu', '인분과 취향을 선택하면 조리 계획을 만들 수 있어요.'),
      button('다음', 'btn', () =>
        openReferencePreferences({id: recipeId, label: preview.title || preview.menu}, screenId)),
    );
  } else {
    actions.append(
      el('p', 'mu', '레시피를 조리 계획에 연결하지 못했어요. 다시 검색해 주세요.'),
      button('다시 검색', 'btn g', () => menuPlanPreview(preview.menu)),
    );
  }
  body.append(...children);
  openDialog(`${preview.title || preview.menu} 조리 계획`, [body, actions]);
}

function recipePreviewDisclosure(title, content) {
  const section = el('details', 'card recipe-preview-section');
  section.append(el('summary', '', title), content);
  return section;
}

function referenceSteps(recipe) {
  return (recipe.steps ?? []).map((step, index) => ({...step, index}))
    .filter((step) => typeof step.instruction === 'string' && step.instruction.trim())
    .sort((a, b) => (a.seq ?? a.index + 1) - (b.seq ?? b.index + 1));
}

function selectReferenceRecipe(recipe, menuScreen, videoUrl) {
  const steps = referenceSteps(recipe);
  if (!recipe.recipe_id || !steps.length) {
    notice('이 레시피의 조리 단계를 찾지 못했어요.');
    return;
  }
  openReferencePreferences({id: recipe.recipe_id, label: recipe.title}, menuScreen, recipe, videoUrl);
}

function openReferencePreferences(choice, menuScreen, recipe, videoUrl) {
  if (dialog.open) dialog.close();
  preferenceGuide = {recipeId: choice.id, recipe, menuScreen, videoUrl};
  selected = [choice];
  preferences();
}

function showReferenceRecipe(recipe, back, {canStart = true} = {}) {
  const ingredients = (recipe.ingredients ?? []).filter((item) => item.name);
  const steps = referenceSteps(recipe);
  const children = [];
  if (canStart && recipe.recipe_id && steps.length) children.push(button('이 레시피 따라 하기', 'btn', () =>
    selectReferenceRecipe(recipe, 's03')));
  if (recipe.missing?.length) children.push(
    el('div', 'mu', `부족한 재료 · ${recipe.missing.join(', ')}`),
  );
  if (ingredients.length) children.push(el('b', '', '재료'), ingredientList(ingredients));
  if (steps.length) children.push(el('b', '', '조리 순서'), ...steps.map((item, i) =>
    el('div', 'card', `${i + 1}. ${item.instruction}`)));
  children.push(button('목록으로', 'btn t', back));
  openDialog(catalogRecipeLabel(recipe), children);
  dialog.scrollTop = 0;
}

function totalCookingTime(seconds) {
  if (!Number.isInteger(seconds) || seconds < 0) return '—';
  if (seconds < 60) return '1분 미만';
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}분`;
  return minutes % 60 ? `${Math.floor(minutes / 60)}시간 ${minutes % 60}분` : `${minutes / 60}시간`;
}

function renderCompletion({title, elapsedSeconds, completedSteps, saveNote, needsHistoryConsent}, replace) {
  $('#completion-previous').disabled = !session.tasks.length;
  $('#s11 .hd').replaceChildren(
    document.createTextNode(title),
    el('br'),
    document.createTextNode('완성했어요'),
  );
  const values = $$('#s11 dd');
  values[0].previousElementSibling.textContent = '총 조리 시간';
  values[0].textContent = totalCookingTime(elapsedSeconds);
  values[1].previousElementSibling.textContent = '조리 진행';
  values[1].textContent = `${completedSteps}단계 완료`;
  for (const value of values.slice(2)) {
    value.hidden = true;
    value.previousElementSibling.hidden = true;
  }
  const photo = $('#s11 .pic');
  photo.replaceChildren(...session.recipes.map((recipe) => dishImage(recipe.label)).filter(Boolean)
    .map((image) => illustration(image)));
  photo.classList.toggle('empty', !photo.children.length);

  const saveButton = $('#save-cooking-history');
  saveButton.disabled = Boolean(saveNote && !needsHistoryConsent);
  saveButton.textContent = needsHistoryConsent ? '이력 저장에 동의하고 저장' : '저장하기';
  saveButton.dataset.needsConsent = String(Boolean(needsHistoryConsent));
  $('#history-consent-note')?.remove();
  if (saveNote) {
    const note = el('p', 'card history-consent-note', saveNote);
    note.id = 'history-consent-note';
    $('#s11 .ft').before(note);
  }
  go('s11', replace);
}

const cuttingArtwork = [
  [/[깍깎][둑뚝]\s*썰(?:기(?!\s*한)|어|고|어요)|[깍깎][둑뚝](?:하게)?\s*썬|큼직하게\s*깍둑|(?:작은\s*네모|정육면체)\s*(?:모양)?(?:으로)?\s*썰/u, 'dice', '깍둑썰기'],
  [/채\s*썰(?:기(?!\s*한)|어|고|어요)|가늘게\s*채를\s*썰/u, 'julienne', '채썰기'],
  [/다지(?:기|세요|고|다)|다져|다진다/u, 'mince', '다지기'],
];

function stepArtwork(task) {
  for (const text of [task?.title, task?.label]) {
    if (!text) continue;
    const instruction = text.replace(/(?:깍[둑뚝]|채)\s*썰(?:어\s*(?:둔|놓은|준비한)|기\s*한)|다져\s*(?:둔|놓은|준비한)/gu, '');
    const match = cuttingArtwork.find(([pattern]) => pattern.test(instruction));
    if (match) return match;
  }
  return null;
}

function renderStepArtwork(viewport, task) {
  const picture = $('.now-img', viewport);
  // The Agent's example picture for this step comes first; the cutting drawings remain the fallback.
  const photo = typeof task?.imageUrl === 'string' && /^(?:https?:\/\/|\/)/.test(task.imageUrl) ? task.imageUrl : '';
  const artwork = photo ? null : stepArtwork(task);
  const key = photo || artwork?.[1] || '';
  if (picture.dataset.artwork === key) return;
  picture.dataset.artwork = key;
  $('.illustration', picture)?.remove();
  $('.step-photo-note', picture)?.remove();
  const mascot = $('.cooking-step-mascot', picture);
  mascot.toggleAttribute('hidden', Boolean(photo || artwork));
  if (photo) {
    const image = el('img', 'illustration step-photo');
    image.src = photo;
    image.alt = task.imageAlt || '조리 단계 참고 예시 사진';
    image.classList.toggle('step-guide-drawing', task.imageStatus === 'pending' || task.imageStatus === 'fallback');
    image.addEventListener('error', () => {
      image.remove();
      $('.step-photo-note', picture)?.remove();
      mascot.hidden = false;
    }, {once: true});
    const note = task.imageStatus === 'pending' ? '단계 안내 그림 · 예시 사진을 준비하고 있어요'
      : task.imageStatus === 'fallback' ? '단계 안내 그림'
      : task.imageStatus === 'generated' ? 'AI 생성 예시 그림 · 실제 음식 상태 판단에 쓰지 않아요'
      : '참고 예시 사진';
    mascot.after(image, el('small', 'step-photo-note', note));
  } else if (artwork) {
    mascot.after(illustration(key, artwork[2] + ' 예시'));
  }
}

function formatSafetyInstruction(instruction) {
  return instruction.trim()
    .replace(/\s*확인 방법\s*[:：]\s*/u, '\n\n확인 방법\n')
    .replace(/[^\S\n]+(?=[2-9]\)\s)/gu, '\n')
    .replace(/\s+(?=하나라도 덜 익|사진이나 갈색만으로)/gu, '\n\n');
}

function cookingStepDetail(task) {
  if (!task?.title || task.title === task.label) return '';
  if (/확인 방법\s*[:：]\s*1\)/u.test(task.label)) return formatSafetyInstruction(task.label);
  const usage = task.label.match(/\s+사용량\s*[:：]\s*(.+)$/su);
  if (!usage || !task.ingredients?.length) return task.label;
  const normalize = (value) => value.trim().replace(/\s+/gu, ' ');
  const displayed = new Set(task.ingredients.map(({name, amount_text}) =>
    normalize([name, amount_text].filter(Boolean).join(' '))));
  const listed = usage[1].trim().replace(/[.。]$/u, '').split(',').map(normalize);
  return listed.every((item) => displayed.has(item))
    ? task.label.slice(0, usage.index).trimEnd()
    : task.label;
}

function approvedPreparationImage(ref) {
  if (ref?.rights_status !== 'confirmed' || typeof ref.url !== 'string') return null;
  try {
    const url = new URL(ref.url);
    if (url.protocol !== 'https:' || url.username || url.password) return null;
    const host = url.hostname;
    const isCloudFront = host.endsWith('.cloudfront.net');
    const isS3 = /(?:^|\.)s3(?:[.-][a-z0-9.-]+)?\.amazonaws\.com$/i.test(host);
    return isCloudFront || isS3 || url.origin === location.origin ? url.href : null;
  } catch {
    return null;
  }
}

function preparationHelpArtwork(item) {
  const localKey = ['dice', 'julienne', 'mince'].includes(item.help_id)
    ? item.help_id : stepArtwork({title: item.title})?.[1];
  const refs = Array.isArray(item.image_refs) ? item.image_refs : [];
  const sources = refs.flatMap((ref) => {
    const url = approvedPreparationImage(ref);
    return url ? [{url, alt: ref.alt_raw?.trim?.() || item.title + ' 예시'}] : [];
  });
  if (!sources.length) return localKey ? illustration(localKey, item.title + ' 예시') : null;

  const container = el('div', 'preparation-help-artwork');
  const image = el('img', 'illustration');
  image.referrerPolicy = 'no-referrer';
  let index = 0;
  const tryNext = () => {
    const source = sources[index++];
    if (!source) {
      if (localKey) container.replaceChildren(illustration(localKey, item.title + ' 예시'));
      else container.remove();
      return;
    }
    image.alt = source.alt;
    image.src = source.url;
  };
  image.addEventListener('error', tryNext);
  container.append(image);
  tryNext();
  return container;
}

function preparationHelpToggle(task) {
  if (!task) return null;
  const panel = el('details', 'card preparation-help');
  const summary = el('summary', '', '손질 도움말');
  const content = el('div', 'preparation-help-content');
  panel.append(summary, content);

  let loaded = false;
  let loading = false;
  const load = async () => {
    if (loaded || loading) return;
    loading = true;
    const status = el('p', 'mu', '도움말을 불러오는 중이에요.');
    status.setAttribute('role', 'status');
    content.replaceChildren(status);
    try {
      const result = await callFlutter('preparationHelp', {taskId: task.id});
      if (!panel.isConnected) return;
      loaded = true;
      const items = Array.isArray(result?.items) ? result.items : [];
      const common = Array.isArray(result?.common) ? result.common : [];
      const helpItem = (item, collapsible) => {
        const section = el(collapsible ? 'details' : 'section', 'preparation-help-item');
        section.append(el(collapsible ? 'summary' : 'h3', '', item.title));
        if (collapsible) section.name = 'preparation-techniques';
        if (item.status === 'draft') section.append(el('small', 'help-draft-note', '검토 전 도움말이에요'));
        if (item.description) section.append(el('p', '', item.description));
        const steps = (item.steps ?? []).filter(Boolean);
        if (steps.length) {
          const list = el('ol');
          list.append(...steps.map((step) => el('li', '', step)));
          section.append(list);
        }
        const artwork = preparationHelpArtwork(item);
        if (artwork) {
          const example = el('details', 'preparation-help-example');
          example.append(el('summary', '', '예시 사진'), artwork);
          section.append(example);
        }
        const tips = (item.tips ?? []).filter((tip) => tip.text);
        if (tips.length) {
          const extra = el('details', 'preparation-help-example');
          extra.append(el('summary', '', '손질 팁'), ...tips.map((tip) =>
            el('p', 'mu', [tip.label, tip.text].filter(Boolean).join(' '))));
          section.append(extra);
        }
        return section;
      };
      content.replaceChildren(...(items.length
        ? items.map((item) => helpItem(item, items.length > 1))
        : [el('p', 'mu', '이 단계에 표시할 손질 도움말이 아직 없어요.')]));
      if (common.length) {
        const shared = el('details', 'preparation-help-item');
        shared.append(el('summary', '', '공통 손질 도움말'),
          ...common.map((item) => helpItem(item, true)));
        content.append(shared);
      }
    } catch {
      if (panel.isConnected) content.replaceChildren(
        el('p', 'mu', '도움말을 불러오지 못했어요. 조리는 계속할 수 있어요.'),
        button('다시 불러오기', 'btn g', load),
      );
    } finally {
      loading = false;
    }
  };
  panel.addEventListener('toggle', () => { if (panel.open) void load(); });
  return panel;
}

// P0 TASK 3: steps whose picture is still being made show a guide drawing; the made picture replaces it here
// without a reload. Polling stops when no step is pending, the session changes or after 15 minutes.
let stepImageWatch = null;
function watchStepImages(data) {
  const pending = !data.local && data.sessionId && data.tasks?.some((task) => task.imageStatus === 'pending');
  if (!pending) return;
  if (stepImageWatch?.sessionId === data.sessionId) return;
  const watch = {sessionId: data.sessionId, until: Date.now() + 15 * 60 * 1000};
  stepImageWatch = watch;
  const tick = async () => {
    if (stepImageWatch !== watch || session?.sessionId !== watch.sessionId || Date.now() > watch.until) {
      if (stepImageWatch === watch) stepImageWatch = null;
      return;
    }
    try {
      const {tasks} = await callFlutter('stepImages', {sessionId: watch.sessionId});
      if (stepImageWatch !== watch || session?.sessionId !== watch.sessionId) return;
      session = {...session, tasks: session.tasks.map((task) => tasks?.[task.id] ? {...task, ...tasks[task.id]} : task)};
      if (isCookingScreen(screenId)) {
        renderStepArtwork(screens.get(cookingScreen), session.tasks.find((item) => item.id === session.shown));
      }
      refreshCookingVideo();
      if (!session.tasks.some((task) => task.imageStatus === 'pending')) {
        stepImageWatch = null;
        return;
      }
    } catch {}
    setTimeout(tick, 8000);
  };
  setTimeout(tick, 8000);
}

function focusStepImage(data) {
  const task = data.tasks?.find((item) => item.id === data.shown);
  if (data.local || !data.sessionId || task?.imageStatus !== 'pending') return;
  void callFlutter('stepImageFocus', {sessionId: data.sessionId, taskId: task.id}).catch(() => {});
}

function renderSession(data, replace = false) {
  const previousStep = session?.shown;
  if (data.state === 'cooking' && data.shown !== previousStep && isCookingScreen(screenId)) {
    void stopVoice(true).catch(() => {});
  }
  session = data;
  if (['ready', 'cooking'].includes(data.state)) {
    watchStepImages(data);
    if (data.state === 'cooking' && data.shown !== previousStep) focusStepImage(data);
  }
  if (!data.local) updateActiveSession(['ready', 'cooking'].includes(data.state) ? data.state : null);
  else resumeButton.hidden = data.state !== 'cooking' && !canResumeCooking;
  if (data.recipes.length) selected = data.recipes;
  if (data.state === 'ready') {
    renderTimeline(data);
    go('s06', replace);
    return;
  }
  if (!data.completionReview && (data.state === 'finished' || data.state === 'saved')) {
    renderCompletion({
      title: data.recipes.map((recipe) => recipe.label).join(' · '),
      elapsedSeconds: data.elapsedSeconds,
      completedSteps: data.tasks.filter((task) => task.state === 'done').length,
      needsHistoryConsent: !data.local && !data.canSave && data.state === 'finished',
      saveNote: data.local ? '두 메뉴 조리는 이력에 저장할 수 없어요.'
        : data.canSave ? null : '아직 조리 이력 저장에 동의하지 않았어요. 지금 동의하면 이번 조리를 저장할 수 있어요.',
    }, replace);
    return;
  }
  if (data.state !== 'cooking' && !data.completionReview) { notice('현재 조리 상태를 다시 확인해 주세요.'); return; }
  const task = data.tasks.find((item) => item.id === data.shown);
  if (!data.active && gestureEnabled) void stopGestureMode();
  const readyToFinish = !data.active && data.tasks.length && data.tasks.every((item) => item.state === 'done');
  const shownIndex = data.tasks.findIndex((item) => item.id === data.shown);
  const viewport = screens.get(cookingScreen);
  if (data.shown !== previousStep || (!data.reviewing && readyToFinish)) {
    const voiceStatus = $('.voice-status', viewport);
    if (voiceStatus) voiceStatus.textContent = '';
  }
  const progress = $('.prg', viewport);
  const page = shownIndex < 0 ? '' : `${shownIndex + 1} / ${data.tasks.length}단계`;
  $('.cooking-count', viewport).textContent = page || '조리 진행';
  const pageBadge = $('.review-step-number', viewport);
  pageBadge.hidden = !data.reviewing || !page;
  pageBadge.textContent = shownIndex < 0 ? '' : `${shownIndex + 1}단계`;
  const visibleTaskIds = new Set(data.tasks.slice(0, shownIndex + 1).map((item) => item.id));
  progress.replaceChildren(...groupTasks(data).map((recipe) => {
    const pageNumber = recipe.tasks.filter((item) =>
      shownIndex >= 0 ? visibleTaskIds.has(item.id) : item.state === 'done',
    ).length;
    const row = el('div', 'mini');
    const position = el('span', '', pageNumber + '/' + recipe.tasks.length);
    position.setAttribute('aria-label', recipe.tasks.length + '단계 중 ' + pageNumber + '단계');
    row.append(el('b', '', recipe.label), position, meter(pageNumber, recipe.tasks.length));
    return row;
  }));
  $('.step', viewport).textContent = !data.reviewing && readyToFinish ? '모든 조리 단계를 완료했어요.' : task?.title ?? task?.label ?? '현재 단계를 확인해 주세요.';
  const stepDetails = $('.cooking-step-details', viewport);
  const detail = cookingStepDetail(task);
  const ingredients = task?.ingredients ?? [];
  const equipment = task ? planTools(data).filter((tool) => tool.taskIds.includes(task.id)) : [];
  const toolsList = ingredientList(equipment);
  toolsList.classList.add('equipment-list');
  const instruction = el('div', 'cooking-step-instruction');
  if (detail) {
    const paragraphs = detail.includes('\n') ? [detail] : detail.split(/(?<=[.!?。])[^\S\n]+/u);
    instruction.append(...paragraphs.map((line) => el('p', '', line)));
  }
  stepDetails.replaceChildren(
    ...(detail ? [instruction] : []),
    ...(ingredients.length ? [
      el('b', 'cooking-step-ingredient-title', '이 단계에서 사용할 재료'),
      ingredientList(ingredients),
    ] : []),
  );
  if (equipment.length) {
    stepDetails.append(el('b', 'cooking-step-ingredient-title', '필요한 도구'), toolsList);
  }
  const tasteNotes = (task?.preferenceNotes ?? []).filter(Boolean);
  if (tasteNotes.length) {
    const notes = el('div', 'taste-notes');
    notes.append(el('b', '', '맛 조절'), ...tasteNotes.map((text) => el('p', 'mu', text)));
    stepDetails.append(notes);
  }
  stepDetails.hidden = !detail && !ingredients.length && !equipment.length && !tasteNotes.length;
  renderStepArtwork(viewport, task);
  const chip = $('.pic .chip', viewport);
  chip.textContent = data.reviewing ? '이전 설명' : data.recipes.find((recipe) => recipe.id === task?.recipeId)?.label ?? '조리 중';
  const previous = $('.ctl button:first-child', viewport);
  previous.disabled = readyToFinish && !data.reviewing ? false : shownIndex <= 0;
  $('.ctl button:last-child', viewport).textContent = data.completionReview && shownIndex === data.tasks.length - 1
    ? '완료 화면' : !data.reviewing && readyToFinish ? '조리 완료' : '다음';
  $('.dock-camera', viewport).setAttribute('aria-disabled', String(!canCheckCookingPhoto()));
  const planSummary = data.detailedPlan && task ? detailedPlanSummary(data.detailedPlan) : null;
  const guidance = planSummary?.rowsByTask.get(task.id) ?? new Set();
  const setting = $('.appliance-quick', viewport);
  setting.hidden = !guidance.size;
  const copy = $('span', setting);
  copy.replaceChildren(...[...guidance].map((row) => el('span', 'appliance-guide-line', row)));
  const evidence = applianceGuideEvidence(task && planSummary?.heatBasisByTask.get(task.id));
  if (evidence) copy.append(evidence);
  renderCookingVideo($('.cooking-video', viewport), sessionVideoForStep());
  go(cookingScreen, replace);
  if (previousStep !== data.shown) $('.scr', viewport).scrollTop = 0;
  if (task && !data.completionReview && !showCookingTutorial() && narrationSetting.checked && data.shown !== previousStep) void speak();
  activateCookingModes();
}

function returnToCompletion() {
  session = {...session, completionReview: false, reviewing: false};
  go('s11');
}

function sessionAction(action, payload = {}) {
  if (session?.completionReview && ['previous', 'next'].includes(action)) {
    const index = session.tasks.findIndex((task) => task.id === session.shown);
    const target = index + (action === 'next' ? 1 : -1);
    if (target === session.tasks.length) returnToCompletion();
    else if (target >= 0) renderSession({...session, shown: session.tasks[target].id});
    return;
  }
  return run(async (current) => {
    const data = await callFlutter(action, payload);
    if (!current()) return;
    if (data.confirmation) {
      askSafetyConfirmation(data.confirmation);
      return;
    }
    if (action === 'resume' && !data.sessionId) {
      updateActiveSession(data.activeSessionState);
      notice(data.activeSessionState === 'planning'
        ? '이전 조리 계획을 준비 중이에요. 잠시 후 다시 시도해 주세요.'
        : '이어 할 수 있는 조리가 없어요.');
      return;
    }
    if (action === 'resume' && data.sessionId) await restoreSessionVideos(data);
    if (current()) renderSession(data, action === 'photoDone');
  });
}

{
  const id = cookingScreen;
  on(id, '영상 보기', () => openVideo(cookingScreen));
  on(id, '이전', () => sessionAction('previous'));
  on(id, '다음', () => sessionAction(session?.active || session?.reviewing ? 'next' : 'finish'));
}

function arrangeCookingControls(screen) {
  const tools = $('.sub3', screen);
  const video = $('button', tools);
  video.classList.add('cooking-video');
  video.hidden = true;
  $('.now-img', screen).append(video);
  const details = el('div', 'cooking-step-details');
  const setting = el('div', 'appliance-quick appliance-reference');
  setting.innerHTML = '<svg aria-hidden="true"><use href="#d1-heat"/></svg><span></span>';
  const wakeStatus = el('p', 'mu wake-status');
  const gestureStatus = el('p', 'mu gesture-status');
  wakeStatus.setAttribute('role', 'status');
  gestureStatus.setAttribute('role', 'status');
  tools.replaceWith(details, setting, wakeStatus, gestureStatus);

  const heading = el('div', 'cooking-topbar');
  const previewSlot = el('span', 'gesture-preview-slot');
  previewSlot.hidden = true;
  previewSlot.setAttribute('aria-hidden', 'true');
  const help = button('', 'screen-back cooking-guide', () => openCookingHelp());
  help.innerHTML = '<svg aria-hidden="true"><use href="#d1-warn"/></svg>';
  help.setAttribute('aria-label', '조리 도움말');
  heading.append(el('b', 'cooking-count'), previewSlot, el('span', 'chip review-step-number'), help);
  $('.scr', screen).prepend(heading);
}

function openCookingHelp({expandPreparation = false} = {}) {
  if (dialog.open) return;
  const task = session?.tasks.find((item) => item.id === session.shown);
  const help = !session?.local && preparationHelpToggle(task);
  const safety = el('details', 'card preparation-help-item');
  safety.append(el('summary', '', '위험 상황 안내'),
    el('p', 'mu', '불꽃이나 연기가 나면 조리를 멈추고 안전을 먼저 확인해 주세요.'),
    el('p', '', '화재가 발생하면 안전한 곳으로 대피한 뒤 119에 신고해 주세요.'));
  openDialog('조리 도움말', [
    ...(task?.title ? [el('p', 'mu cooking-help-step', task.title)] : []),
    ...(help ? [help] : [el('p', 'mu', '이 단계에 표시할 손질 도움말이 없어요.')]),
    safety,
  ], '닫기');
  if (help && expandPreparation) help.open = true;
  void stopVoice(true).catch(() => {});
  if (wakeEnabled) void stopWakeListening();
  if (gestureEnabled) void stopGestureMode();
  dialog.addEventListener('close', () => {
    triedWake = false;
    triedGesture = false;
    activateCookingModes();
  }, {once: true});
}

arrangeCookingControls(screens.get(cookingScreen));

window.oneCookEnableAndroidCookingModes = (showTutorial) => {
  cookingModesSupported = true;
  for (const [id] of cookingModeSettings) $('#' + id).disabled = false;
  cookingTutorialPending = showTutorial === true;
};

function showVoiceStatus(screen, message = '') {
  const anchor = $('.step', screen);
  let status = $('.voice-status', screen);
  if (!status) {
    status = el('p', 'mu voice-status');
    status.setAttribute('role', 'status');
    anchor.after(status);
  }
  status.textContent = message;
}

function wakeDialogAllowed() {
  return !dialog.open || dialog.dataset.voiceConfirm === 'next' || !!$('.safety-voice-status', dialog);
}

function showAppDialog() {
  dialog.showModal();
  if (!nativeHost && wakeEnabled && !wakeDialogAllowed()) {
    hideVoiceOverlay('wake');
    renderWakeStatus('창을 닫으면 호출어를 다시 사용할 수 있어요.');
    void controlWake('pause').catch(() => {});
  }
  updateGesturePreviewPosition();
  if (voiceOverlay) raiseVoiceOverlay();
}

function raiseVoiceOverlay() {
  const parent = dialog.open ? dialog : document.body;
  const supportsPopover = typeof voiceOverlay.showPopover === 'function';
  if (supportsPopover && voiceOverlay.matches(':popover-open')) voiceOverlay.hidePopover();
  if (voiceOverlay.parentElement !== parent) parent.append(voiceOverlay);
  if (supportsPopover) voiceOverlay.showPopover();
}

function showVoiceOverlay(source, title, hint) {
  if (!voiceOverlay) {
    const layer = el('div', 'voice-overlay');
    const panel = el('div', 'voice-overlay-panel');
    panel.setAttribute('role', 'status');
    panel.setAttribute('aria-atomic', 'true');
    const icon = el('span', 'voice-overlay-icon');
    icon.innerHTML = '<svg aria-hidden="true"><use href="#i-mic"/></svg>';
    panel.append(icon, el('b'), el('span', 'voice-overlay-hint'));
    layer.append(panel);
    if (typeof layer.showPopover === 'function') layer.setAttribute('popover', 'manual');
    voiceOverlay = layer;
    raiseVoiceOverlay();
  }
  voiceOverlay.dataset.source = source;
  $('b', voiceOverlay).textContent = title;
  $('.voice-overlay-hint', voiceOverlay).textContent = hint;
}

function hideVoiceOverlay(source) {
  if (!voiceOverlay || (source && voiceOverlay.dataset.source !== source)) return;
  voiceOverlay.remove();
  voiceOverlay = undefined;
}

function clearDisabledNarration() {
  if (narrationSetting.checked) return;
  const status = $('.voice-status', screens.get(cookingScreen));
  if (status) status.textContent = '';
  if (voicePlaying) void stopVoice().catch(() => {}).finally(resumeWakeListening);
}

async function stopVoice(force = false) {
  if (!force && !voicePlaying) return;
  voiceRun++;
  voicePlaying = false;
  const status = screens.has(screenId) && $('.voice-status', screens.get(screenId));
  if (status?.textContent === voicePlayingMessage) status.textContent = '';
  await callFlutter('stopVoice');
}

function syncCookingVisibility(hidden) {
  if (!isCookingScreen(screenId)) return;
  if (hidden) {
    void stopVoice(true).catch(() => {});
    if (wakeEnabled) void stopWakeListening();
    if (gestureEnabled) void stopGestureMode();
    triedWake = false;
    triedGesture = false;
  } else {
    activateCookingModes();
  }
}
document.addEventListener('visibilitychange', () => syncCookingVisibility(document.hidden));
window.addEventListener('pagehide', () => syncCookingVisibility(true));
window.addEventListener('pageshow', () => syncCookingVisibility(document.hidden));

function speakSafetyNotice() {
  if (!narrationSetting.checked || !isCookingScreen(screenId) || document.hidden) return;
  void speak(true);
  const runId = voiceRun;
  dialog.addEventListener('close', () => {
    if (voicePlaying && voiceRun === runId) {
      void stopVoice().catch(() => {}).finally(resumeWakeListening);
    }
  }, {once: true});
}

async function speak(safety = false) {
  if (!narrationSetting.checked || !isCookingScreen(screenId) || document.hidden) return;
  const screen = screens.get(cookingScreen);
  const runId = ++voiceRun;
  voicePlaying = true;
  showVoiceStatus(screen, voicePlayingMessage);
  try {
    if (wakeEnabled) {
      hideVoiceOverlay('wake');
      renderWakeStatus('음성 안내가 끝나면 호출어를 다시 사용할 수 있어요.');
      await controlWake('pause');
    }
    if (voiceRun !== runId) return;
    const task = session?.local && session.tasks.find((item) => item.id === session.shown);
    if (session?.local && !task) { showVoiceStatus(screen); return; }
    const data = safety ? await callFlutter('speakSafetyNotice') : task
      ? await callFlutter('speakReference', {recipeId: task.recipeId, stepIndex: task.stepIndex})
      : await callFlutter('speak');
    if (voiceRun === runId) showVoiceStatus(screen, data.voice);
  } catch (error) { if (voiceRun === runId) showVoiceStatus(screen, error.message); }
  finally {
    if (voiceRun === runId) {
      voicePlaying = false;
      resumeWakeListening();
      activateCookingModes();
    }
  }
}
function isCookingScreen(id) {
  return id === cookingScreen;
}

function updateGesturePreviewPosition() {
  if (!gestureEnabled || (!hostOrigin && !nativeHost) || !isCookingScreen(screenId)) return;
  const screen = screens.get(screenId);
  const slot = $('.gesture-preview-slot', screen);
  const bounds = slot.getBoundingClientRect();
  const content = $('.scr', screen).getBoundingClientRect();
  const visible = !dialog.open && bounds.width > 0 && bounds.top >= Math.max(0, content.top)
    && bounds.bottom <= Math.min(window.innerHeight, content.bottom);
  const position = JSON.stringify({
    channel: 'oneCookGesturePreview',
    x: bounds.left, y: bounds.top, width: visible ? bounds.width : 0,
  });
  if (nativeHost) nativeHost.postMessage(position);
  else window.parent.postMessage(position, hostOrigin);
}

window.addEventListener('resize', updateGesturePreviewPosition);
document.addEventListener('scroll', updateGesturePreviewPosition, {capture: true, passive: true});
dialog.addEventListener('close', updateGesturePreviewPosition);

function renderGestureStatus(message) {
  for (const slot of $$('.gesture-preview-slot')) slot.hidden = !gestureEnabled;
  for (const status of $$('.gesture-status')) status.textContent = message;
}

function showGesturePreparation() {
  if (gesturePreparationOverlay) return;
  const layer = el('div', 'voice-overlay gesture-preparation');
  const panel = el('div', 'voice-overlay-panel');
  const status = el('div', 'gesture-preparation-status');
  status.setAttribute('role', 'status');
  const spinner = el('span', 'request-loading-spinner');
  spinner.setAttribute('aria-hidden', 'true');
  status.append(spinner, el('b', '', '손동작 인식 준비 중'),
    el('span', 'voice-overlay-hint', '카메라와 인식 기능을 준비하고 있어요.'));
  const cancel = button('취소', 'btn g', () => { void stopGestureMode(); });
  panel.append(status, cancel);
  layer.append(panel);
  document.body.append(layer);
  gesturePreparationOverlay = layer;
  cancel.focus({preventScroll: true});
}

function hideGesturePreparation() {
  if (!gesturePreparationOverlay) return;
  const restoreFocus = gesturePreparationOverlay.contains(document.activeElement);
  gesturePreparationOverlay.remove();
  gesturePreparationOverlay = undefined;
  if (restoreFocus && isCookingScreen(screenId)) {
    $('.cooking-topbar .screen-back', screens.get(screenId))?.focus({preventScroll: true});
  }
}

async function startGestureMode() {
  const revision = screenRevision;
  if (gestureStopPending) await gestureStopPending;
  if (revision !== screenRevision || !isCookingScreen(screenId) || dialog.open) {
    if (revision === screenRevision && isCookingScreen(screenId)) triedGesture = false;
    return;
  }
  gestureEnabled = true;
  renderGestureStatus('');
  showGesturePreparation();
  try {
    await callFlutter('start', {}, undefined, 'oneCookGestureControl');
  } catch (error) {
    if (gestureEnabled) void stopGestureMode(error.message);
  }
}

function stopGestureMode(message = '') {
  gestureEnabled = false;
  hideGesturePreparation();
  renderGestureStatus(message);
  gestureStopPending = callFlutter('stop', {}, undefined, 'oneCookGestureControl').catch(() => {});
  return gestureStopPending;
}

document.addEventListener('oneCookGestureEvent', ({detail}) => {
  if (!gestureEnabled || !isCookingScreen(screenId)) return;
  if (detail.type === 'next' || detail.type === 'previous') {
    if (!busy && !dialog.open && session?.active) {
      if (detail.type === 'previous' &&
          session.tasks.findIndex((task) => task.id === session.shown) <= 0) {
        renderGestureStatus('첫 단계예요.');
        return;
      }
      renderGestureStatus(detail.type === 'next' ? '👍 다음 단계 손동작을 인식했어요.' : '');
      void sessionAction(detail.type);
    }
  } else {
    hideGesturePreparation();
    if (detail.type === 'off') gestureEnabled = false;
    renderGestureStatus(detail.text);
    if (detail.type === 'ready') updateGesturePreviewPosition();
  }
});

function controlWake(action) {
  return callFlutter(action, {}, undefined, 'oneCookWakeControl');
}

function renderWakeStatus(message) {
  for (const status of $$('.wake-status')) status.textContent = message;
}

async function stopWakeListening(message = '') {
  wakeEnabled = false;
  hideVoiceOverlay('wake');
  renderWakeStatus(message);
  await controlWake('stop').catch(() => {});
}

async function startWakeListening() {
  wakeEnabled = true;
  renderWakeStatus('호출어를 준비하고 있어요…');
  try { await controlWake('start'); }
  catch (error) { await stopWakeListening(error.message); }
}

function resumeWakeListening() {
  if (wakeEnabled && !busy && !voicePlaying && !document.hidden &&
      isCookingScreen(screenId) && wakeDialogAllowed()) {
    void controlWake('resume').catch((error) => stopWakeListening(error.message));
  }
}

document.addEventListener('oneCookWakeEvent', ({detail}) => {
  if (!wakeEnabled || !isCookingScreen(screenId)) return;
  if (detail.type !== 'off' && (document.hidden || voicePlaying || !wakeDialogAllowed())) return;
  if (detail.type === 'off') {
    wakeEnabled = false;
    hideVoiceOverlay('wake');
    renderWakeStatus(detail.text);
    if ($('#profile-wake').checked && detail.text) {
      for (const status of $$('.wake-status')) {
        status.append(' ', button('호출어 다시 켜기', 'btn t', () => {
          if (!busy && !wakeEnabled && isCookingScreen(screenId)) void startWakeListening();
        }));
      }
    }
  } else if (detail.type === 'transcript') {
    if (busy || !detail.text) return;
    const safetyStatus = dialog.open ? $('.safety-voice-status', dialog) : null;
    if (safetyStatus) {
      safetyStatus.dataset.listening = 'true';
      safetyStatus.textContent = '듣고 있어요 · ' + detail.text;
    }
    showVoiceOverlay('wake', '듣고 있어요', detail.text);
  } else if (detail.type === 'command') {
    hideVoiceOverlay('wake');
    if (dialog.open && dialog.dataset.voiceConfirm === 'next') handleNextConfirmVoice(detail.text);
    else if (dialog.open) void handleSafetyVoice(detail.text);
    else if (!handleVideoVoice(detail.text)) void handleCookingSpeech(detail.text);
  } else {
    renderWakeStatus(detail.text);
    const safetyStatus = dialog.open ? $('.safety-voice-status', dialog) : null;
    if (detail.type === 'listening' && !busy && safetyStatus) {
      safetyStatus.dataset.listening = 'true';
      safetyStatus.textContent = '듣고 있어요. 직접 확인했다면 “확인했어”라고 말해 주세요.';
    }
    if (detail.type === 'listening' && !busy) {
      showVoiceOverlay('wake', '듣고 있어요', safetyStatus
        ? '직접 확인했다면 “확인했어”라고 말해 주세요.'
        : '원하는 조리 명령을 말해 주세요');
    } else if (detail.type === 'waiting') {
      hideVoiceOverlay('wake');
      if (safetyStatus?.dataset.listening) {
        delete safetyStatus.dataset.listening;
        safetyStatus.textContent = '직접 확인한 뒤 말해 주세요. “원쿡! 확인했어”';
      }
    }
  }
});

// Asked only when the server guessed "next" from free words; nothing moves without a yes.
function askNextStep(words) {
  const status = el('p', 'mu', wakeEnabled ? '“원쿡! 응”이라고 말하거나 버튼을 눌러 주세요.' : '');
  dialog.dataset.voiceConfirm = 'next';
  openDialog('다음 단계로 넘어갈까요?', [
    el('p', 'mu', `“${words}”(이)라고 들었어요.`),
    status,
    button('다음 단계로', 'btn', () => {
      dialog.close();
      sessionAction('next');
    }),
  ]);
  dialog.addEventListener('close', () => delete dialog.dataset.voiceConfirm, {once: true});
}

function handleNextConfirmVoice(words) {
  const command = words.normalize('NFKC').replace(/[\s.,!。！~]+/g, '');
  if (/^(?:응|네|어|예|그래|좋아|넘어가|넘어가자|다음|다음으로)(?:요|줘|주세요)?$/u.test(command)) {
    dialog.close();
    sessionAction('next');
  } else if (/^(?:아니|아니요|아니야|취소|됐어|그만)(?:요)?$/u.test(command)) {
    dialog.close();
  }
  resumeWakeListening();
}

function handleVideoVoice(words) {
  const command = words.normalize('NFKC').replace(/\s+/g, '').replace(/[.!。！]+$/g, '');
  const close = /^(?:참고|유튜브|동)?영상(?:을|좀)?(?:닫아|꺼|종료해|멈춰|정지|정지해|그만|그만볼래)(?:줘|주세요|줘요)?$/u.test(command);
  const open = /^(?:참고|유튜브|동)?영상(?:을|좀)?(?:켜|틀어|보여|열어|재생|재생해)(?:줘|주세요|줘요)?$/u.test(command);
  if (cookingVideoOpen) {
    if (close) {
      void callFlutter('closeCookingVideo').catch((error) => notice(error.message));
    }
    resumeWakeListening();
    return true;
  }
  if (open && !busy) {
    resumeWakeListening();
    void openVideo(cookingScreen);
    return true;
  }
  return false;
}

// Extras of a cooking question answer: a reviewed help card, its image and a suggested next action.
// The suggestion is only a button; nothing happens until the user taps it.
function showAnswerDetails(details) {
  const children = [el('p', '', details.answer)];
  const help = details.help;
  if (help?.title) {
    const card = el('section', 'card preparation-help-item');
    card.append(el('h3', '', help.title));
    if (typeof details.imageUrl === 'string' && details.imageUrl.startsWith('https://')) {
      const image = el('img', 'answer-help-image');
      image.src = details.imageUrl;
      image.alt = help.title;
      image.addEventListener('error', () => image.remove(), {once: true});
      card.append(image);
    }
    if (help.description) card.append(el('p', 'mu', help.description));
    const steps = (help.steps ?? []).filter(Boolean);
    if (steps.length) {
      const list = el('ol');
      list.append(...steps.map((step) => el('li', '', step)));
      card.append(list);
    }
    children.push(card);
  }
  if (details.suggested === 'task_completed') {
    children.push(button('다음 단계로', 'btn', () => { dialog.close(); void sessionAction('next'); }));
  } else if (details.suggested === 'check_requested' && canCheckCookingPhoto()) {
    children.push(button('사진으로 확인하기', 'btn', () => { dialog.close(); openCamera(); }));
  }
  children.push(button('닫기', 'btn g', () => dialog.close()));
  openDialog('질문 답변', children);
}

async function handleCookingSpeech(words) {
  if (busy || !words) return;
  const screen = screens.get(screenId);
  let camera = false;
  let localCommand;
  showVoiceStatus(screen, `인식한 말 · ${words}`);
  showVoiceOverlay('command', '명령을 확인하고 있어요', words);
  try {
    await run(async (current) => {
      if (wakeEnabled) {
        renderWakeStatus('음성 명령을 처리하고 있어요…');
        await controlWake('pause');
      }
      await stopVoice();
      const data = await callFlutter('wakeCommand', {text: words, reference: session?.local === true, narrationEnabled: narrationSetting.checked});
      if (!current()) return;
      const feedback = [data.answer, (narrationSetting.checked ? data.voiceStatus : null) ?? data.voice].filter(Boolean).join('\n');
      showVoiceStatus(screen, feedback);
      if (data.answerDetails) showAnswerDetails(data.answerDetails);
      if (data.progress?.confirmation) {
        askSafetyConfirmation(data.progress.confirmation);
      } else if (data.progress) {
        renderSession(data.progress);
      }
      camera = data.camera;
      localCommand = data.command;
    }, {
      showSpinner: false,
      onError: (error) => showVoiceStatus(screen, error.message || '다시 말해 주세요.'),
    });
  } finally {
    hideVoiceOverlay('command');
  }
  if (camera) openCamera();
  if (localCommand === 'next' || localCommand === 'previous') sessionAction(localCommand);
  if (localCommand === 'repeat') void speak();
  if (localCommand === 'confirmNext') askNextStep(words);
  if (localCommand === 'openVideo' && !cookingVideoOpen) void openVideo(cookingScreen);
  if (localCommand === 'closeVideo' && cookingVideoOpen) {
    void callFlutter('closeCookingVideo').catch((error) => notice(error.message));
  }
  if (localCommand === 'preparationHelp') openCookingHelp({expandPreparation: true});
  if (localCommand === 'photo') notice('두 메뉴 조리에서는 사진 확인을 사용할 수 없어요.');
}

document.addEventListener('oneCookVoice', (event) => {
  if (!isCookingScreen(screenId)) return;
  showVoiceStatus(screens.get(screenId), event.detail);
  if (voiceOverlay?.dataset.source !== 'command') return;
  if (event.detail.startsWith('듣는 중')) {
    showVoiceOverlay('command', '듣고 있어요', '원하는 조리 명령을 말해 주세요');
  } else if (event.detail.startsWith('인식한 말 · ')) {
    showVoiceOverlay('command', '듣고 있어요', event.detail.slice('인식한 말 · '.length));
  } else if (/^(처리 중|음성 명령을 확인|조리 단계 질문을 확인)/.test(event.detail)) {
    showVoiceOverlay('command', '명령을 확인하고 있어요', '잠시만 기다려 주세요');
  }
});

function sessionVideoKey(data, recipe) {
  return JSON.stringify([data.sessionId, recipe.id]);
}

function saveSessionVideos(data) {
  if (!data.sessionId || data.local) return;
  const videos = data.recipes.flatMap((recipe) => {
    const video = sessionVideos.get(sessionVideoKey(data, recipe));
    return video ? [{recipeId: recipe.id, title: video.title, url: video.url}] : [];
  });
  void callFlutter('saveSessionVideos', {sessionId: data.sessionId, videos}).catch(() => {});
}

async function restoreSessionVideos(data) {
  try {
    const {videos} = await callFlutter('readSessionVideos', {sessionId: data.sessionId});
    for (const video of videos) {
      sessionVideos.set(sessionVideoKey(data, {id: video.recipeId}), video);
    }
  } catch (_) {
    // The current page can still use its in-memory selection.
  }
}

function videoThumbnail(video) {
  const thumb = el('span', 'video-thumb', '▶');
  thumb.setAttribute('aria-hidden', 'true');
  if (!video) return thumb;
  let url;
  try { url = new URL(video.url); } catch { return thumb; }
  const host = url.hostname.toLowerCase();
  const segments = url.pathname.split('/').filter(Boolean);
  const youtube = ['youtube.com', 'www.youtube.com', 'm.youtube.com'].includes(host);
  const id = host === 'youtu.be' ? segments[0] : youtube
    ? url.searchParams.get('v') ?? (['shorts', 'embed'].includes(segments[0]) ? segments[1] : null)
    : null;
  if (!id || !/^[a-zA-Z0-9_-]{11}$/.test(id)) return thumb;
  const image = el('img');
  image.alt = '';
  image.addEventListener('load', () => thumb.replaceChildren(image), {once: true});
  image.src = 'https://i.ytimg.com/vi/' + id + '/hqdefault.jpg';
  return thumb;
}

function matchingReferenceGuide(data, recipe) {
  const usesSelectedRecipe = data.reference || data.detailedPlan || data.planningPreview;
  return usesSelectedRecipe && recipe?.id === referenceGuide?.recipeId ? referenceGuide : null;
}

function sessionVideoForStep() {
  const task = session?.tasks.find((item) => item.id === session.shown);
  const recipe = session?.recipes.find((item) => item.id === task?.recipeId) ?? session?.recipes[0];
  if (!recipe) return null;
  const guide = matchingReferenceGuide(session, recipe);
  const key = sessionVideoKey(session, recipe);
  const video = guide?.videoUrl ? {title: '공유한 YouTube 영상', url: guide.videoUrl} : sessionVideos.get(key);
  return video ? {...video, key, recipeId: recipe.id} : null;
}

function youtubeVideoId(value) {
  try {
    const parsed = new URL(value);
    return parsed.hostname === 'youtu.be' ? parsed.pathname.slice(1) : parsed.searchParams.get('v');
  } catch { return null; }
}

// P0 TASK 2: what the current step can show from the picked video.
// scene: this step's own scene · pending: scenes are still being found · unmatched: the video was analysed and
// no scene fits this step (the step picture guides instead) · unknown: no analysis.
// 12/19 TASK 4: only a verified scene is played; a step without one is never played from 0:00.
function stepSceneState(video) {
  if (!video) return 'unknown';
  if (stepVideoScene(video.url) !== null) return 'scene';
  const job = videoSceneJobs.get(video.key);
  const sameJob = job && youtubeVideoId(job.url) === youtubeVideoId(video.url);
  if (sameJob && job.state === 'pending') return 'pending';
  const analysed = (sameJob && job.state === 'done') || session?.tasks.some((task) =>
    task.recipeId === video.recipeId && Number.isInteger(task.videoStartSec)
    && youtubeVideoId(task.videoUrl) === youtubeVideoId(video.url));
  return analysed ? 'unmatched' : 'unknown';
}

function refreshCookingVideo() {
  if (session && isCookingScreen(screenId)) {
    renderCookingVideo($('.cooking-video', screens.get(cookingScreen)), sessionVideoForStep());
  }
}

function renderCookingVideo(node, video) {
  const state = video ? stepSceneState(video) : 'unknown';
  node.hidden = state !== 'scene' && state !== 'pending';
  if (node.hidden) return;
  node.title = video.title;
  node.setAttribute('aria-label', '영상 보기 · ' + video.title);
  node.innerHTML = '<svg aria-hidden="true"><use href="#d1-play"/></svg>영상 보기';
}

function renderPlanVideos(data, guide) {
  const section = el('section', 'card plan-videos');
  section.id = 'plan-videos';
  section.append(el('h2', '', '참고할 영상을 골라 주세요'),
    el('p', 'mu', '고른 영상은 조리 중에 볼 수 있어요.'));
  $('#s06 .scr').append(section);

  if (guide?.videoUrl) {
    section.append(el('div', 'mu', '입력한 YouTube 영상을 조리 중에 볼 수 있어요.'));
    return;
  }

  for (const recipe of data.recipes) {
    const group = el('div', 'plan-video-group');
    const choices = el('div', 'plan-video-group');
    const status = el('div', 'mu');
    status.setAttribute('role', 'status');
    const key = sessionVideoKey(data, recipe);
    const currentVideo = () => sessionVideos.get(key);
    let menu = guide?.recipe?.dish_name || recipe.label;
    let searchGeneration = 0;
    let automaticGeneration = 0;
    const skip = button('영상 없이 진행', 'btn t', () => {
      searchGeneration++;
      select(null, new Map());
      choices.replaceChildren(button('참고 영상 다시 찾기', 'btn g', loadVideos));
    });
    function changeName() {
      inputDialog('다른 이름으로 찾기', '검색할 메뉴 이름', menu, (value) => {
        menu = value;
        void loadVideos();
      }, 100);
    }
    const directSearch = button('YouTube에서 검색', 'btn t', async () => {
      try { await callFlutter('openVideoSearch', {menu}); }
      catch (error) { notice(error.message); }
    });
    function select(video, buttons, save = true) {
      if (save) automaticGeneration++;
      if (video) sessionVideos.set(key, video);
      else sessionVideos.delete(key);
      if (save) saveSessionVideos(data);
      if (save && video) linkStepVideo(data, recipe.id, video);
      status.textContent = video ? '조리 중에 이 영상을 볼 수 있어요.' : '선택한 참고 영상이 없어요.';
      for (const [item, choice] of buttons) {
        choice.setAttribute('aria-pressed', String(item?.url === video?.url));
      }
    }
    async function loadVideos() {
      const generation = ++searchGeneration;
      const active = () => section.isConnected && generation === searchGeneration;
      status.textContent = '';
      const loading = loadingView('레시피에 맞는 영상을 찾고 있어요',
        ['참고 영상 검색'], '영상 없이도 조리를 시작할 수 있어요.');
      choices.replaceChildren(loading.view, skip);
      try {
        const {videos} = await callFlutter('recommendCookingVideo', {menu});
        loading.remove();
        if (!active()) return;
        const selectedVideo = currentVideo();
        if (selectedVideo && !videos.some((video) => video.url === selectedVideo.url)) {
          videos.unshift(selectedVideo);
        }
        if (!videos.length) {
          status.textContent = '맞는 영상을 찾지 못했어요. 영상 없이도 조리할 수 있어요.';
          choices.replaceChildren(button('다른 이름으로 찾기', 'btn g', changeName), directSearch, skip);
          return;
        }
        const buttons = new Map();
        choices.replaceChildren();
        for (const [index, video] of videos.entries()) {
          const choice = button('', 'btn g video-choice', () => select(video, buttons));
          choice.dataset.videoUrl = video.url;
          const text = el('span', 'video-option-label');
          if (index === 0) text.append(el('span', 'chip ok', '추천'));
          text.append(el('b', '', video.title));
          const indicator = el('span', 'video-choice-indicator');
          indicator.setAttribute('aria-hidden', 'true');
          choice.append(videoThumbnail(video), text, indicator);
          buttons.set(video, choice);
          choices.append(choice);
        }
        const clear = button('영상 없이 진행', 'btn t', () => select(null, buttons));
        buttons.set(null, clear);
        choices.append(clear);
        select(selectedVideo ?? null, buttons, false);
      } catch (error) {
        loading.remove();
        if (!active()) return;
        status.textContent = error.message || '참고 영상을 찾지 못했어요.';
        choices.replaceChildren(button('다시 찾기', 'btn g', loadVideos), directSearch, skip);
      }
    }
    if (data.recipes.length > 1) group.append(el('b', '', recipe.label));
    if (data.sessionId && !data.local && data.detailedPlan) {
      const automaticStatus = el('div', 'mu');
      automaticStatus.setAttribute('role', 'status');
      const automatic = button('레시피에 맞는 영상 찾기', 'btn g', async () => {
        if (automatic.disabled) return;
        const generation = ++automaticGeneration;
        const current = () => generation === automaticGeneration && session?.sessionId === data.sessionId;
        automatic.disabled = true;
        automaticStatus.textContent = '레시피와 맞는 영상을 찾고 있어요. 조리를 시작해도 돼요.';
        try {
          const {jobId} = await callFlutter('selectReferenceVideo', {
            recipeId: recipe.id, sessionId: data.sessionId,
          });
          if (!jobId) throw new Error('이 계획에서는 자동으로 영상을 찾을 수 없어요.');
          const deadline = Date.now() + 290000;
          while (current() && Date.now() < deadline) {
            const result = await callFlutter('referenceVideoJob', {sessionId: data.sessionId, jobId});
            if (!current()) return;
            if (result.status === 'completed' && result.url) {
              const video = {url: result.url, title: result.title || '레시피에 맞는 참고 영상'};
              const buttons = new Map($$('.video-choice', choices).map((choice) => [{url: choice.dataset.videoUrl}, choice]));
              select(video, buttons, false);
              saveSessionVideos(data);
              applyVideoScenes(result);
              videoSceneJobs.set(key, {url: video.url, state: 'done'});
              refreshCookingVideo();
              automaticStatus.textContent = '자동 추천 · ' + video.title;
              return;
            }
            if (result.status === 'completed' || result.status === 'failed') break;
            await new Promise((resolve) => setTimeout(resolve, 2500));
          }
          if (current()) automaticStatus.textContent = '맞는 영상을 찾지 못했어요. 목록에서 직접 고를 수 있어요.';
        } catch (error) {
          if (current()) automaticStatus.textContent = error.message || '영상을 찾지 못했어요.';
        } finally {
          automatic.disabled = false;
          if (!current()) automaticStatus.textContent = '';
        }
      });
      group.append(automatic, automaticStatus);
      // P0 TASK 3: every input path (menu name, ingredients, photos, recommendations, web recipes) starts the same
      // recipe-based search and scene analysis on its own, in the background. A video picked earlier for this
      // session is kept; cooking never waits for the search.
      if (!currentVideo()) queueMicrotask(() => automatic.click());
    }
    group.append(status, choices);
    section.append(group);
    void loadVideos();
  }
}

// The current step's scene in the picked video (server reference-video map), only for that same video.
function stepVideoScene(url) {
  const task = session?.tasks.find((item) => item.id === session.shown);
  if (!Number.isInteger(task?.videoStartSec) || !task.videoUrl) return null;
  const id = youtubeVideoId(task.videoUrl);
  return id && id === youtubeVideoId(url) ? task.videoStartSec : null;
}

// F25: the end of the current step's scene, only when it belongs to the same scene.
function stepVideoSceneEnd(url) {
  const task = session?.tasks.find((item) => item.id === session.shown);
  const start = stepVideoScene(url);
  return start !== null && Number.isInteger(task?.videoEndSec) && task.videoEndSec > start ? task.videoEndSec : null;
}

// Ask the server to map the picked video to this plan's steps; cooking never waits for it.
// P0 TASK 2: the request is followed until its scenes are stored, and they are shown at once. Before, they
// reached the page only with the next step move, so the first "영상 보기" played the video from 0:00.
function linkStepVideo(data, recipeId, video) {
  if (!data?.sessionId || data.local || !data.detailedPlan || !video?.url) return;
  const key = sessionVideoKey(data, {id: recipeId});
  const job = {url: video.url, state: 'pending'};
  const current = () => videoSceneJobs.get(key) === job;
  videoSceneJobs.set(key, job);
  refreshCookingVideo();
  void (async () => {
    try {
      const {jobId} = await callFlutter('linkVideo', {recipeId, url: video.url});
      if (!jobId) throw new Error('no scene job');
      const result = await followVideoSceneJob(data.sessionId, jobId, current);
      if (current()) job.state = result ? 'done' : 'failed';
    } catch {
      if (current()) job.state = 'failed';
    }
    if (current()) refreshCookingVideo();
  })();
}

// Polls one video_link job; the result is applied only while it is still the latest request for its recipe.
async function followVideoSceneJob(sessionId, jobId, current) {
  const deadline = Date.now() + 290000;
  while (current() && session?.sessionId === sessionId && Date.now() < deadline) {
    const result = await callFlutter('referenceVideoJob', {sessionId, jobId});
    if (!current() || session?.sessionId !== sessionId) return null;
    if (result.status === 'completed') {
      applyVideoScenes(result);
      return result;
    }
    if (result.status === 'failed') return null;
    await new Promise((resolve) => setTimeout(resolve, 2500));
  }
  return null;
}

// Every step's stored scene from the server (null clears a scene of an earlier video).
function applyVideoScenes(result) {
  const tasks = result.tasks ?? result.scenes ?? {};
  session = {...session, tasks: session.tasks.map((task) => tasks[task.id] ? {...task, ...tasks[task.id]} : task)};
}

async function openVideo(from) {
  if (cookingVideoOpen || busy) return;
  const video = sessionVideoForStep();
  const url = video?.url;
  if (!url) {
    notice('조리 시작 전에 선택한 참고 영상이 없어요.');
    return;
  }
  const state = stepSceneState(video);
  if (state === 'pending') {
    notice('이 단계에 맞는 영상 장면을 찾고 있어요. 잠시 후 다시 눌러 주세요.');
    return;
  }
  if (state !== 'scene') {
    notice('이 단계와 맞는 영상 장면이 없어요. 단계 그림을 보고 따라 해 주세요.');
    refreshCookingVideo();
    return;
  }
  cookingVideoOpen = true;
  try {
    if (voicePlaying) await stopVoice();
    resumeWakeListening();
    if (screenId === from) {
      const scene = stepVideoScene(url);
      const label = $('.step', screens.get(from)).textContent;
      const sceneEnd = stepVideoSceneEnd(url);
      // Read again at play time: the step (or its scene) may have changed while the voice stopped.
      if (scene === null) {
        notice('이 단계와 맞는 영상 장면이 없어요. 단계 그림을 보고 따라 해 주세요.');
        return;
      }
      const stepLabel = `${label} · 이 단계 장면 ${videoTime(scene)}부터` + (sceneEnd === null ? '' : ` ${videoTime(sceneEnd)}까지`);
      await callFlutter('playCookingVideo', {url, stepLabel, startSec: scene,
        ...(sceneEnd === null ? {} : {endSec: sceneEnd})});
    }
  } catch (error) {
    notice(error.message);
  } finally {
    cookingVideoOpen = false;
    resumeWakeListening();
  }
}
const cameraScreen = screens.get('s09');
const cameraGuide = $('.photo-check-guide', cameraScreen);
const cameraHeader = $('.photo-check-header', cameraScreen);
const cameraResult = el('section', 'scr cooking-photo-result');
cameraResult.hidden = true;
$('.ph', cameraScreen).append(cameraResult);
control($('.photo-check-capture', cameraGuide), () => checkCookingPhoto(), '카메라 열기');
control($('.camera-back', cameraHeader), () => { if (!busy) go(cookingScreen, true); });

function canCheckCookingPhoto() {
  return Boolean(session?.state === 'cooking' && session.shown && !session.local &&
    session.photoAllowed === true && (!session.hold || session.hold === 'none'));
}

function openCamera() {
  if (busy) return;
  if (!canCheckCookingPhoto()) {
    notice('현재 조리 단계에서 상태를 확인해 주세요.');
    return;
  }
  if (isCookingScreen(screenId)) {
    cameraScrollPosition = {step: session.shown, top: $('.scr', screens.get(screenId)).scrollTop};
  }
  resetPhotoResult();
  const task = session.tasks.find((item) => item.id === session.shown);
  const recipe = session.recipes.find((item) => item.id === task?.recipeId);
  $('.photo-check-subject', cameraGuide).textContent =
    [recipe?.label, task?.title || task?.label].filter(Boolean).join(' · ');
  const frame = $('.photo-check-frame', cameraGuide);
  $('.illustration', frame)?.remove();
  const artwork = stepArtwork(task);
  $('.photo-check-icon', frame).hidden = Boolean(artwork);
  if (artwork) frame.prepend(illustration(artwork[1], artwork[2] + ' 예시'));
  go('s09');
}

function resetPhotoResult() {
  cameraResult.hidden = true;
  cameraResult.replaceChildren();
  cameraGuide.hidden = false;
  $('b', cameraHeader).textContent = '상태 확인';
}
let photoLoading;
function checkCookingPhoto(retry = false) {
  if (busy) { notice('사진을 확인하고 있어요.'); return; }
  photoLoading?.remove();
  photoLoading = null;
  run(async (current, hideSpinner) => {
    await gestureStopPending;
    await stopVoice();
    const data = await callFlutter('photoTask', {retry: retry === true}, (stage) => {
      if (!current()) return;
      if (!photoLoading) {
        hideSpinner();
        photoLoading = loadingView('사진을 확인하고 있어요',
          ['사진 올리기', '지금 상태 살펴보기'], '사진 확인 결과를 기다리고 있어요.',
          () => callFlutter('recheck'));
        photoLoading.view.classList.add('loading-overlay');
        $('#s09 .ph').append(photoLoading.view);
      }
      if (stage === 'checking') photoLoading.setStep(1);
    });
    if (!current()) return;
    photoLoading?.remove();
    photoLoading = null;
    if (data.cancelled) go(cookingScreen, true);
    else renderPhotoResult(data);
  }, {
    onError: (error) => {
      if (!photoLoading) { notice(error.message); return; }
      photoLoading.fail(error, () => checkCookingPhoto(true), () => go(cookingScreen, true));
    },
  });
}

const cookingRetakeCopy = {
  BLUR: {
    title: '사진이 흐려요',
    tips: ['휴대폰을 두 손으로 잡고 잠깐 멈춰 주세요.', '음식을 화면에서 눌러 초점을 맞춰요.'],
  },
  NOT_VISIBLE_IN_PHOTO: {
    title: '음식이 잘 안 보여요',
    tips: ['김이 걷힌 뒤 찍어 주세요.', '냄비 위에서 조금 비스듬히, 음식 전체가 보이게 찍어 주세요.'],
  },
};

function renderPhotoResult(data) {
  const action = data.next_action;
  const retake = cookingRetakeCopy[data.unknown_reason];
  const isCutting = data.check_kind === 'cutting';
  const presentation = {
    GO_NEXT: ['정상', '좋아요! 잘 되고 있어요', 'ok'],
    KEEP_COOKING: ['조금 더', '조금만 더 익혀요', ''],
    RETAKE: ['다시 찍기 ' + Math.min((data.retakeCount ?? 0) + 1, 2) + '/2', retake?.title ?? '사진으로 판단하기 어려워요', ''],
    MEASURE: isCutting
      ? ['사진 확인', '썰기 모양을 확인해 주세요', '']
      : data.check_kind === 'observation' || (data.check_kind == null && session?.reference)
        ? ['사진 확인', '사진에서 보이는 상태예요', '']
        : ['안전 확인', '속까지 익었는지 재 볼까요?', 'lg'],
    ANSWER_QUESTION: ['추가 확인', '확인할 게 하나 있어요', ''],
  }[action] ?? ['결과 확인', '조리 상태를 확인해 주세요', ''];
  const [label, title, tone] = presentation;
  const header = el('div', 'photo-result-heading');
  const badge = el('span', 'photo-result-icon ' + tone);
  badge.innerHTML = '<svg viewBox="0 0 140 130"><use href="#mas"/></svg>';
  badge.setAttribute('aria-hidden', 'true');
  const text = el('div');
  const heading = el('h2', '', title);
  heading.tabIndex = -1;
  text.append(el('span', 'chip ' + tone, label), heading);
  header.append(badge, text);
  const content = [];
  if (data.photo) {
    const photo = el('div', 'pic photo-result-preview');
    setPhoto(photo, data.photo);
    if (photo.firstElementChild) {
      photo.firstElementChild.alt = '촬영한 조리 상태 사진';
      content.push(photo);
    }
  }
  content.push(header);
  const message = action === 'ANSWER_QUESTION' ? data.question?.message ?? data.message : data.message;
  const sections = action === 'MEASURE' ? [
    ['사진에서 보이는 상태', data.sections?.observation],
    ['조리 안내', data.sections?.guidance],
    ['화력 조절', data.sections?.heat_adjustment],
    ['익힘 확인', data.sections?.doneness],
  ].filter(([, body]) => typeof body === 'string' && body.trim()) : [];
  if (sections.length) {
    const card = el('div', 'photo-result-message photo-result-sections');
    const guidance = sections.filter(([label]) => label !== '사진에서 보이는 상태');
    const observation = sections.find(([label]) => label === '사진에서 보이는 상태');
    if (observation) {
      const section = el('section', 'photo-result-section');
      const lines = observation[1].trim().split(/(?<=[.!?。])\s+|\n+/u).filter(Boolean);
      const list = el('ul', '');
      list.append(...lines.map((line) => el('li', '', line)));
      section.append(el('h3', '', observation[0]), list);
      card.append(section);
    }
    if (guidance.length) {
      const section = el('section', 'photo-result-section photo-result-next');
      section.append(el('h3', '', '지금 할 일'));
      for (const [label, body] of guidance) {
        const line = el('p', '');
        if (label !== '조리 안내') line.append(el('b', '', label + ' '));
        line.append(document.createTextNode(body));
        section.append(line);
      }
      card.append(section);
    }
    content.push(card);
  } else if (message) {
    content.push(el('p', 'photo-result-message', message));
  }
  const actions = el('div', 'photo-result-actions');
  const acknowledge = () => sessionAction('photoDone');
  if (action === 'RETAKE') {
    const tips = el('ol', 'photo-tips');
    const tipsForStep = isCutting
      ? ['손질한 재료를 화면 가운데 두세요.', '밝은 곳에서 조각의 모양이 보이도록 가까이 찍어 주세요.']
      : retake?.tips ?? ['음식 전체가 화면 가운데 오게 찍어 주세요.', '밝은 곳에서 다시 찍어 주세요.'];
    for (const tip of tipsForStep) {
      tips.append(el('li', '', tip));
    }
    content.push(tips);
    if (data.retakeCount === 1 && !session?.reference && !isCutting) {
      content.push(el('p', 'mu', '다시 찍어도 확인하기 어려우면 질문이 나올 수 있어요.'));
    }
    actions.append(button('다시 찍기', 'btn', openCamera),
      button('나중에 할게요', 'btn t', () => go(cookingScreen, true)));
  } else if (action === 'ANSWER_QUESTION' && data.question) {
    actions.append(
      button('네, 맞아요', 'btn', () => answerPhoto('yes')),
      button('아니요', 'btn g', () => answerPhoto('no')),
    );
  } else {
    const label = action === 'GO_NEXT' ? '다음 단계로'
      : action === 'MEASURE' ? '확인하고 돌아가기' : '알겠어요';
    actions.append(button(label, 'btn', acknowledge));
  }
  cameraGuide.hidden = true;
  $('b', cameraHeader).textContent = '확인 결과';
  cameraResult.replaceChildren(...content, actions);
  cameraResult.hidden = false;
  cameraResult.scrollTop = 0;
  heading.focus({preventScroll: true});
}

function answerPhoto(answer) {
  run(async (current) => {
    const data = await callFlutter('photoAnswer', {answer});
    if (current()) renderPhotoResult(data);
  });
}

control($('#completion-previous'), () => {
  const task = session?.tasks.at(-1);
  if (task && !busy) {
    renderSession({...session, active: null, shown: task.id, reviewing: true, completionReview: true});
  }
});
on('s11', '홈으로', () => { setPhoto($('#s11 .pic'), null); go('s03'); });
photoControl(textButton('s11', '완성 사진 남기기'), 'camera', (photo) => {
  if (screenId !== 's11' || busy || dialog.open) return;
  const review = (src) => confirmSelectedPhoto(src, '이 사진을 남길까요?', '이 사진 사용하기',
    () => setPhoto($('#s11 .pic'), src));
  if (photo.preview) { review(photo.preview); return; }
  return run(async (current) => {
    const result = await callFlutter('finishPhoto', {source: 'camera'});
    if (current() && result.photo) review(result.photo);
  });
});
control($('#save-cooking-history'), () => {
  if ($('#save-cooking-history').dataset.needsConsent !== 'true') {
    openHistory(true);
    return;
  }
  openDialog('조리 이력 저장 동의', [
    el('p', 'mu', '조리 이력 저장에 동의하면 방금 끝낸 조리를 저장하고 조리 이력에서 다시 볼 수 있어요.'),
    button('동의하고 저장하기', 'btn', () => {
      dialog.close();
      openHistory(true, true);
    }),
    button('나중에 할게요', 'btn g', () => dialog.close()),
  ]);
});
on('s12e', '첫 요리 시작하기', () => go('s03'));

const historyContainer = el('div', 'flow-list');
const historyScreen = screens.get('s12');
$('.chip.ok', historyScreen).after(historyContainer);
$$('.hist', historyScreen).forEach((row) => row.remove());
const historyRecipe = $('.card', historyScreen);
let historyIndex = 0;

function openHistory(save = false, acceptHistory = false) {
  run(async (current) => {
    const result = await callFlutter(save ? 'save' : 'history', {acceptHistory});
    if (!current()) return;
    historyItems = result.items;
    historyIndex = 0;
    renderHistory(save);
  });
}

function renderHistory(saved = false) {
  if (!historyItems.length) { go('s12e', true); return; }
  historyIndex = Math.min(historyIndex, historyItems.length - 1);
  $('.chip.ok', historyScreen).textContent = saved ? '방금 저장했어요' : `저장한 요리 ${historyItems.length}개`;
  historyContainer.replaceChildren(...historyItems.map((item, index) => {
    const choice = button('', 'card hist history-choice', () => {
      historyIndex = index;
      updateHistorySelection();
    });
    const key = dishImage(item.recipes[0]?.label);
    if (key) choice.append(illustration(key));
    choice.append(el('b', '', item.recipes.map((recipe) => recipe.label).join(' · ') || '저장한 조리'),
      el('span', 'mu', new Date(item.savedAt).toLocaleDateString('ko-KR')));
    return choice;
  }));
  updateHistorySelection();
  go('s12');
}

control($('#delete-history'), () => {
  const item = historyItems[historyIndex];
  if (!item?.sessionId || busy) return;
  const title = item.recipes.map((recipe) => recipe.label).join(' · ') || '저장한 요리';
  openDialog(`${title} 기록을 삭제할까요?`, [
    el('p', 'mu', '삭제하면 되돌릴 수 없어요.'),
    button('삭제하기', 'btn', () => {
      dialog.close();
      run(async (current) => {
        const result = await callFlutter('deleteHistory', {sessionId: item.sessionId});
        historyItems = historyItems.filter((entry) => entry.sessionId !== result.sessionId);
        if (current()) renderHistory();
      });
    }),
  ]);
});

function updateHistorySelection() {
  const item = historyItems[historyIndex];
  $('b', historyRecipe).textContent = `${item.recipes.map((recipe) => recipe.label).join(' · ')} 다시 만들기`;
  $('.mu', historyRecipe).textContent = '인원과 취향을 다시 선택할 수 있어요.';
  $$('.history-choice').forEach((choice, index) => choice.setAttribute('aria-pressed', String(index === historyIndex)));
}
on('s12', '같은 메뉴 다시 만들기', () => {
  const item = historyItems[historyIndex];
  if (item?.reference && item.recipes[0]) return openReferencePreferences(item.recipes[0], 's12');
  preferenceGuide = null;
  selected = item?.recipes ?? [];
  if (selected.length) preferences();
  else go('s03');
});

const backTargets = {
  s01: () => 'login',
  s02: () => kitchenReturn,
  s02f: () => 's02',

  s03i: () => 's03',
  s03r: () => 's03',
  s03rs: () => photoReturn,
  s03k: () => 's03',
  s03c: () => recipeRetryScreen,
  s04: () => preferenceGuide?.menuScreen ?? 's03',
  s05: () => 's03',
  s06: () => session?.local ? 's03c' : session?.reference && !referenceGuide ? 's03' : 's04',
  s07: () => 's03',
  s12: () => 'profile',
  s12e: () => 'profile',
  'external-recipes': () => 'profile',
  'external-recipe': () => 'external-recipes',

};
for (const [id, target] of Object.entries(backTargets)) {
  const screen = screens.get(id);
  const back = button('', 'screen-back', () => {
    if (busy) return;
    if (isCookingScreen(id) && session?.completionReview) returnToCompletion();
    else if (isCookingScreen(id)) confirmLeaveCooking(() => go(target(), true));
    else go(target(), true);
  });
  back.innerHTML = '<svg aria-hidden="true"><use href="#d1-back"/></svg>';
  back.setAttribute('aria-label', '뒤로 가기');
  if (isCookingScreen(id)) {
    ($('.cooking-topbar', screen) ?? $('.scr', screen)).prepend(back);
    continue;
  }
  const heading = el('header', 'page-head');
  const title = el('b', '', ({
    s01: '동의·권한', s02: '우리 집 가전', s03i: '분석 중', s03r: '다시 촬영',
    s03k: '재료 확인', s03c: '메뉴 확인', s04: '취향 설정',
    'external-recipes': '웹·영상 레시피', 'external-recipe': '레시피 상세',
    s05: '계획 생성', s06: '맞춤 레시피', s12: '조리 이력', s12e: '조리 이력',
  })[id] ?? '');
  heading.append(back, title);
  if (id === 's06') heading.append(planToolsButton);
  $('.ph', screen).prepend(heading);
}

show('s00');
let checkingLogin = true;
let splashElapsed = false;
function enterApp() {
  splashElapsed = true;
  if (screenId === 's00' && !checkingLogin) go('login', true);
}

const splash = $('.splash');
control(splash, enterApp);
setTimeout(enterApp, 2100);
// Let the host check for a pending login on every launch. A cached app shell
// may not pass a hint, even when the provider has already returned a result.
let loginOverlay;
const loginLoadingTimer = setTimeout(() => {
  splash.style.visibility = 'hidden';
  loginOverlay = showRequestLoading();
}, 150);
void run(async (current) => {
  const result = await callFlutter('resumeLogin');
  if (current() && result?.loggedIn) finishLogin(result, true);
}, {failed: 'login', showSpinner: false}).finally(() => {
  clearTimeout(loginLoadingTimer);
  loginOverlay?.remove();
  splash.style.visibility = '';
  checkingLogin = false;
  if (splashElapsed) enterApp();
});
