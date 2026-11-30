/* Simple Site Rip form drafts + Reset.
 *
 * Whatever you type, tick, select or attach in a form is saved in this browser as
 * you go, and put back when you return to the page (even after visiting other
 * pages). Attached files are kept too (in IndexedDB) and re-attached to the file
 * field, so an uploaded URL list isn't lost.
 *
 * Every draft-enabled form gets a "Reset" button that puts all fields, ticks and
 * files back to a clean slate and forgets the draft.
 *
 * A draft is forgotten after the form is submitted successfully; if the server
 * answers with an error, the draft stays so nothing has to be re-entered.
 *
 * Use:  <form data-draft="name">  (automatic), or ArtForms.attach(form, key, opts)
 *       opts.afterRestore(form) / opts.afterReset(form): sync dependent UI.
 */
(function () {
  'use strict';
  var LS = 'ssr-draft:';
  var PENDING = 'ssr-draft-pending';
  var DBNAME = 'ssr-drafts', STORE = 'files';

  /* ── IndexedDB for attached files ────────────────────────────────────── */
  var dbp = null;
  function db() {
    if (!dbp) dbp = new Promise(function (res, rej) {
      if (!window.indexedDB) return rej(new Error('no indexedDB'));
      var r = indexedDB.open(DBNAME, 1);
      r.onupgradeneeded = function () { r.result.createObjectStore(STORE); };
      r.onsuccess = function () { res(r.result); };
      r.onerror = function () { rej(r.error); };
    });
    return dbp;
  }
  function idb(mode, fn) {
    return db().then(function (d) {
      return new Promise(function (res, rej) {
        var tx = d.transaction(STORE, mode), st = tx.objectStore(STORE), out = fn(st);
        tx.oncomplete = function () { res(out && out.result); };
        tx.onerror = function () { rej(tx.error); };
      });
    }).catch(function () { return null; });
  }
  function filePut(key, files) { return idb('readwrite', function (s) { return s.put(files, key); }); }
  function fileGet(key) { return idb('readonly', function (s) { return s.get(key); }); }
  function fileDelPrefix(prefix) {
    return idb('readwrite', function (s) {
      var r = s.openCursor();
      r.onsuccess = function () {
        var c = r.result; if (!c) return;
        if (String(c.key).indexOf(prefix) === 0) c.delete();
        c.continue();
      };
      return null;
    });
  }

  /* ── Field helpers ───────────────────────────────────────────────────── */
  var SKIP = { hidden: 1, submit: 1, button: 1, reset: 1, image: 1, password: 1 };
  function fieldsOf(form) {
    return Array.prototype.filter.call(form.elements, function (el) {
      if (!el.name && !el.id) return false;
      if (el.dataset.noDraft !== undefined) return false;
      if (el.tagName === 'BUTTON' || el.tagName === 'FIELDSET') return false;
      return !SKIP[(el.type || '').toLowerCase()];
    });
  }
  function fkey(el) {
    var t = (el.type || '').toLowerCase();
    var k = (el.name || '') + '#' + (el.id || '');
    return t === 'radio' ? k + '=' + el.value : k;
  }
  function snapshot(form) {
    var v = {};
    fieldsOf(form).forEach(function (el) {
      var t = (el.type || '').toLowerCase();
      if (t === 'file') return;
      v[fkey(el)] = (t === 'checkbox' || t === 'radio') ? el.checked : el.value;
    });
    return v;
  }
  function applyValues(form, v) {
    fieldsOf(form).forEach(function (el) {
      var k = fkey(el), t = (el.type || '').toLowerCase();
      if (t === 'file' || !(k in v)) return;
      if (t === 'checkbox' || t === 'radio') el.checked = !!v[k];
      else el.value = v[k];
    });
  }
  function differs(a, b) {
    for (var k in a) if (a[k] !== b[k]) return true;
    return false;
  }
  function fileInputs(form) {
    return fieldsOf(form).filter(function (el) { return (el.type || '').toLowerCase() === 'file'; });
  }
  function fmtSize(n) {
    return n < 1024 ? n + ' B' : n < 1048576 ? Math.round(n / 1024) + ' KB' : (n / 1048576).toFixed(1) + ' MB';
  }
  function hint(el, files) {
    var h = el.parentNode.querySelector('.draft-file-hint[data-for="' + fkey(el) + '"]');
    if (!files || !files.length) { if (h) h.remove(); return; }
    if (!h) {
      h = document.createElement('div');
      h.className = 'draft-file-hint';
      h.dataset.for = fkey(el);
      el.insertAdjacentElement('afterend', h);
    }
    h.textContent = '↺ Kept from before: ' + files.map(function (f) {
      return f.name + ' (' + fmtSize(f.size) + ')';
    }).join(', ');
  }

  /* ── Banner shown when a draft was restored ─────────────────────────── */
  function banner(state, when) {
    var form = state.form, b = form.querySelector('.draft-banner');
    if (!b) {
      b = document.createElement('div');
      b.className = 'draft-banner';
      form.insertBefore(b, form.firstElementChild);
    }
    b.innerHTML = '';
    var span = document.createElement('span');
    span.textContent = '✎ Your unsaved entries were restored' + (when ? ' (from ' + when + ')' : '') + '.';
    var btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'btn btn-sm btn-neutral';
    btn.textContent = '↺ Reset to clean';
    btn.addEventListener('click', function () { askReset(form); });
    b.appendChild(span); b.appendChild(btn);
  }

  /* ── Core ────────────────────────────────────────────────────────────── */
  function save(state) {
    if (!state || state.restoring) return;
    var vals = snapshot(state.form);
    var hasFiles = fileInputs(state.form).some(function (el) { return el.files && el.files.length; });
    if (!differs(vals, state.baseline) && !hasFiles) {
      localStorage.removeItem(LS + state.key);
      return;
    }
    try {
      localStorage.setItem(LS + state.key, JSON.stringify({ t: Date.now(), v: vals }));
    } catch (e) { /* storage full or disabled: drafts just won't persist */ }
  }

  function restore(state) {
    var raw = null;
    try { raw = JSON.parse(localStorage.getItem(LS + state.key) || 'null'); } catch (e) { raw = null; }
    var form = state.form;
    var oldBanner = form.querySelector('.draft-banner');
    if (oldBanner) oldBanner.remove();
    form.querySelectorAll('.draft-file-hint').forEach(function (h) { h.remove(); });
    state.restoring = true;
    if (raw && raw.v) applyValues(form, raw.v);
    var jobs = fileInputs(form).map(function (el) {
      return fileGet(state.key + '|' + fkey(el)).then(function (files) {
        if (!files || !files.length || typeof DataTransfer === 'undefined') return false;
        try {
          var dt = new DataTransfer();
          files.forEach(function (f) { dt.items.add(f); });
          el.files = dt.files;
          hint(el, files);
          return true;
        } catch (e) { return false; }
      });
    });
    return Promise.all(jobs).then(function (got) {
      state.restoring = false;
      var anyFile = got.some(Boolean);
      if ((raw && raw.v && differs(raw.v, state.baseline)) || anyFile) {
        if (state.opts.afterRestore) state.opts.afterRestore(form);
        banner(state, raw && raw.t ? new Date(raw.t).toLocaleString() : '');
      }
    });
  }

  function clear(key) {
    localStorage.removeItem(LS + key);
    return fileDelPrefix(key + '|');
  }

  function reset(form) {
    var state = form._artDraft;
    if (!state) { form.reset(); return; }
    state.restoring = true;
    applyValues(form, state.baseline);
    fileInputs(form).forEach(function (el) { el.value = ''; hint(el, null); });
    state.restoring = false;
    var b = form.querySelector('.draft-banner');
    if (b) b.remove();
    clear(state.key).then(function () {
      if (form.dataset.resetReload !== undefined) location.reload();
    });
    if (state.opts.afterReset) state.opts.afterReset(form);
  }

  function askReset(form) {
    if (confirm('Reset this form?\n\nEvery field, tick box and attached file goes back to a clean slate, and the saved draft is deleted.'))
      reset(form);
  }

  function addResetButton(form) {
    if (form.querySelector('[data-art-reset]') || form.dataset.noReset !== undefined) return;
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn-neutral art-reset-btn';
    btn.dataset.artReset = '1';
    btn.innerHTML = '&#8634; Reset';
    btn.addEventListener('click', function () { askReset(form); });
    var row = form.querySelector('.form-submit-row');
    if (!row) {
      var submit = form.querySelector('button[type="submit"]:not([name="action"][value="reset"])');
      if (submit) { submit.insertAdjacentElement('afterend', btn); return; }
      row = document.createElement('div');
      row.className = 'form-submit-row';
      form.appendChild(row);
    }
    row.appendChild(btn);
  }

  function bind(form) {
    if (form._artBound) return;
    form._artBound = true;
    form.addEventListener('input', function () {
      clearTimeout(form._artTimer);
      form._artTimer = setTimeout(function () { save(form._artDraft); }, 300);
    });
    form.addEventListener('change', function (e) {
      var st = form._artDraft; if (!st || st.restoring) return;
      var el = e.target;
      if (el && (el.type || '').toLowerCase() === 'file') {
        var files = Array.prototype.slice.call(el.files || []);
        hint(el, null);
        if (files.length) filePut(st.key + '|' + fkey(el), files);
        else idb('readwrite', function (s) { return s.delete(st.key + '|' + fkey(el)); });
      }
      save(st);
    });
    form.addEventListener('submit', function (e) {
      if (e.defaultPrevented || !form._artDraft) return;
      save(form._artDraft);
      try { sessionStorage.setItem(PENDING, form._artDraft.key); } catch (x) { /* ignore */ }
    });
  }

  /* attach(form, key, opts): remember the current state as the "clean slate",
     then restore any saved draft for this key. Calling it again (e.g. another
     task selected in the edit form) switches the form to a new key. */
  /* Save the form's current draft now (call before the page refills the form
     with something else, e.g. a different task in the edit form). */
  function flush(form) {
    if (!form || !form._artDraft) return;
    clearTimeout(form._artTimer);
    save(form._artDraft);
  }

  function attach(form, key, opts) {
    if (!form) return null;
    clearTimeout(form._artTimer);
    var state = { form: form, key: key, opts: opts || {}, baseline: snapshot(form), restoring: false };
    form._artDraft = state;
    bind(form);
    addResetButton(form);
    restore(state);
    return state;
  }

  /* After a submit: keep the draft only if the server reported an error. */
  (function settlePending() {
    var key = null;
    try { key = sessionStorage.getItem(PENDING); sessionStorage.removeItem(PENDING); } catch (e) { return; }
    if (!key) return;
    if (!document.querySelector('.t-toast.danger')) clear(key);
  })();

  window.addEventListener('pagehide', function () {
    document.querySelectorAll('form').forEach(function (f) { if (f._artDraft) save(f._artDraft); });
  });

  // Automatic for <form data-draft="...">. Runs at once (this script is at the end
  // of <body>) so drafts are in place before editors such as CodeMirror start.
  document.querySelectorAll('form[data-draft]').forEach(function (f) {
    attach(f, location.pathname + ':' + f.dataset.draft);
  });

  window.ArtForms = { attach: attach, flush: flush, reset: reset, clear: clear, snapshot: snapshot };
})();
