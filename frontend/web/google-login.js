// Runs in the top-level page, outside the opaque prototype iframe.
window.oneCookGoogleLogin = async function () {
  const response = await fetch('/v1/auth/google/challenge', {method: 'POST'});
  if (!response.ok) throw new Error('구글 로그인 설정을 확인해 주세요.');
  const settings = await response.json();
  if (!window.google?.accounts?.id) {
    await new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = 'https://accounts.google.com/gsi/client';
      script.onload = resolve;
      script.onerror = () => reject(new Error('구글에 연결하지 못했어요.'));
      document.head.append(script);
    });
  }
  return new Promise((resolve, reject) => {
    const dialog = document.createElement('dialog');
    const title = document.createElement('h2');
    title.textContent = '구글 계정으로 로그인';
    const target = document.createElement('div');
    const cancel = document.createElement('button');
    cancel.textContent = '취소';
    const close = () => { dialog.close(); dialog.remove(); };
    cancel.onclick = () => { close(); reject(new Error('로그인을 취소했어요.')); };
    dialog.addEventListener('cancel', () => {
      close(); reject(new Error('로그인을 취소했어요.'));
    });
    dialog.append(title, target, cancel);
    document.body.append(dialog);
    google.accounts.id.initialize({
      client_id: settings.client_id, nonce: settings.nonce,
      auto_select: false,
      callback: async ({credential}) => {
        try {
          const result = await fetch('/v1/auth/google', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({credential, nonce: settings.nonce}),
          });
          if (!result.ok) throw new Error('구글 인증을 다시 진행해 주세요.');
          const body = await result.json();
          close();
          resolve(body.access_token);
        } catch (error) { close(); reject(error); }
      },
    });
    google.accounts.id.renderButton(target, {type: 'standard', size: 'large'});
    dialog.showModal();
  });
};
