window.oneCookGoogleLogin = () => window.oneCookLoginRedirect.mobile()
  ? window.oneCookLoginRedirect.start('google')
  : new Promise((resolve, reject) => {
  const popup = window.open('/v1/auth/google/start', 'onecook-google', 'width=500,height=720');
  // A blocked popup: sign in on this page instead.
  if (!popup) { window.oneCookLoginRedirect.start('google'); return; }
  let timer;
  const cleanup = () => { clearInterval(timer); window.removeEventListener('message', receive); };
  const receive = event => {
    if (event.origin !== location.origin || event.source !== popup || event.data?.type !== 'onecook-google') return;
    cleanup(); popup.close();
    if (typeof event.data.token === 'string' && event.data.token) resolve(JSON.stringify({token: event.data.token, displayName: event.data.display_name}));
    else reject(new Error('구글 인증을 다시 시도해 주세요.'));
  };
  window.addEventListener('message', receive);
  const deadline = Date.now() + 300000;
  timer = setInterval(() => {
    if (popup.closed || Date.now() > deadline) { cleanup(); popup.close(); reject(new Error('구글 로그인을 다시 시도해 주세요.')); }
  }, 500);
});
