window.oneCookKakaoLogin = () => window.oneCookLoginRedirect.mobile()
  ? window.oneCookLoginRedirect.start('kakao')
  : new Promise((resolve, reject) => {
  const popup = window.open('/v1/auth/kakao/start', 'onecook-kakao', 'width=500,height=720');
  // A blocked popup: sign in on this page instead.
  if (!popup) { window.oneCookLoginRedirect.start('kakao'); return; }
  let timer;
  const cleanup = () => { clearInterval(timer); window.removeEventListener('message', receive); };
  const receive = event => {
    if (event.origin !== location.origin || event.source !== popup || event.data?.type !== 'onecook-kakao') return;
    cleanup(); popup.close();
    if (typeof event.data.token === 'string' && event.data.token) resolve(JSON.stringify({
      token: event.data.token,
      displayName: typeof event.data.display_name === 'string' ? event.data.display_name : undefined,
    }));
    else reject(new Error('카카오 인증을 다시 시도해 주세요.'));
  };
  window.addEventListener('message', receive);
  const deadline = Date.now() + 300000;
  timer = setInterval(() => {
    if (popup.closed || Date.now() > deadline) { cleanup(); popup.close(); reject(new Error('카카오 로그인을 다시 시도해 주세요.')); }
  }, 500);
});
