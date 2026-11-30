/* Simple Site Rip - phone behaviour: list/task screens, swipe actions, pull to refresh. */
(function () {
  'use strict';
  var phone = window.matchMedia('(max-width: 767px)');
  var body = document.body;
  var list = document.querySelector('.t-list');
  if (!list) return;   // only the Tasks page needs the rest

  // ── Task list and task as two screens (phone) ──
  function showDetail(push) {
    if (!phone.matches) return;
    body.classList.add('m-detail');
    window.scrollTo(0, 0);
    if (push && !(history.state && history.state.mDetail)) history.pushState({ mDetail: true }, '');
  }
  function showList() { body.classList.remove('m-detail'); }
  list.addEventListener('click', function (e) {
    var row = e.target.closest('.t-item');
    if (row && !e.target.closest('[data-arch]') && !body.classList.contains('t-selecting')) showDetail(true);
  });
  var btnNew = document.getElementById('btnNew');
  if (btnNew) btnNew.addEventListener('click', function () { showDetail(true); });
  var back = document.getElementById('mBack');
  if (back) back.addEventListener('click', function () {
    if (history.state && history.state.mDetail) history.back(); else showList();
  });
  window.addEventListener('popstate', function () { if (!(history.state && history.state.mDetail)) showList(); });
  var q = new URLSearchParams(location.search);
  if (phone.matches && (q.get('selected') || q.get('panel') === 'new')) body.classList.add('m-detail');

  // ── Swipe a task: right = run / stop, left = archive / unarchive ──
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || '';
  var sx = 0, sy = 0, row = null, dx = 0, horiz = false, swallowClick = false;
  function post(url, action) {
    var f = document.createElement('form');
    f.method = 'post'; f.action = url;
    f.innerHTML = '<input type="hidden" name="action" value="' + action + '"><input type="hidden" name="csrf_token" value="' + csrf + '">';
    body.appendChild(f); f.submit();
  }
  list.addEventListener('touchstart', function (e) {
    if (body.classList.contains('t-selecting')) return;
    row = e.target.closest('.t-item'); if (!row) return;
    sx = e.touches[0].clientX; sy = e.touches[0].clientY; dx = 0; horiz = false;
  }, { passive: true });
  list.addEventListener('touchmove', function (e) {
    if (!row) return;
    var mx = e.touches[0].clientX - sx, my = e.touches[0].clientY - sy;
    if (!horiz) {
      if (Math.abs(mx) > 14 && Math.abs(mx) > Math.abs(my) * 1.5) horiz = true;
      else if (Math.abs(my) > 10) { row = null; return; }
    }
    if (!horiz) return;
    dx = Math.max(-140, Math.min(140, mx));
    row.style.transform = 'translateX(' + dx + 'px)';
    var running = row.dataset.status === 'running';
    row.dataset.swipe = dx > 0 ? (running ? 'stop' : 'run') : (row.dataset.archived === '1' ? 'unarchive' : 'archive');
    row.classList.toggle('swipe-ready', Math.abs(dx) > 90);
  }, { passive: true });
  list.addEventListener('touchend', function () {
    if (!row) return;
    var r = row, act = r.dataset.swipe, go = horiz && Math.abs(dx) > 90;
    r.style.transform = ''; r.classList.remove('swipe-ready'); delete r.dataset.swipe; row = null;
    if (!horiz) return;
    swallowClick = true; setTimeout(function () { swallowClick = false; }, 400);
    if (!go) return;
    if (act === 'archive' || act === 'unarchive') { var a = r.querySelector('[data-arch]'); if (a) a.click(); }
    else post(r.dataset.actionUrl, act);
  });
  list.addEventListener('click', function (e) { if (swallowClick) { e.stopPropagation(); e.preventDefault(); } }, true);

  // ── Pull down to refresh (phone, at the top of the list) ──
  var ptr = document.createElement('div');
  ptr.className = 'm-ptr'; ptr.textContent = 'Pull to refresh';
  body.appendChild(ptr);
  var py = null, pull = 0;
  document.addEventListener('touchstart', function (e) {
    py = (phone.matches && !body.classList.contains('m-detail') && window.scrollY <= 0 && list.scrollTop <= 0) ? e.touches[0].clientY : null;
    pull = 0;
  }, { passive: true });
  document.addEventListener('touchmove', function (e) {
    if (py === null) return;
    pull = e.touches[0].clientY - py;
    if (pull <= 0) { ptr.classList.remove('show', 'ready'); return; }
    ptr.classList.add('show'); ptr.classList.toggle('ready', pull > 80);
    ptr.textContent = pull > 80 ? 'Release to refresh' : 'Pull to refresh';
  }, { passive: true });
  document.addEventListener('touchend', function () {
    if (py !== null && pull > 80) { ptr.textContent = 'Refreshing…'; location.reload(); return; }
    ptr.classList.remove('show', 'ready'); py = null;
  });
})();
