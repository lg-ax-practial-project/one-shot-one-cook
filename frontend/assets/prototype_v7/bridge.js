const hostOrigin = new URLSearchParams(location.search).get('origin');
const nativeHost = window.OneCookHost;
const pending = new Map();
let requestId = 0;

function callFlutter(action, data = {}, onProgress, channel = 'oneCookRequest') {
  if (!nativeHost && (!hostOrigin || window.parent === window)) {
    return Promise.reject(new Error('Flutter 앱에서 화면을 열어 주세요.'));
  }
  const timeoutMs = action === 'photoTask' ? 420000
    : action === 'menuPlanPreview' ? 330000
    : ['googleLogin', 'kakaoLogin'].includes(action) ? 315000
    : 125000;
  return new Promise((resolve, reject) => {
    const id = ++requestId;
    const timeout = action === 'playCookingVideo' ? null : setTimeout(() => {
      pending.delete(id);
      reject(new Error('응답 시간이 길어지고 있어요. 잠시 후 다시 확인해 주세요.'));
    }, timeoutMs);
    pending.set(id, { resolve, reject, timeout, onProgress });
    const wire = JSON.stringify({ channel, id, action, data });
    if (nativeHost) nativeHost.postMessage(wire);
    else window.parent.postMessage(wire, hostOrigin);
  });
}

function receiveFlutter(wire) {
  if (typeof wire !== 'string') return;
  let message;
  try { message = JSON.parse(wire); } catch { return; }
  if (message?.channel === 'oneCookWakeEvent' || message?.channel === 'oneCookGestureEvent') {
    document.dispatchEvent(new CustomEvent(message.channel, {detail: message}));
    return;
  }
  if (message?.channel === 'oneCookVoice') {
    document.dispatchEvent(new CustomEvent('oneCookVoice', { detail: message.text }));
    return;
  }
  if (message?.channel === 'oneCookProgress') {
    pending.get(message.id)?.onProgress?.(message.stage);
    return;
  }
  if (message?.channel !== 'oneCookReply') return;
  const entry = pending.get(message.id);
  if (!entry) return;
  pending.delete(message.id);
  clearTimeout(entry.timeout);
  if (message.error) entry.reject(new Error(message.error));
  else entry.resolve(message.data);
}

window.oneCookReceive = receiveFlutter;
window.addEventListener('message', (event) => {
  if (event.source === window.parent && event.origin === hostOrigin) receiveFlutter(event.data);
});

async function readWebPhoto(file) {
  if (file.size > 5 * 1024 * 1024) throw new Error('5MB 이하의 사진을 선택해 주세요.');
  if (!/\.(jpe?g|png|webp)$/i.test(file.name)) throw new Error('JPG, PNG 또는 WebP 사진을 선택해 주세요.');
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('사진을 읽지 못했어요.'));
    reader.onload = () => {
      const raw = reader.result.split(',')[1];
      const mime = /\.png$/i.test(file.name) ? 'image/png'
        : /\.webp$/i.test(file.name) ? 'image/webp' : 'image/jpeg';
      resolve({ name: file.name, bytes: raw, preview: `data:${mime};base64,${raw}` });
    };
    reader.readAsDataURL(file);
  });
}
