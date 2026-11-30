/* Simple Site Rip - bell (message list) and warning bar. Messages are stored by the app, so every device sees the same list. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var btn = $('bellBtn'), panel = $('bellPanel');
  if (!btn || !panel) return;
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || '';
  var items = [], tab = 'new';
  var ICON = { ok: '&#10003;', info: '&#8505;', warn: '&#9888;', error: '&#10005;' };

  function esc(s) { return String(s || '').replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function when(t) {
    var d = new Date(t); if (isNaN(d)) return '';
    var mins = Math.round((Date.now() - d) / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return mins + ' min ago';
    if (mins < 1440) return Math.round(mins / 60) + ' h ago';
    return d.toLocaleDateString();
  }
  function archive(body) {
    return fetch('/api/messages/archive', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
      body: JSON.stringify(body) }).then(load);
  }

  function render() {
    var open = items.filter(function (m) { return !m.archived; });
    $('bellCount').hidden = !open.length;
    $('bellCount').textContent = open.length > 99 ? '99+' : open.length;
    btn.setAttribute('aria-label', open.length ? 'Messages (' + open.length + ' new)' : 'Messages');

    var warn = open.filter(function (m) { return m.level === 'warn' || m.level === 'error'; });
    $('warnBar').hidden = !warn.length;
    $('warnBar').className = 'warn-bar' + (warn.some(function (m) { return m.level === 'error'; }) ? ' error' : '');
    document.body.classList.toggle('has-warn', !!warn.length);
    document.documentElement.style.setProperty('--warn-h', warn.length ? $('warnBar').offsetHeight + 'px' : '0px');
    if (warn.length) $('warnBarText').textContent = warn[0].title + (warn.length > 1 ? '  (+' + (warn.length - 1) + ' more)' : '');

    var list = items.filter(function (m) { return tab === 'archived' ? m.archived : !m.archived; });
    $('bellArchiveAll').hidden = tab === 'archived' || !list.length;
    $('bellList').innerHTML = list.length ? list.map(function (m) {
      return '<li class="bell-item ' + esc(m.level) + '"><span class="bell-ico">' + (ICON[m.level] || ICON.info) + '</span>' +
        '<span class="bell-body">' + (m.slug ? '<a href="/tasks?selected=' + encodeURIComponent(m.slug) + '">' + esc(m.title) + '</a>' : '<b>' + esc(m.title) + '</b>') +
        '<span class="bell-text">' + esc(m.text) + '</span><span class="bell-time">' + when(m.time) + '</span></span>' +
        (m.archived ? '' : '<button type="button" class="bell-arch" data-id="' + esc(m.id) + '">Archive</button>') + '</li>';
    }).join('') : '<li class="bell-empty">' + (tab === 'archived' ? 'Nothing archived.' : 'No new messages.') + '</li>';
  }
  function load() {
    return fetch('/api/messages').then(function (r) { return r.json(); }).then(function (d) { items = d.items || []; render(); }).catch(function () {});
  }
  function setOpen(on) { panel.hidden = !on; btn.setAttribute('aria-expanded', on ? 'true' : 'false'); if (on) load(); }

  btn.addEventListener('click', function (e) { e.stopPropagation(); setOpen(panel.hidden); });
  $('bellClose').addEventListener('click', function () { setOpen(false); });
  $('bellArchiveAll').addEventListener('click', function () { archive({ all: true }); });
  $('bellList').addEventListener('click', function (e) {
    var b = e.target.closest('.bell-arch'); if (b) archive({ ids: [b.dataset.id] });
  });
  panel.querySelectorAll('.bell-tab').forEach(function (t) {
    t.addEventListener('click', function () {
      tab = t.dataset.tab;
      panel.querySelectorAll('.bell-tab').forEach(function (x) { x.classList.toggle('active', x === t); });
      render();
    });
  });
  $('warnBarView').addEventListener('click', function () { setOpen(true); });
  $('warnBarDismiss').addEventListener('click', function () {
    archive({ ids: items.filter(function (m) { return !m.archived && (m.level === 'warn' || m.level === 'error'); }).map(function (m) { return m.id; }) });
  });
  document.addEventListener('click', function (e) { if (!panel.hidden && !panel.contains(e.target) && e.target !== btn) setOpen(false); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !panel.hidden) setOpen(false); });

  load();
  setInterval(load, 15000);
})();
