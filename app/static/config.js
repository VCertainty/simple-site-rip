/* Simple Site Rip - Config page: tabs, tool + config updates, OAuth sign-in, backup helpers. */
(function () {
  'use strict';
  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function post(url, body) {
    return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': window.SSR.csrf }, body: JSON.stringify(body || {}) })
      .then(function (r) { return r.json().then(function (d) { if (!r.ok && !d.error) d.error = 'Request failed'; return d; }); });
  }

  /* Tabs: open the one in the address (#tabX) or the one used last time. */
  document.addEventListener('DOMContentLoaded', function () {
    var KEY = 'ssr-config-tab', want = location.hash;
    if (!want) { try { want = localStorage.getItem(KEY) || ''; } catch (e) {} }
    var btn = want && document.querySelector('#configTabs [data-bs-target="' + want + '"]');
    if (btn && window.bootstrap) new bootstrap.Tab(btn).show();
    document.querySelectorAll('#configTabs [data-bs-toggle="tab"]').forEach(function (b) {
      b.addEventListener('shown.bs.tab', function () { try { localStorage.setItem(KEY, b.dataset.bsTarget); } catch (e) {} });
    });
  });

  /* Tool updates (gallery-dl, yt-dlp) */
  var tStatus = $('toolUpdateStatus');
  $('btnCheckToolUpdate').addEventListener('click', function () {
    tStatus.textContent = 'Checking…'; $('toolUpdateButtons').innerHTML = '';
    fetch('/api/tools/check-update').then(function (r) { return r.json(); }).then(function (d) {
      if (d.error) { tStatus.textContent = d.error; return; }
      var due = d.tools.filter(function (t) { return t.update; });
      tStatus.textContent = due.length ? due.length + ' update(s) available' + (d.busy.length ? ' - tasks running now keep the old version until they finish' : '') : 'Everything is up to date.';
      due.forEach(function (t) {
        var b = document.createElement('button');
        b.type = 'button'; b.className = 'btn btn-caution';
        b.textContent = 'Update ' + t.package + ' ' + t.installed + ' → ' + t.latest;
        b.addEventListener('click', function () {
          b.disabled = true; b.textContent = 'Updating ' + t.package + '…';
          post('/api/tools/update', { package: t.package }).then(function (r) {
            b.textContent = r.error ? 'Failed: ' + r.error : t.package + ' updated to ' + r.version;
          });
        });
        $('toolUpdateButtons').appendChild(b);
      });
    }).catch(function () { tStatus.textContent = 'Could not check (offline?).'; });
  });

  /* Config updates from gallery-dl's example config */
  $('btnCheckUpdate').addEventListener('click', function () {
    $('updateStatus').textContent = 'Checking…'; $('updateDetails').hidden = true;
    fetch('/api/config/check-update').then(function (r) { return r.json(); }).then(function (d) {
      if (d.error) { $('updateStatus').textContent = d.error; return; }
      if (d.up_to_date) { $('updateStatus').textContent = 'Your settings already have every option for your sites.'; return; }
      var sites = Object.keys(d.sites);
      $('updateStatus').textContent = 'New options for ' + sites.length + ' site(s).';
      $('updateSummary').innerHTML = sites.map(function (s) { return '<strong>' + esc(s) + '</strong>: ' + d.sites[s].map(esc).join(', '); }).join('<br>');
      $('updateDetails').hidden = false;
    }).catch(function () { $('updateStatus').textContent = 'Could not check (offline?).'; });
  });
  $('btnApplyUpdate').addEventListener('click', function () {
    this.disabled = true;
    post('/api/config/apply-update').then(function (d) {
      $('updateStatus').textContent = d.error ? d.error : 'Added ' + d.added + ' option(s). Backup: ' + (d.backup || '-') + '. Reloading…';
      if (!d.error) setTimeout(function () { location.reload(); }, 1200);
    });
  });

  /* Backup: All / None */
  $('bkSelectAll').addEventListener('click', function () { document.querySelectorAll('.bk-task-cb').forEach(function (c) { c.checked = true; }); });
  $('bkDeselectAll').addEventListener('click', function () { document.querySelectorAll('.bk-task-cb').forEach(function (c) { c.checked = false; }); });

  /* OAuth sign-in */
  var list = $('oauthTaskList');
  if (!list) return;
  var cur = null, timer = null;
  function steps(stdin) {
    return stdin
      ? ['Press <strong>Start</strong>. A login address appears in the box below - open it.',
         'Before logging in, open your browser\'s Developer Tools (F12) → Network tab.',
         'Log in. Find the last request starting with <code>callback?state=</code> and copy its <code>code</code> value.',
         'Paste it below and press <strong>Complete sign-in</strong> within ~30 seconds.']
      : ['Press <strong>Start</strong>. An authorization address appears in the box below - open it and approve.',
         'The site sends you to a <code>localhost:6414</code> page that fails to load. That is expected.',
         'Copy that page\'s full address from the address bar, paste it below and press <strong>Complete sign-in</strong>.'];
  }
  function poll() {
    fetch('/api/oauth/log').then(function (r) { return r.json(); }).then(function (d) {
      $('opLog').innerHTML = '<pre>' + esc(d.log || 'Not started.') + '</pre>';
      $('btnOauthStop').disabled = !d.running; $('btnOauthStart').disabled = d.running;
      $('opPaste').disabled = $('btnOauthPaste').disabled = !d.running;
      if (d.authenticated && cur && d.site === cur.dataset.site) $('opPasteStatus').innerHTML = '<span class="text-success">&#10003; Signed in. Tasks for this site can now run.</span>';
      if (!d.running && timer) { clearInterval(timer); timer = null; }
    });
  }
  list.querySelectorAll('.oa-item').forEach(function (b) {
    b.addEventListener('click', function () {
      cur = b;
      list.querySelectorAll('.oa-item').forEach(function (x) { x.classList.toggle('sel', x === b); });
      $('oauthPanel').hidden = false;
      $('opTitle').textContent = b.querySelector('strong').textContent + ' · ' + b.dataset.siteLabel;
      $('opClientIdHint').hidden = b.dataset.hasClientId === '1';
      $('opSteps').innerHTML = steps(b.dataset.stdin === '1').map(function (s) { return '<li>' + s + '</li>'; }).join('');
      $('opPasteLabel').textContent = b.dataset.stdin === '1' ? 'Paste the code' : 'Paste the address of the page that failed to load';
      poll();
    });
  });
  $('btnOauthStart').addEventListener('click', function () {
    if (!cur) return;
    post('/api/oauth/start', { slug: cur.dataset.slug }).then(function (d) {
      if (d.error) { $('opPasteStatus').textContent = d.error; return; }
      $('opPasteStatus').textContent = '';
      poll(); if (!timer) timer = setInterval(poll, 1500);
    });
  });
  $('btnOauthStop').addEventListener('click', function () { post('/api/oauth/stop').then(poll); });
  $('btnOauthReset').addEventListener('click', function () {
    if (cur && confirm('Forget the saved sign-in for ' + cur.dataset.siteLabel + '?'))
      post('/api/oauth/reset', { site: cur.dataset.site }).then(function () { $('opPasteStatus').textContent = 'Sign-in forgotten.'; });
  });
  $('btnOauthPaste').addEventListener('click', function () {
    post('/api/oauth/paste', { value: $('opPaste').value }).then(function (d) {
      $('opPasteStatus').innerHTML = d.error ? '<span class="text-danger">' + esc(d.error) + '</span>' : 'Sent - waiting for gallery-dl to confirm…';
      setTimeout(poll, 1500);
    });
  });
})();
