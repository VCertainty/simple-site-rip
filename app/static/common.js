/* Simple Site Rip - shared page behaviour: theme switch, toasts, CSRF token on forms, navbar height. */
(function () {
  'use strict';

  // Theme switch (dark / light), remembered in this browser.
  var toggle = document.getElementById('themeToggle');
  function setTheme(t) {
    document.documentElement.setAttribute('data-theme', t);
    try { localStorage.setItem('ssr-theme', t); } catch (e) {}
    if (toggle) toggle.checked = t === 'light';
  }
  if (toggle) {
    toggle.checked = document.documentElement.getAttribute('data-theme') === 'light';
    toggle.addEventListener('change', function () { setTheme(toggle.checked ? 'light' : 'dark'); });
  }

  // Toast messages fade out after 4 s.
  document.querySelectorAll('.t-toast').forEach(function (t) {
    setTimeout(function () { t.classList.add('vanish'); setTimeout(function () { t.remove(); }, 400); }, 4000);
  });

  // Every POST form carries the CSRF token (also forms added later by scripts).
  var token = (document.querySelector('meta[name="csrf-token"]') || {}).content || '';
  function addToken(root) {
    (root.tagName === 'FORM' ? [root] : Array.prototype.slice.call(root.querySelectorAll ? root.querySelectorAll('form') : []))
      .forEach(function (f) {
        if ((f.method || '').toLowerCase() !== 'post' || f.querySelector('input[name="csrf_token"]')) return;
        var i = document.createElement('input');
        i.type = 'hidden'; i.name = 'csrf_token'; i.value = token;
        f.appendChild(i);
      });
  }
  addToken(document);
  new MutationObserver(function (muts) {
    muts.forEach(function (m) { m.addedNodes.forEach(function (n) { if (n.nodeType === 1) addToken(n); }); });
  }).observe(document.body, { childList: true, subtree: true });
  window.SSR = { csrf: token };

  // The real navbar height (it grows with the text size) for the page layout.
  function navHeight() {
    var n = document.querySelector('.topbar');
    if (n) document.documentElement.style.setProperty('--nav-h', n.offsetHeight + 'px');
  }
  navHeight();
  window.addEventListener('resize', navHeight);
})();
