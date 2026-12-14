// Runs in the top-level page, outside the opaque prototype iframe.
window.oneCookGoogleLogin = async function () {
  const response = await fetch('/v1/auth/google/challenge', {method: 'POST', signal: AbortSignal.timeout(15000)});
  if (!response.ok) throw new Error('구글 로그인 설정을 확인해 주세요.');
  const settings = await response.json();
  if (!window.google?.accounts?.id) {
    await new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = 'https://accounts.google.com/gsi/client';
      const fail = () => {
        clearTimeout(timer);
        script.remove();
        reject(new Error('구글에 연결하지 못했어요.'));
      };
      const timer = setTimeout(fail, 10000);
      script.onload = () => { clearTimeout(timer); resolve(); };
      script.onerror = fail;
      document.head.append(script);
    });
  }
  return new Promise((resolve, reject) => {
    const dialog = document.createElement('dialog');
    dialog.className = 'google-login-dialog';
    const title = document.createElement('h2');
    title.textContent = '구글 계정으로 로그인';
    const target = document.createElement('div');
    const cancel = document.createElement('button');
    cancel.textContent = '취소';
    const close = () => {
      clearTimeout(accountTimer);
      observer.disconnect();
      dialog.close();
      dialog.remove();
    };
    const accountTimer = setTimeout(() => {
      close();
      reject(new Error('계정 선택 시간이 지났어요. 다시 시도해 주세요.'));
    }, 75000);
    const observer = new MutationObserver(() => {
      const frame = target.querySelector('iframe');
      if (!frame) return;
      observer.disconnect();
      frame.addEventListener('load', () => {
        if (!cancel.disabled) status.textContent = 'Google 버튼을 눌러 계정을 선택해 주세요.';
      }, {once: true});
    });
    observer.observe(target, {childList: true, subtree: true});
    cancel.onclick = () => { close(); reject(new Error('로그인을 취소했어요.')); };
    dialog.addEventListener('cancel', (event) => {
      event.preventDefault();
      if (cancel.disabled) return;
      close(); reject(new Error('로그인을 취소했어요.'));
    });
    const status = document.createElement('p');
    status.setAttribute('role', 'status');
    status.textContent = '구글 로그인 버튼을 불러오는 중이에요.';
    dialog.append(title, status, target, cancel);
    document.body.append(dialog);
    google.accounts.id.initialize({
      client_id: settings.client_id, nonce: settings.nonce,
      auto_select: false,
      callback: async ({credential}) => {
        if (cancel.disabled || !dialog.open || !credential) return;
        clearTimeout(accountTimer);
        cancel.disabled = true;
        target.hidden = true;
        status.textContent = '구글 계정을 확인하는 중이에요.';
        try {
          const result = await fetch('/v1/auth/google', {
            signal: AbortSignal.timeout(15000),
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({credential, nonce: settings.nonce}),
          });
          if (!result.ok) throw new Error('구글 인증을 다시 진행해 주세요.');
          const body = await result.json();
          close();
          let displayName;
          try {
            const payload = credential.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
            const claims = JSON.parse(new TextDecoder().decode(
              Uint8Array.from(atob(payload), (character) => character.charCodeAt(0)),
            ));
            if (typeof claims.name === 'string') displayName = claims.name.trim().slice(0, 80);
          } catch {
            // Profile names are optional. Authentication already succeeded.
          }
          resolve(JSON.stringify({token: body.access_token, displayName}));
        } catch (error) { close(); reject(error); }
      },
    });
    google.accounts.id.renderButton(target, {type: 'standard', size: 'large'});
    dialog.showModal();
  });
};
