// Phones (iOS Safari, Android Chrome, in-app browsers) block or mishandle the login popup because the click
// reaches this page only after a message hop. There the whole page goes to the server login and comes back to
// "/"; the app then collects the member token once with the random handoff kept in this tab's sessionStorage.
window.oneCookLoginRedirect = (() => {
  const key = 'oneshotcook.loginHandoff';
  const mobile = () => /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent)
    || (navigator.maxTouchPoints > 1 && /Macintosh/.test(navigator.userAgent));
  function start(provider) {
    const bytes = crypto.getRandomValues(new Uint8Array(32));
    const handoff = btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    sessionStorage.setItem(key, JSON.stringify({provider, handoff}));
    location.assign('/v1/auth/' + provider + '/start?app=' + handoff + '&return=web');
    return new Promise(() => {});  // the page is leaving
  }
  return {mobile, start};
})();
