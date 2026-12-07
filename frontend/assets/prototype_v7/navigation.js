const screens = new Map([...document.querySelectorAll('.scrn')].map((node) => [node.id, node]));
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const flash = $('#flash');
const dialog = $('#app-dialog');
const shared = new URLSearchParams(location.search).get('shared');
let sharedPending = Boolean(shared);
let screenId;
let screenRevision = 0;
let noticeTimer;
let busy = false;
let appliances = [];
let hasActiveSession = false;
let chosenAppliances = new Set();
let photoKind = 'ingredients_photo';
let photoReturn = 's03';
let menuPhoto;
let ingredients = [];
let uncertain = [];
let selected = [];
let servings = 2;
let spicy = 'normal';
let salt = 'low';
let session;
let cookingScreen = 's07';
let voicePlaying = false;
let voiceRun = 0;
let historyItems = [];
let referenceGuide;
let referenceSpeech = 0;
let referenceReady = false;
let videoReturn = 's07';
let applianceReturn = 's07';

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

function show(id) {
  if (!screens.has(id)) return;
  if (screenId === 'reference-guide' && id !== screenId) {
    void stopReferenceVoice().catch(() => {});
  }
  if (dialog.open) dialog.close();
  flash.classList.remove('on');
  screenRevision++;
  screenId = id;
  for (const [key, node] of screens) {
    node.classList.toggle('on', key === id);
    node.inert = key !== id;
  }
  const content = $('.scr', screens.get(id));
  if (content) content.scrollTop = 0;
  document.title = `원샷원쿡 · ${screens.get(id).dataset.cap}`;
}

const visited = new Set(['s00', 's00w']);
function go(id, replace = false) {
  if (screenId === id) return;
  visited.add(id);
  show(id);
  if (replace) location.replace(`#${id}`);
  else location.hash = id;
}

window.addEventListener('hashchange', () => {
  const id = location.hash.slice(1) || 's00w';
  if (visited.has(id) && id !== screenId) show(id);
});

async function run(operation, { loading, failed } = {}) {
  if (busy) {
    notice('진행 중인 요청을 기다려 주세요.');
    return;
  }
  if (loading) go(loading);
  busy = true;
  const revision = screenRevision;
  try {
    await operation(() => revision === screenRevision);
  } catch (error) {
    if (revision === screenRevision) {
      if (failed) go(failed, true);
      notice(error.message || '다시 시도해 주세요.');
    }
  } finally {
    busy = false;
  }
}

function openDialog(title, children) {
  const header = el('div', 'hd', title);
  header.id = 'dialog-title';
  dialog.replaceChildren(header, ...children, button('취소', 'btn t', () => dialog.close()));
  if (!dialog.open) dialog.showModal();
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

on('s00w', '시작하기', () => go('s01'));
on('s01', '동의하고 시작', () => {
  if (!$('#privacy').checked) { notice('개인정보 처리에 동의해 주세요.'); return; }
  run(async (current) => {
    const result = await callFlutter('consent', {
      privacy: true, history: $('#history-consent').checked, testPhoto: $('#photo-consent').checked,
    });
    if (!current()) return;
    appliances = result.appliances;
    hasActiveSession = result.hasActiveSession;
    chosenAppliances = new Set(appliances);
    renderKitchen();
    go('s02');
  });
});

function renderKitchen() {
  const screen = screens.get('s02');
  const cards = $$('.card.li', screen);
  const names = { app_ind_01: 'LG 디오스 인덕션', app_oven_01: 'LG 디오스 광파오븐' };
  for (let i = 0; i < cards.length; i++) {
    const id = appliances[i];
    const card = cards[i];
    card.hidden = !id;
    if (id) {
      $('b', card).textContent = names[id] ?? '등록된 조리 가전';
      $('.mu', card).textContent = '계정에 등록된 가전';
      $('.ck', card).classList.toggle('off', !chosenAppliances.has(id));
      card.setAttribute('aria-pressed', String(chosenAppliances.has(id)));
    }
  }
  $('.hd', screen).textContent = appliances.length ? '우리 집 주방을 불러왔어요' : '연동된 가전이 없어요';
  $('.scr > .mu:first-of-type', screen)?.removeAttribute('hidden');
  const descriptions = $$('.scr > .mu', screen);
  descriptions[0].textContent = appliances.length ? '사용할 가전을 선택해 주세요.' : '가전 연결 없이도 조리 계획을 만들 수 있어요.';
  descriptions.at(-1).hidden = true;
  $('.chip.ok', screen).textContent = `${chosenAppliances.size}개 선택됨`;
  $('.ft .btn', screen).textContent = chosenAppliances.size ? '이 가전으로 할게요' : '가전 없이 계속';
}

$$('#s02 .card.li').forEach((card, index) => control(card, () => {
  const id = appliances[index];
  if (!id) return;
  if (chosenAppliances.has(id)) chosenAppliances.delete(id);
  else chosenAppliances.add(id);
  renderKitchen();
}));
control($('#s02 .ft .btn'), () => {
  go('s03');
  if (sharedPending) { sharedPending = false; askVideo(shared); }
});
on('s02f', '다시 불러오기', () => go('s02'));
on('s02f', 'ThinQ 앱 열기', () => notice('ThinQ 앱을 직접 열어 연결 상태를 확인해 주세요.'));

const menuCards = $$('#s03 .card');
control(menuCards[0], () => askVideo(''));
control(menuCards[1], () => photoSources('dish_photo', 's03'));
control(menuCards[2], () => photoSources('ingredients_photo', 's03'));
control(menuCards[3], askName);
$('b', menuCards[4]).textContent = '조리 이력';
$('.mu', menuCards[4]).textContent = '저장한 요리 보기';
$('.chip', menuCards[4]).textContent = '보기';
control(menuCards[4], () => {
  if (hasActiveSession) {
    openDialog('진행 중인 조리가 있어요', [
      button('이어 하기', 'btn', () => { dialog.close(); sessionAction('resume'); }),
      button('저장한 요리 보기', 'btn g', () => { dialog.close(); openHistory(); }),
    ]);
  } else openHistory();
});

function askVideo(value) {
  inputDialog('영상 링크', '유튜브·인스타그램 영상 링크', value, (link) => {
    setPhoto($('#s03i .pic'), null);
    $('#s03i .hd').textContent = '영상 속 메뉴를 찾고 있어요';
    run(async (current) => {
      const result = await callFlutter('link', { value: link });
      if (!current()) return;
      if (!result.recipes.length) go('s03', true);
      showRecipes(result.recipes, { source: 'video', replace: true });
    }, { loading: 's03i', failed: 's03' });
  }, 2048);
}

function askName() {
  inputDialog('메뉴 이름', '만들고 싶은 요리', '', (name) => {
    run(async (current) => {
      const result = await callFlutter('search', { value: name });
      if (!current()) return;
      if (result.recipes.length) showRecipes(result.recipes, { source: 'name' });
      else openDialog('조리 계획에 사용할 메뉴를 찾지 못했어요', [
        button('기준 레시피 검색', 'btn', () => referenceRecipes(name)),
      ]);
    });
  }, 100);
}

function photoSources(kind, from) {
  photoKind = kind;
  photoReturn = from;
  $('#s03rs .sheet > b').textContent = from === 's03' ? '사진 선택' : '새 사진 선택';
  setPhoto($('#s03rs .pic'), from === 's03' ? null : menuPhoto);
  go('s03rs');
}

function setPhoto(container, src) {
  if (!container) return;
  $('.actual-photo', container)?.remove();
  for (const icon of $$(':scope > svg', container)) icon.hidden = Boolean(src);
  if (!src || !/^data:image\/(jpeg|png|webp);base64,/.test(src)) return;
  const img = el('img', 'actual-photo');
  img.alt = '선택한 사진';
  img.src = src;
  container.prepend(img);
}

photoControl(textButton('s03rs', '지금 다시 찍기'), 'camera', analyzePhoto);
photoControl(textButton('s03rs', '앨범에서 고르기'), 'gallery', analyzePhoto);
on('s03rs', '취소', () => go(photoReturn, true));
on('s03i', '다른 사진으로 바꾸기', () => {
  if (busy) { notice('지금 사진을 분석하고 있어요.'); return; }
  photoSources(photoKind, 's03i');
});
on('s03r', '새 사진 선택', () => photoSources(photoKind, 's03r'));
on('s03r', '사진 없이 재료 직접 입력', () => {
  if (photoKind === 'dish_photo') { askName(); return; }
  ingredients = [];
  uncertain = [];
  renderIngredients();
  go('s03k');
});

const retakeRows = $$('#s03r .tip .li').map((row) => row.cloneNode(true));
async function analyzePhoto(file) {
  if (busy) { notice('먼저 진행 중인 요청을 기다려 주세요.'); return; }
  menuPhoto = file.preview;
  setPhoto($('#s03i .pic'), menuPhoto);
  $('#s03i .hd').textContent = photoKind === 'dish_photo' ? '사진 속 메뉴를 찾고 있어요' : '사진 속 재료를 찾고 있어요';
  run(async (current) => {
    const result = await callFlutter('photoMenu', { kind: photoKind, source: file.source, bytes: file.bytes, name: file.name });
    if (!current()) return;
    if (result.cancelled) { go('s03rs', true); return; }
    menuPhoto = result.photo ?? file.preview;
    if (result.retake || (photoKind === 'dish_photo' && !result.recipes.length)) {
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
      uncertain = result.uncertain;
      renderIngredients();
      go('s03k', true);
    } else showRecipes(result.recipes, { source: 'dish_photo', replace: true });
  }, { loading: 's03i', failed: 's03rs' });
}

const uncertainTemplate = $('#s03k .uns').cloneNode(true);
const uncertainAnchor = document.createComment('uncertain ingredients');
$('#s03k .uns').replaceWith(uncertainAnchor);
function renderIngredients() {
  setPhoto($('#s03k .pic'), menuPhoto);
  $('#s03k .hd').textContent = ingredients.length ? `재료 ${ingredients.length}개를 찾았어요` : '재료를 입력해 주세요';
  $('#s03k .ing').replaceChildren(...ingredients.map((name) => {
    const item = el('span', '', name);
    const remove = button('✕', 'remove-ingredient', () => {
      ingredients = ingredients.filter((value) => value !== name);
      renderIngredients();
    });
    remove.setAttribute('aria-label', `${name} 삭제`);
    item.append(remove);
    return item;
  }));
  $$('#s03k .uns').forEach((row) => row.remove());
  const chips = $$('#s03k .scr > .chip');
  chips[0].hidden = ingredients.length === 0;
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
$('#ingredient-name').addEventListener('keydown', (event) => { if (event.key === 'Enter') addIngredient(); });
on('s03k', '이 재료로 메뉴 추천받기', () => run(async (current) => {
  const {items} = await callFlutter('recommend', { ingredients });
  if (!current()) return;
  if (!items.length) {
    notice('이 재료와 일치하는 기준 레시피가 없어요. 재료를 더 입력해 주세요.');
    return;
  }
  showRecipes(items.map((recipe) => ({
    id: recipe.recipe_id, label: recipe.title, missing: recipe.missing, reference: recipe,
  })), { source: 'ingredients' });
}));

const recipeChoices = el('div', 'flow-list');
$('#s03c .sheet .hd').after(recipeChoices);
const referenceLookup = button('기준 레시피 보기', 'btn t', () => {
  if (selected[0]) referenceRecipes(selected[0].label);
});
recipeChoices.after(referenceLookup);
const additionalSlot = $('#s03c .sheet .card');
let candidates = [];
let recipeSource;
const acceptRecipe = textButton('s03c', '맞아요');
const addRecipe = textButton('s03c', '음식 더 추가하기');
const referenceBackToIngredients = button('재료 수정', 'btn t', () => go('s03k', true));
acceptRecipe.parentElement.after(referenceBackToIngredients);

function showRecipes(recipes, { source, replace = false }) {
  if (!recipes.length) { notice('메뉴 후보를 찾지 못했어요. 다른 사진이나 메뉴 이름으로 시도해 주세요.'); return; }
  recipeSource = source;
  candidates = recipes;
  selected = [recipes[0]];
  renderRecipes();
  go('s03c', replace);
}

function renderRecipes() {
  const recommended = recipeSource === 'ingredients';
  acceptRecipe.parentElement.hidden = recommended;
  referenceBackToIngredients.hidden = !recommended;
  addRecipe.parentElement.hidden = recommended;
  if (recommended) {
    $('#s03c .sheet .hd').textContent = '기준 레시피 추천';
    referenceLookup.hidden = true;
    recipeChoices.replaceChildren(...candidates.map((item) => {
      const choice = button(item.label, 'btn g recipe-choice', () =>
        showReferenceRecipe(item.reference, () => dialog.close(), choice));
      if (item.missing?.length) {
        choice.append(el('span', 'mu', `부족한 재료 · ${item.missing.join(', ')}`));
      }
      return choice;
    }));
    return;
  }
  const label = selected[0].label;
  const heading = recipeSource === 'dish_photo' ? `${label} 맞나요?`
    : recipeSource === 'name' ? `${label}, 이 메뉴로 할까요?`
    : `${label} 어때요?`;
  $('#s03c .sheet .hd').textContent = heading;
  acceptRecipe.textContent = recipeSource === 'dish_photo' ? '맞아요' : '이 메뉴로 할게요';
  referenceLookup.hidden = false;
  recipeChoices.replaceChildren(...candidates.filter((item) => item.id !== selected[0].id).map((item) => {
    const choice = button(item.label, 'btn g', () => {
      selected = [item, ...selected.slice(1).filter((recipe) => recipe.id !== item.id)];
      renderRecipes();
    });
    return choice;
  }));
  const missing = selected[0].missing ?? [];
  if (missing.length) recipeChoices.prepend(el('div', 'mu', `부족한 재료 · ${missing.join(', ')}`));
  additionalSlot.hidden = selected.length < 2;
  if (selected[1]) {
    $('b', additionalSlot).textContent = selected[1].label;
    $('.mu', additionalSlot).textContent = '선택한 메뉴';
  }
}

control(additionalSlot, () => { selected = selected.slice(0, 1); renderRecipes(); }, '추가한 메뉴 빼기');
control(acceptRecipe, () => {
  if (selected.length) preferences();
});
on('s03c', '다시 입력', () => go('s03'));
on('s03c', '음식 더 추가하기', () => run(async (current) => {
  const result = await callFlutter('catalog');
  if (!current()) return;
  const extra = result.recipes.filter((item) => item.id !== selected[0].id);
  openDialog('같이 만들 음식', extra.length ? extra.map((item) => button(item.label, 'btn g', () => {
    selected = [selected[0], item];
    dialog.close();
    renderRecipes();
  })) : [el('p', 'mu', '추가할 메뉴가 없어요.')]);
}));

function preferences() {
  const cards = $$('#s04 .card');
  $('b', cards[1]).textContent = selected[0].label;
  cards[2].hidden = !selected[1];
  if (selected[1]) {
    $('b', cards[2]).textContent = selected[1].label;
    $('.mu', cards[2]).textContent = '함께 조리 계획에 포함돼요.';
  }
  $('#s04 .chip').textContent = '인원과 입맛을 선택해 주세요';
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

on('s04', '레시피 만들기', () => {
  const plan = {
    recipes: selected.map((item) => item.id), appliances: [...chosenAppliances], servings, spicy, salt,
  };
  $('#planning-preferences').textContent = `${plan.servings}인분 · 맵기 ${preferenceLabels.spicy[plan.spicy]} · 짠맛 ${preferenceLabels.salt[plan.salt]}`;
  return run(async (current) => {
    const result = await callFlutter('createPlan', plan);
    if (current()) renderSession(result, true);
  }, { loading: 's05', failed: 's04' });
});
$('#s05 .scr > .mu').textContent = '서버에서 조리 계획을 만들고 있어요.';
const editPlanButton = textButton('s06', '취향 수정');
control(editPlanButton, () => {
  if (referenceReady) {
    referenceReady = false;
    go(referenceGuide.menuScreen);
  } else preferences();
});
const planStartButton = textButton('s06', '조리 시작');
control(planStartButton, startFromPlan);
const timelineMock = $$('#s06 .card').map((card) => [...card.childNodes].map((node) => node.cloneNode(true)));

function isConnectionTestPlan(data) {
  return Boolean(data?.tasks.length) && data.tasks.every(
    (task) => task.label.trim() === '연결 테스트용 확인 단계',
  );
}

function startFromPlan() {
  if (referenceReady) {
    referenceGuide.position = 0;
    renderReferenceGuide();
    go('reference-guide');
    void readReferenceStep();
    return;
  }
  if (!isConnectionTestPlan(session)) return sessionAction('start');
  const recipes = session.recipes;
  if (recipes.length === 1) return referenceRecipes(recipes[0].label);
  openDialog('따라 할 메뉴를 선택해 주세요', recipes.map((recipe) =>
    button(recipe.label, 'btn g', () => referenceRecipes(recipe.label))));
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

function renderTimeline(data, reference = false) {
  const cards = $$('#s06 .card');
  const title = data.recipes.map((recipe) => recipe.label).join(' · ');
  const heading = $('#s06 .hd');
  heading.replaceChildren(document.createTextNode(title), document.createElement('br'),
    document.createTextNode(reference ? '기준 레시피' : '맞춤 레시피 · 타임라인'));
  const connectionTest = !reference && isConnectionTestPlan(data);
  planStartButton.textContent = connectionTest ? '기준 레시피로 조리 시작' : '조리 시작';
  editPlanButton.textContent = reference ? '메뉴 다시 선택' : '취향 수정';
  editPlanButton.hidden = connectionTest && data.state === 'cooking';
  if (connectionTest) {
    cards.forEach((card, index) => card.replaceChildren(...timelineMock[index].map((node) => node.cloneNode(true))));
    cards[0].append(el('div', 'mu', '시안 예시 · 실제 조리 순서는 기준 레시피를 선택해 확인할 수 있어요.'));
    return;
  }
  const summary = el('div', 'timeline-summary');
  summary.append(el('b', '', '요리 순서'), el('span', 'mu', reference ? '원본 레시피 순서' : '서버 조리 순서'));
  const axis = el('div', 'axis');
  axis.append(el('span', '', '시작'), el('span', '', '완성'));
  cards[0].replaceChildren(summary, ...groupTasks(data).map((recipe) => {
    const lane = el('div', 'lane', recipe.label);
    const track = el('div', 'trk');
    const label = el('b', 'full-track', `${recipe.tasks.length}단계`);
    track.append(label);
    lane.append(track);
    return lane;
  }), axis);
  cards[1].replaceChildren(...data.tasks.map((task, index) => {
    const row = el('div', 'li');
    row.append(el('span', 'ck off', String(index + 1)), el('span', '', task.label));
    return row;
  }));
  cards[2].replaceChildren(...data.recipes.map((recipe) =>
    button(`${recipe.label} 기준 레시피 보기`, 'btn t', () => referenceRecipes(recipe.label))));
}

function referenceRecipes(query) {
  if (dialog.open) dialog.close();
  run(async (current) => {
    const {items} = await callFlutter('referenceRecipes', {query});
    if (!current()) return;
    showReferenceChoices(`${query} 기준 레시피`, items, '검색된 기준 레시피가 없어요.');
  });
}

function showReferenceChoices(title, items, empty) {
  const back = () => showReferenceChoices(title, items, empty);
  openDialog(title, items.length
    ? items.map((recipe) => button(recipe.title, 'btn g', () => showReferenceRecipe(recipe, back)))
    : [el('div', 'mu', empty)]);
}

function referenceSteps(recipe) {
  return (recipe.steps ?? []).map((step, index) => ({...step, index}))
    .filter((step) => typeof step.instruction === 'string' && step.instruction.trim())
    .sort((a, b) => (a.seq ?? a.index + 1) - (b.seq ?? b.index + 1));
}

function selectReferenceRecipe(recipe, menuScreen) {
  const steps = referenceSteps(recipe);
  if (!recipe.recipe_id || !steps.length) {
    notice('이 레시피의 조리 단계를 찾지 못했어요.');
    return;
  }
  referenceGuide = { recipe, steps, position: 0, from: 's06', menuScreen };
  referenceReady = true;
  renderTimeline({
    recipes: [{id: recipe.recipe_id, label: recipe.title}],
    tasks: steps.map((step) => ({recipeId: recipe.recipe_id, label: step.instruction})),
  }, true);
  if (dialog.open) dialog.close();
  go('s06');
}

function showReferenceRecipe(recipe, back, trigger) {
  const ingredients = (recipe.ingredients ?? []).filter((item) => item.name);
  const steps = referenceSteps(recipe);
  const children = [];
  if (recipe.recipe_id && steps.length) children.push(button('이 레시피 따라 하기', 'btn', () =>
    selectReferenceRecipe(recipe, screenId === 's03c' ? 's03c' : 's03')));
  if (recipe.missing?.length) children.push(
    el('div', 'mu', `부족한 재료 · ${recipe.missing.join(', ')}`),
  );
  if (ingredients.length) children.push(el('b', '', '재료'), ...ingredients.map((item) =>
    el('div', 'mu', [item.name, item.amount_text].filter(Boolean).join(' · '))));
  if (steps.length) children.push(el('b', '', '조리 순서'), ...steps.map((item, i) =>
    el('div', 'card', `${i + 1}. ${item.instruction}`)));
  if (recipe.source?.name) children.push(el('div', 'mu', `출처 · ${recipe.source.name}`));
  children.push(button('목록으로', 'btn t', back));
  openDialog(recipe.title, children);
  if (trigger) dialog.addEventListener('close', () => {
    if (screenId === 's03c') trigger.focus({preventScroll: true});
  }, {once: true});
  dialog.scrollTop = 0;
}

const referenceScreen = screens.get('reference-guide');
referenceScreen.append(screens.get('s07').firstElementChild.cloneNode(true));
const referenceBack = button('←', 'btn t reference-back', () => go(referenceGuide.from, true));
referenceBack.setAttribute('aria-label', '기준 레시피로 돌아가기');
$('.sb', referenceScreen).prepend(referenceBack);
const [referencePrevious, referenceRead, referenceNext] = $$('.ctl button', referenceScreen);
$('.step', referenceScreen).setAttribute('aria-live', 'polite');
const referenceSource = el('div', 'mu reference-source');
$('.step', referenceScreen).after(referenceSource);

function renderReferenceGuide() {
  const {recipe, steps, position} = referenceGuide;
  const finished = position === steps.length;
  const current = steps[position];
  $('.pic .chip', referenceScreen).textContent = recipe.title;
  referenceSource.textContent = recipe.source?.name ? `기준 레시피 · ${recipe.source.name}` : '기준 레시피';
  const row = el('div', 't');
  row.append(el('span', '', '전체 진행'), el('span', '', `${position} / ${steps.length}`));
  const mini = el('div', 'mini', recipe.title);
  mini.append(meter(position, steps.length), el('span', '', finished ? '완료' : `${position + 1}/${steps.length}`));
  $('.prg', referenceScreen).replaceChildren(row, meter(position, steps.length), mini);
  $('.step', referenceScreen).textContent = current?.instruction ?? '모든 조리 단계를 완료했어요.';
  referencePrevious.disabled = position === 0 || finished;
  referenceRead.disabled = finished;
  $('.pp', referenceScreen).disabled = finished;
  referenceNext.textContent = finished ? '돌아가기' : position === steps.length - 1 ? '조리 완료' : '다음';
  $('.vp .bar i', referenceScreen).style.width = '0%';
  $$('.vp div > span', referenceScreen)[1].textContent = '';
  renderVoice(referenceScreen, false, '음성 안내 재생');
}

let referenceReading = false;
async function readReferenceStep() {
  const {recipe, steps, position} = referenceGuide;
  const current = steps[position];
  if (!current) return;
  const revision = ++referenceSpeech;
  referenceReading = true;
  renderVoice(referenceScreen, true, '음성 안내 듣는 중');
  try {
    const result = await callFlutter('speakReference', {recipeId: recipe.recipe_id, stepIndex: current.index});
    if (revision === referenceSpeech && result.voice) notice(result.voice);
  } catch (error) {
    if (revision === referenceSpeech) notice(error.message);
  } finally {
    if (revision === referenceSpeech) {
      referenceReading = false;
      renderVoice(referenceScreen, false, '음성 안내 재생');
    }
  }
}

async function stopReferenceVoice() {
  referenceSpeech++;
  referenceReading = false;
  renderVoice(referenceScreen, false, '음성 안내 재생');
  await callFlutter('stopVoice');
}

referenceRead.addEventListener('click', readReferenceStep);
referencePrevious.addEventListener('click', () => {
  referenceGuide.position--;
  renderReferenceGuide();
  void readReferenceStep();
});
referenceNext.addEventListener('click', () => {
  if (referenceGuide.position === referenceGuide.steps.length) {
    go(referenceGuide.from, true);
    return;
  }
  referenceGuide.position++;
  renderReferenceGuide();
  if (referenceGuide.position < referenceGuide.steps.length) void readReferenceStep();
  else void stopReferenceVoice().catch(() => {});
});
control($('.pp', referenceScreen), () => {
  if (referenceReading) void stopReferenceVoice().catch((error) => notice(error.message));
  else void readReferenceStep();
});
function openReferencePhoto() {
  return run(async (current) => {
    await stopReferenceVoice();
    const data = await callFlutter('referencePhoto');
    if (current() && data.photo) {
      const photo = el('img', 'reference-photo');
      photo.src = data.photo;
      photo.alt = '방금 촬영한 조리 사진';
      openDialog('촬영한 사진 확인', [photo, el('p', 'mu', '기준 레시피 모드에서는 촬영한 사진을 화면에서 확인할 수 있어요.')]);
    }
  });
}
const [referencePhoto, referenceVideo, referenceAppliance] = $$('.sub3 button', referenceScreen);
control(referencePhoto, openReferencePhoto);
control(referenceVideo, () => openVideo('reference-guide'));
control(referenceAppliance, () => openApplianceSettings('reference-guide'));
control($('.micbar', referenceScreen), async () => {
  let command;
  await run(async (current) => {
    await stopReferenceVoice();
    const data = await callFlutter('listenReference');
    if (!current()) return;
    command = data.command;
    if (data.voice) notice(data.voice);
  });
  if (command === 'next') referenceNext.click();
  if (command === 'previous') referencePrevious.click();
  if (command === 'repeat') referenceRead.click();
  if (command === 'photo') referencePhoto.click();
});

function renderSession(data, replace = false) {
  const previousStep = session?.shown;
  referenceReady = false;
  session = data;
  hasActiveSession = !['finished', 'saved', 'cancelled'].includes(data.state);
  if (data.recipes.length) selected = data.recipes;
  if (data.state === 'ready' || (data.state === 'cooking' && isConnectionTestPlan(data))) {
    renderTimeline(data);
    go('s06', replace);
    return;
  }
  if (data.state === 'finished' || data.state === 'saved') {
    $('#s11 .hd').textContent = `${data.recipes.map((recipe) => recipe.label).join(' · ')} 완성!`;
    const values = $$('#s11 dd');
    values[0].textContent = data.elapsedMinutes == null ? '—' : `${data.elapsedMinutes}분`;
    values[1].textContent = `${data.tasks.filter((task) => task.state === 'done').length}단계 완료`;
    for (const node of [values[1].previousElementSibling, values[2].previousElementSibling,
      values[3].previousElementSibling, values[4].previousElementSibling, values[5].previousElementSibling]) {
      if (node === values[1].previousElementSibling) node.textContent = '조리 진행';
      else { node.hidden = true; node.nextElementSibling.hidden = true; }
    }
    const save = textButton('s11', '저장하기');
    save.disabled = !data.canSave;
    $('#history-consent-note')?.remove();
    if (!data.canSave) {
      const note = el('div', 'mu', '조리 이력 저장에 동의하면 저장할 수 있어요.');
      note.id = 'history-consent-note';
      $('#s11 .scr').append(note);
    }
    go('s11', replace);
    return;
  }
  if (data.state !== 'cooking') { notice('현재 조리 상태를 다시 확인해 주세요.'); return; }
  const task = data.tasks.find((item) => item.id === data.shown);
  const readyToFinish = !data.active && data.tasks.length && data.tasks.every((item) => item.state === 'done');
  const done = data.tasks.filter((item) => item.state === 'done').length;
  const showTip = /카레.*(?:풀어|저어)/.test(task?.label ?? '');
  cookingScreen = showTip ? 's07t' : 's07';
  const viewport = screens.get(cookingScreen);
  const progress = $('.prg', viewport);
  const totals = el('div', 't');
  totals.append(el('span', '', '전체 진행'), el('span', '', `${done} / ${data.tasks.length}`));
  progress.replaceChildren(totals, meter(done, data.tasks.length), ...groupTasks(data).map((recipe) => {
    const count = recipe.tasks.filter((item) => item.state === 'done').length;
    const row = el('div', 'mini', recipe.label);
    row.append(meter(count, recipe.tasks.length), el('span', '', `${count}/${recipe.tasks.length}`));
    return row;
  }));
  $('.step', viewport).textContent = readyToFinish ? '모든 조리 단계를 완료했어요.' : task?.label ?? '현재 단계를 확인해 주세요.';
  const chip = $('.pic .chip', viewport);
  chip.textContent = data.reviewing ? '이전 설명' : data.recipes.find((recipe) => recipe.id === task?.recipeId)?.label ?? '조리 중';
  const previous = $('.ctl button:first-child', viewport);
  previous.disabled = data.tasks.findIndex((item) => item.id === data.shown) <= 0;
  $('.ctl button:nth-child(2)', viewport).disabled = !task;
  $('.ctl button:last-child', viewport).textContent = readyToFinish ? '조리 완료' : '다음';
  $('.sub3 button:first-child', viewport).disabled = !data.active || data.reviewing;
  const player = $('.vp', viewport);
  if (player) {
    $('.bar i', player).style.width = '0%';
    const times = $$('.vp div > span', viewport);
    if (times[1]) times[1].textContent = '';
    renderVoice(viewport, false, '음성 안내 재생');
  }
  go(cookingScreen, replace);
  if (task && data.shown !== previousStep) void speak();
}

function sessionAction(action) {
  return run(async (current) => {
    const data = await callFlutter(action);
    if (current()) renderSession(data);
  });
}

for (const id of ['s07', 's07t']) {
  on(id, '사진 확인', openCamera);
  on(id, '영상 보기', () => openVideo(cookingScreen));
  on(id, '가전 설정', () => openApplianceSettings(cookingScreen));
  on(id, '이전', () => sessionAction('previous'));
  on(id, '다시 듣기', speak);
  on(id, '다음', () => sessionAction(session?.active ? 'next' : 'finish'));
}

function renderVoice(screen, active, label) {
  const play = $('.pp', screen);
  if (!play) return;
  play.setAttribute('aria-label', active ? '음성 안내 멈추기' : '음성 안내 재생');
  $('use', play).setAttribute('href', active ? '#i-pause' : '#i-play');
  play.nextElementSibling.querySelector('span').textContent = label;
}

async function stopVoice() {
  if (!voicePlaying) return;
  voiceRun++;
  voicePlaying = false;
  renderVoice(screens.get(cookingScreen), false, '음성 안내 재생');
  await callFlutter('stopVoice');
}

async function speak() {
  const screen = screens.get(cookingScreen);
  const runId = ++voiceRun;
  voicePlaying = true;
  renderVoice(screen, true, '음성 안내 듣는 중');
  try {
    const data = await callFlutter('speak');
    if (voiceRun === runId && data.voice) notice(data.voice, 1800);
  } catch (error) { if (voiceRun === runId) notice(error.message); }
  finally {
    if (voiceRun === runId) { voicePlaying = false; renderVoice(screen, false, '음성 안내 재생'); }
  }
}
control($('#s07 .pp'), () => {
  if (voicePlaying) void stopVoice().catch((error) => notice(error.message));
  else void speak();
});
control($('#s07 .micbar'), async () => {
  let camera = false;
  await run(async (current) => {
    await stopVoice();
    const data = await callFlutter('listen');
    if (!current()) return;
    if (data.progress) renderSession(data.progress);
    camera = data.camera;
    if (data.voice) notice(data.voice);
  });
  if (camera) openCamera();
});
document.addEventListener('oneCookVoice', (event) => {
  if (['s07', 's07t', 'reference-guide'].includes(screenId)) notice(event.detail);
});

const videoSheet = $('#s07v .sheet');
const videoInfo = $('.mu', videoSheet);
function openVideo(from) {
  videoReturn = from;
  if (videoInfo) videoInfo.textContent = '시안 예시 · 연결된 참고 영상이 없어요.';
  go('s07v');
}
videoSheet.append(button('닫기', 'btn t', () => go(videoReturn, true)));
$('#s07v .dim').addEventListener('click', (event) => {
  if (event.target === event.currentTarget) go(videoReturn, true);
});
on('s07b', '광파오븐 설정하기', () => openApplianceSettings(cookingScreen));
function openApplianceSettings(from) {
  applianceReturn = from;
  const screen = screens.get('s08');
  $('.hd', screen).textContent = '가전 설정 · 시안 예시';
  if (!$('#appliance-note')) {
    const note = el('div', 'card', '현재 가전에서 직접 설정할 수 있어요.');
    note.id = 'appliance-note';
    $('.scr', screen).append(note);
  } else $('#appliance-note').hidden = false;
  go('s08');
}
on('s08', '승인하고 보내기', () => notice('가전 원격 전송은 연결되지 않았어요. 가전에서 직접 설정해 주세요.'));
on('s08', '직접 설정할게요', () => {
  $('#s08s .hd').textContent = '가전 앞에서 직접 설정해 주세요';
  $$('#s08s .scr > .mu, #s08s .scr > .card').forEach((node) => { node.hidden = true; });
  go('s08s');
});
on('s08s', '시작했어요', () => go(applianceReturn));

control($('#s09 .shut'), checkCookingPhoto, '카메라 열기');
const cameraBack = button('←', 'btn t camera-back', () => { if (!busy) go(cookingScreen, true); });
cameraBack.setAttribute('aria-label', '조리 화면으로 돌아가기');
$('#s09 .ph > div:nth-child(2)').prepend(cameraBack);
function openCamera() {
  setPhoto($('#s09 .vf'), null);
  const badges = $$('#s09 .ph > div > .chip');
  badges.forEach((badge, index) => {
    badge.hidden = !session?.recipes[index];
    if (session?.recipes[index]) badge.textContent = session.recipes[index].label;
  });
  $('#s09 .vf > div:last-child').textContent = '음식이나 조리 도구가 화면 가운데에 오도록 찍어 주세요.';
  go('s09');
  checkCookingPhoto();
}
async function checkCookingPhoto() {
  if (busy) { notice('사진을 확인하고 있어요.'); return; }
  run(async (current) => {
    await stopVoice();
    const data = await callFlutter('photoTask');
    if (!current()) return;
    if (data.cancelled) go(cookingScreen, true);
    else renderPhotoResult(data);
  });
}

function renderPhotoResult(data) {
  if (data.photo) setPhoto($('#s09 .vf'), data.photo);
  switch (data.next_action) {
    case 'RETAKE':
      $('#s10re .hd').textContent = data.message;
      $$('#s10re .scr > .mu').forEach((node) => { node.hidden = true; });
      $('#s10re .card').hidden = true;
      go('s10re');
      break;
    case 'ANSWER_QUESTION':
      $('#s10q .card b').textContent = data.question.message;
      $('#s10q .card .mu').hidden = true;
      go('s10q');
      break;
    case 'MEASURE':
      $('#s10temp .hd').textContent = data.message;
      go('s10temp');
      break;
    case 'GO_NEXT':
      $('#s10ok .hd').textContent = data.message;
      $('#s10ok .card').hidden = true;
      go('s10ok');
      break;
    default:
      $('#s10adj .hd').textContent = data.message;
      $('#s10adj .res').hidden = true;
      $('#s10adj .card').hidden = true;
      go('s10adj');
  }
}

on('s10re', '다시 찍기', openCamera);
on('s10q', '네', () => answerPhoto('yes'));
on('s10q', '아니요', () => answerPhoto('no'));
function answerPhoto(answer) {
  run(async (current) => {
    const data = await callFlutter('photoAnswer', { answer });
    if (current()) renderPhotoResult(data);
  });
}
on('s10ok', '다음', () => sessionAction('photoDone'));
on('s10adj', '확인', () => sessionAction('photoDone'));
$('#s10temp .num').replaceChildren(el('span', '', '직접 측정'));
for (const node of $$('#s10temp .scr > .seg, #s10temp .scr > .card, #s10temp .scr > .mu')) node.hidden = true;
const photoDone = textButton('s10temp', '온도 입력 완료');
photoDone.textContent = '확인하고 돌아가기';
control(photoDone, () => sessionAction('photoDone'));

on('s11', '홈으로', () => { setPhoto($('#s11 .pic'), null); go('s03'); });
photoControl(textButton('s11', '완성 사진 남기기'), 'camera', async (photo) => {
  try {
    if (photo.preview) { setPhoto($('#s11 .pic'), photo.preview); return; }
    const result = await callFlutter('finishPhoto', { source: 'camera' });
    if (result.photo) setPhoto($('#s11 .pic'), result.photo);
  } catch (error) { notice(error.message); }
});
on('s11', '저장하기', () => openHistory(true));
on('s12e', '첫 요리 시작하기', () => go('s03'));

const historyContainer = el('div', 'flow-list');
const historyScreen = screens.get('s12');
$('.chip.ok', historyScreen).after(historyContainer);
$$('.hist', historyScreen).forEach((row) => row.remove());
const historyRecipe = $('.card', historyScreen);
let historyIndex = 0;

function openHistory(save = false) {
  run(async (current) => {
    const result = await callFlutter(save ? 'save' : 'history');
    if (!current()) return;
    historyItems = result.items;
    if (!historyItems.length) { go('s12e'); return; }
    historyIndex = 0;
    $('.chip.ok', historyScreen).textContent = save ? '방금 저장했어요' : `저장한 요리 ${historyItems.length}개`;
    historyContainer.replaceChildren(...historyItems.map((item, index) => {
      const choice = button('', 'card hist history-choice', () => {
        historyIndex = index;
        updateHistorySelection();
      });
      choice.append(el('b', '', item.recipes.map((recipe) => recipe.label).join(' · ') || '저장한 조리'),
        el('span', 'mu', new Date(item.savedAt).toLocaleDateString('ko-KR')));
      return choice;
    }));
    updateHistorySelection();
    go('s12');
  });
}

function updateHistorySelection() {
  const item = historyItems[historyIndex];
  $('b', historyRecipe).textContent = `${item.recipes.map((recipe) => recipe.label).join(' · ')} 다시 만들기`;
  $('.mu', historyRecipe).textContent = '인원과 취향을 다시 선택할 수 있어요.';
  $$('.history-choice').forEach((choice, index) => choice.setAttribute('aria-pressed', String(index === historyIndex)));
}
on('s12', '같은 메뉴 다시 만들기', () => {
  selected = historyItems[historyIndex]?.recipes ?? [];
  if (selected.length) preferences();
  else go('s03');
});

show('s00');
setTimeout(() => go('s00w', true), 1800);
