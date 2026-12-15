/* Simple Site Rip - Tasks page. */
(function () {
  'use strict';
  function $(id) { return document.getElementById(id); }
  var LOG_LINES = 500;

  var selSlug = null, selUrlCount = 0, selUrlsApi = null, selHasCookies = false;
  var activeTab = 'details', logSource = null, logTimer = null, logLive = true, logBuffer = '', autoScroll = true;
  var urlsLoaded = false, recentLoaded = false;

  var pEmpty = $('pEmpty'), pNew = $('pNew'), pTask = $('pTask'), fCreate = $('fCreate'), fEdit = $('fEdit'), fBulk = $('fBulk');
  var statsContent = $('statsContent'), bRecentRefresh = $('bRecentRefresh'), logBox = $('logBox');
  var cCmd = $('cCmd'), cCmdH = $('cCmdH'), eCmd = $('eCmd'), eCmdH = $('eCmdH'), eUrls = $('eUrls');
  var TABS = { details: 'tDetails', logs: 'tLogs', recent: 'tRecent', stats: 'tStats', edit: 'tEdit' };

  /* ── Formatting ─────────────────────────────────────────────────────── */
  function fmtBytes(b) {
    if (b >= 1e12) return (b / 1e12).toFixed(1) + ' TB';
    if (b >= 1e9) return (b / 1e9).toFixed(1) + ' GB';
    if (b >= 1e6) return (b / 1e6).toFixed(1) + ' MB';
    return Math.max(1, Math.round(b / 1024)) + ' KB';
  }
  function fmtDate(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : 'Never'; }
  function fmtDur(s) { return s < 60 ? Math.round(s) + 's' : s < 3600 ? Math.round(s / 60) + 'm' : (s / 3600).toFixed(1) + 'h'; }
  function fmtCount(n) { n = +n || 0; return n.toLocaleString() + (n === 1 ? ' URL' : ' URLs'); }
  function fmtNext(iso) {
    if (!iso) return '—';
    var m = Math.round((new Date(iso) - Date.now()) / 60000);
    if (m < 1) return 'soon';
    return m < 60 ? 'in ' + m + 'm' : 'in ' + Math.floor(m / 60) + 'h' + (m % 60 ? ' ' + (m % 60) + 'm' : '');
  }
  function dotClass(status, lastRun) { return status === 'idle' && lastRun ? 'idle-ok' : status; }
  function item(slug) { return document.querySelector('.t-item[data-slug="' + slug + '"]'); }

    var selHistoryApi = '';

    /* ── Small formatters ───────────────────────────────────────────────── */
    function esc(v) {
        return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }
    function fmtSecs(s) {
        if (s == null || isNaN(s)) return '—';
        s = Math.max(0, Math.round(s));
        if (s < 60) return s + 's';
        var m = Math.floor(s / 60), r = s % 60;
        if (m < 60) return m + 'm' + (r ? ' ' + r + 's' : '');
        return Math.floor(m / 60) + 'h ' + (m % 60) + 'm';
    }
    function fmtClock(ts) { return ts ? new Date(ts * 1000).toLocaleString() : '—'; }
    function fmtTime(ts) { return ts ? new Date(ts * 1000).toLocaleTimeString() : '—'; }
    function fmtSize(b) { return b > 0 ? fmtBytes(b) : '—'; }
    function plural(n, w) { return n + ' ' + w + (n === 1 ? '' : 's'); }
    function hue(str) { var h = 0; for (var i = 0; i < str.length; i++) h = (h * 31 + str.charCodeAt(i)) % 360; return h; }

    /* ── Recent tab switch ─────────────────────────────────────────────── */
    function recentOn() {
        try { return localStorage.getItem('ssr-recent-show') === '1'; } catch (e) { return false; }
    }
    function applyRecentSwitch() {
        var on = recentOn();
        $('recentGrid').hidden = !on;
        $('recentHint').hidden = on;
        bRecentRefresh.hidden = !on;
    }

    /* ── Run tracker (Details tab) ─────────────────────────────────────── */
    var ckHidden = false, ckShowAll = false, runFetching = false, lastRun = null, ckOpen = {}, ckCache = {};
    try { ckHidden = localStorage.getItem('ssr-ck-hidden') === '1'; } catch (e) {}
    var ST_ICON = { done: '&#10003;', failed: '&#10005;', skipped: '&#8631;', empty: '&#8709;', stopped: '&#9632;', running: '' };

    function itemMeta(it, mode) {
        var pages = plural(it.files, 'page'), t = it.duration != null ? ' in ' + fmtSecs(it.duration) : '';
        switch (it.status) {
            case 'done':    return 'Saved ' + pages + t + (it.pack && it.pack.exists ? ' · packed ' + (mode || '').toUpperCase() : '');
            case 'running': return 'Downloading… ' + pages + ' so far' + (it.duration != null ? ' · ' + fmtSecs(it.duration) : '');
            case 'failed':  return 'Failed: ' + plural(it.errors, 'error') + (it.files ? ' · saved ' + pages : '');
            case 'skipped': return 'Already downloaded (skipped ' + plural(it.skipped, 'file') + ')';
            case 'empty':   return 'Nothing to download here';
            case 'stopped': return 'Stopped' + (it.cleaned ? ', half-download removed' : '');
        }
        return '';
    }

    function headline(run) {
        var c = run.counts, done = c.done + c.skipped + c.empty + c.failed, total = run.total || run.seen;
        var parts = [];
        if (c.done) parts.push(c.done + ' downloaded');
        if (c.skipped) parts.push(c.skipped + ' already had');
        if (c.failed) parts.push(c.failed + ' failed');
        if (run.totals.bytes) parts.push(fmtBytes(run.totals.bytes));
        if (run.totals.waits) parts.push('rate-limited ' + plural(run.totals.waits, 'time'));
        parts.push((run.running ? 'running for ' : 'took ') + fmtSecs(run.duration));
        var h = { sub: parts.join(' · ') };
        if (run.running) {
            h.cls = 'run'; h.title = 'Downloading ' + (done + 1 > total ? total : done + 1) + ' of ' + total;
        } else if (run.result === 'success' && !c.failed) {
            h.cls = 'ok'; h.title = total > 1 ? 'All ' + total + ' downloads finished' : 'Download finished';
        } else if (run.result === 'success' || run.result === 'failed') {
            h.cls = 'bad'; h.title = c.failed ? plural(c.failed, 'download') + ' failed' : 'The run ended with an error';
        } else if (run.result === 'stopped') {
            h.cls = 'stop'; h.title = 'Stopped after ' + done + ' of ' + total;
        } else {
            h.cls = 'idle'; h.title = 'Last run';
        }
        h.pct = total ? Math.min(100, Math.round(done / total * 100)) : 0;
        return h;
    }

    function rowHtml(it, mode) {
        var site = it.site || '?', st = it.status;
        return '<div class="ck-row st-' + st + '" data-i="' + it.i + '">'
            + '<span class="ck-st">' + (st === 'running' ? '<span class="ck-spin"></span>' : ST_ICON[st] || '') + '</span>'
            + '<span class="ck-av" style="--h:' + hue(site) + '" title="' + esc(site) + '">' + esc(site.charAt(0).toUpperCase()) + '</span>'
            + '<span class="ck-name" title="' + esc(it.name) + '">' + esc(it.name) + '</span>'
            + '<span class="ck-meta">' + esc(itemMeta(it, mode)) + '</span>'
            + '<button type="button" class="ck-det" data-i="' + it.i + '" aria-expanded="' + (ckOpen[it.i] ? 'true' : 'false') + '">'
            + (ckOpen[it.i] ? 'Hide' : 'Details') + '</button>'
            + '</div>'
            + '<div class="ck-detail" data-for="' + it.i + '"' + (ckOpen[it.i] ? '' : ' hidden') + '>'
            + (ckCache[it.i] && ckCache[it.i].sig === sig(it) ? ckCache[it.i].html : '<span class="text-muted">Loading…</span>')
            + '</div>';
    }
    function sig(it) { return it.status + '|' + it.files + '|' + it.errors + '|' + it.skipped; }

    /* ── Donut: Not started / In progress / Broken / Completed ─────────── */
    var DONUT = [   // ring order keeps red and green apart (colour-blind safe), status colours + icon + label
        { k: 'completed',  label: 'Completed',   color: '#0aac23', icon: '&#10003;' },
        { k: 'progress',   label: 'In progress', color: '#fbb315', icon: '&#9679;' },
        { k: 'broken',     label: 'Broken',      color: '#dc3c3d', icon: '&#10005;', hatch: true },
        { k: 'notstarted', label: 'Not started', color: '#8b93a1', icon: '&#9675;' }
    ];
    function donutCounts(run) {
        if (!run) return { completed: 0, progress: 0, broken: 0, notstarted: selUrlCount || 0 };
        var c = run.counts, total = Math.max(run.total || 0, run.seen || 0);
        var completed = c.done + c.skipped + c.empty, progress = c.running || 0, broken = c.failed;
        return { completed: completed, progress: progress, broken: broken,
                 notstarted: Math.max(0, total - completed - progress - broken) };
    }
    function renderDonut(run) {
        var n = donutCounts(run), total = n.completed + n.progress + n.broken + n.notstarted;
        var R = 84, C = 2 * Math.PI * R, GAP = total > 0 && [n.completed, n.progress, n.broken, n.notstarted].filter(Boolean).length > 1 ? 2.5 : 0;
        var segs = '', off = 0;
        DONUT.forEach(function (d) {
            var v = n[d.k]; if (!v) return;
            var len = v / total * C, dash = Math.max(0.5, len - GAP);
            var common = ' cx="110" cy="110" r="' + R + '" fill="none" stroke-width="24" stroke-dasharray="' + dash.toFixed(2) + ' ' + (C - dash).toFixed(2)
                + '" stroke-dashoffset="' + (-off).toFixed(2) + '"';
            var tip = d.label + ': ' + v.toLocaleString() + ' (' + Math.round(v / total * 100) + '%)';
            segs += '<g class="seg" data-k="' + d.k + '" data-tip="' + tip + '"><circle' + common + ' stroke="' + d.color + '"/>'
                + (d.hatch ? '<circle' + common + ' stroke="url(#hatchBroken)"/>' : '')
                + '<circle' + common.replace('stroke-width="24"', 'stroke-width="34"') + ' stroke="transparent" pointer-events="stroke"><title>' + tip + '</title></circle></g>';
            off += len;
        });
        $('donutSegs').innerHTML = segs;
        var left = n.progress + n.notstarted, num = $('donutNum'), lbl = $('donutLbl');
        if (!total) { num.textContent = '0'; lbl.textContent = 'URLs'; }
        else if (left > 0) { num.textContent = left.toLocaleString(); lbl.textContent = left === 1 ? 'URL left' : 'URLs left'; }
        else if (n.broken) { num.textContent = n.broken.toLocaleString(); lbl.textContent = 'broken'; }
        else { num.textContent = n.completed.toLocaleString(); lbl.textContent = 'all completed'; }
        $('donutLegend').innerHTML = DONUT.map(function (d) {
            var v = n[d.k], pct = total ? Math.round(v / total * 100) : 0;
            return '<li data-k="' + d.k + '"><span class="sw8" style="background:' + d.color
                + (d.hatch ? ';background-image:repeating-linear-gradient(45deg,rgba(0,0,0,.45) 0 2px,transparent 2px 6px)' : '') + '"></span>'
                + '<span class="ico">' + d.icon + '</span><span>' + d.label + '</span><span class="cnt">' + v.toLocaleString()
                + '</span><span class="pct">' + pct + '%</span></li>';
        }).join('');
        $('donutNote').textContent = !run ? 'Not run yet.' : run.running ? 'Live: updates every few seconds while the task runs.'
            : 'From the run started ' + fmtClock(run.started_ts) + '.';
        wireDonutHover();
    }
    function wireDonutHover() {
        var wrap = $('donutWrap');
        function on(k, tip) {
            wrap.classList.add('hl');
            wrap.querySelectorAll('.seg').forEach(function (g) { g.classList.toggle('on', g.dataset.k === k); });
            $('donutLegend').querySelectorAll('li').forEach(function (li) { li.classList.toggle('on', li.dataset.k === k); });
            var t = wrap.querySelector('.donut-tip');
            if (tip) { if (!t) { t = document.createElement('div'); t.className = 'donut-tip'; wrap.appendChild(t); } t.textContent = tip; }
        }
        function off() {
            wrap.classList.remove('hl');
            wrap.querySelectorAll('.seg.on').forEach(function (g) { g.classList.remove('on'); });
            $('donutLegend').querySelectorAll('li.on').forEach(function (li) { li.classList.remove('on'); });
            var t = wrap.querySelector('.donut-tip'); if (t) t.remove();
        }
        wrap.querySelectorAll('.seg').forEach(function (g) {
            g.addEventListener('mouseenter', function () { on(g.dataset.k, g.dataset.tip); });
            g.addEventListener('mouseleave', off);
        });
        $('donutLegend').querySelectorAll('li').forEach(function (li) {
            var g = wrap.querySelector('.seg[data-k="' + li.dataset.k + '"]');
            li.addEventListener('mouseenter', function () { on(li.dataset.k, g ? g.dataset.tip : ''); });
            li.addEventListener('mouseleave', off);
        });
    }

    function renderRun(run) {
        renderDonut(run);
        lastRun = run;
        var badge = $('ckBadge'), list = $('ckList'), foot = $('ckFoot'), bar = $('ckBar'), tog = $('ckToggle');
        if (!run) {
            badge.className = 'ck-badge idle'; badge.innerHTML = '';
            $('ckTitle').textContent = 'No runs yet';
            $('ckSub').textContent = 'Press Run to start downloading.';
            list.innerHTML = ''; foot.hidden = true; bar.hidden = true; tog.hidden = true;
            return;
        }
        var h = headline(run);
        badge.className = 'ck-badge ' + h.cls;
        badge.innerHTML = h.cls === 'ok' ? '&#10003;' : h.cls === 'bad' ? '&#10005;' : h.cls === 'stop' ? '&#9632;' : h.cls === 'run' ? '<span class="ck-spin big"></span>' : '';
        $('ckTitle').textContent = h.title;
        $('ckSub').textContent = h.sub;
        bar.hidden = !run.running;
        bar.firstElementChild.style.width = h.pct + '%';
        tog.hidden = !run.items.length;
        tog.textContent = ckHidden ? 'Show all' : 'Hide all';

        var order = run.items.slice().sort(function (a, b) {
            var rank = { running: 0, failed: 1 };
            var ra = rank[a.status] != null ? rank[a.status] : 2, rb = rank[b.status] != null ? rank[b.status] : 2;
            return ra !== rb ? ra - rb : b.i - a.i;
        });
        var LIMIT = 8, shown = ckShowAll ? order : order.slice(0, LIMIT), html = '';
        if (!ckHidden) {
            shown.forEach(function (it) { html += rowHtml(it, run.mode); });
            if (run.running && run.pending > 0)
                html += '<div class="ck-row st-pending"><span class="ck-st">&#9675;</span><span class="ck-name">'
                    + plural(run.pending, 'more URL') + ' waiting</span></div>';
            if (order.length > LIMIT)
                html += '<button type="button" class="ck-more" id="ckMore">'
                    + (ckShowAll ? 'Show only the latest ' + LIMIT : 'Show all ' + order.length) + '</button>';
            if (run.run_errors && run.run_errors.length)
                html += '<div class="ck-row st-failed"><span class="ck-st">&#10005;</span><span class="ck-name">'
                    + esc(run.run_errors[0]) + '</span></div>';
        }
        list.innerHTML = html;
        list.hidden = ckHidden;

        var mode = run.mode ? '<strong>' + run.mode.toUpperCase() + ' mode</strong> — each gallery is packed into one .'
            + run.mode + ' file when it finishes, then its loose images are deleted.'
            : '<strong>Folder mode</strong> — images are saved as separate files, one folder per gallery.';
        foot.hidden = false;
        foot.innerHTML = '<div>' + mode + '</div><div class="ck-foot-sub">Saving to <code>' + esc(run.destination) + '</code>'
            + (run.source ? ' · URL list: <strong>' + esc(run.source) + '</strong>' : '')
            + (run.input && run.input !== 'urls.txt' ? ' · this run used <code>' + esc(run.input) + '</code>' : '')
            + ' · started ' + esc(fmtClock(run.started_ts)) + '</div>';

        list.querySelectorAll('.ck-det').forEach(function (b) {
            b.addEventListener('click', function () { toggleItem(parseInt(b.dataset.i, 10)); });
        });
        var more = $('ckMore');
        if (more) more.addEventListener('click', function () { ckShowAll = !ckShowAll; renderRun(lastRun); });
        Object.keys(ckOpen).forEach(function (i) {
            var it = run.items[i];
            if (ckOpen[i] && it && (!ckCache[i] || ckCache[i].sig !== sig(it))) loadItem(parseInt(i, 10));
        });
    }

    function toggleItem(i) {
        ckOpen[i] = !ckOpen[i];
        if (ckOpen[i] && (!ckCache[i] || !lastRun || ckCache[i].sig !== sig(lastRun.items[i]))) loadItem(i);
        renderRun(lastRun);
    }

    function step(icon, cls, text, extra) {
        return '<li class="ck-step ' + cls + '"><span class="ck-step-i">' + icon + '</span><div><div>' + text + '</div>'
            + (extra || '') + '</div></li>';
    }

    function loadItem(i) {
        var slug = selSlug;
        fetch('/tasks/' + slug + '/run/item/' + i).then(function (r) { return r.json(); }).then(function (d) {
            if (slug !== selSlug || !d.item) return;
            var it = d.item, mode = d.mode, h = '<ul class="ck-steps">';
            if (it.url) h += step('&#128279;', 'info', '<a href="' + esc(it.url) + '" target="_blank" rel="noopener">' + esc(it.url) + '</a>');
            if (it.start) h += step('&#9679;', 'info', 'Started ' + esc(fmtClock(it.start)));
            if (it.files) {
                var names = it.file_names.map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('')
                    + (it.more_files ? '<li>… and ' + it.more_files + ' more</li>' : '');
                h += step('&#10003;', 'ok', 'Downloaded ' + plural(it.files, 'file')
                    + (it.size && !(it.pack && it.pack.exists) ? ' (' + fmtBytes(it.size) + ')' : ''),
                    '<details class="ck-files"><summary>Show file names</summary><ol>' + names + '</ol></details>');
            }
            if (it.skipped) h += step('&#8631;', 'skip', 'Skipped ' + plural(it.skipped, 'file') + ' that were already downloaded');
            if (it.pack) {
                if (it.pack.exists) h += step('&#128230;', 'ok', 'Packed (merged) into <strong>' + esc(it.pack.name) + '</strong>' + (it.pack.size ? ' — ' + fmtBytes(it.pack.size) : ''));
                else if (it.status === 'done' || it.status === 'failed') h += step('&#10140;', 'info', 'Packed file <strong>' + esc(it.pack.name) + '</strong> is no longer in the download folder (moved or deleted since).');
                else if (it.status === 'running') h += step('&#9203;', 'info', 'Will be packed into <strong>' + esc(it.pack.name) + '</strong> when the gallery finishes');
            }
            if (it.waits) h += step('&#9888;', 'warn', 'The site rate-limited this download ' + plural(it.waits, 'time') + ' (the app waited and continued)');
            if (it.error_lines && it.error_lines.length)
                h += step('&#10005;', 'bad', plural(it.errors, 'error'), '<pre class="ck-err">' + esc(it.error_lines.join('\n')) + '</pre>');
            if (it.cleaned) h += step('&#129529;', 'info', 'Half-downloaded gallery removed after Stop, so the next run starts it fresh');
            if (it.end && it.status !== 'running') h += step('&#9679;', 'info', 'Finished ' + esc(fmtClock(it.end)) + (it.duration != null ? ' · took ' + fmtSecs(it.duration) : ''));
            if (it.folder) h += step('&#128193;', 'info', 'Folder: <code>' + esc(it.folder) + '</code>');
            h += '</ul>';
            ckCache[i] = { sig: sig(it), html: h };
            var box = document.querySelector('.ck-detail[data-for="' + i + '"]');
            if (box) box.innerHTML = h;
        }).catch(function () {});
    }

    function loadRun() {
        if (!selSlug || runFetching) return;
        runFetching = true;
        var slug = selSlug;
        fetch('/tasks/' + slug + '/run').then(function (r) { return r.json(); }).then(function (d) {
            runFetching = false;
            if (slug !== selSlug) return;
            if (lastRunSlug !== slug) { ckOpen = {}; ckCache = {}; ckShowAll = false; lastRunSlug = slug; }
            renderRun(d.run || null);
            renderDownload(d.download || null);
        }).catch(function () { runFetching = false; });
    }
    var lastRunSlug = null;

    /** "Downloading now" bar under the donut: percent of the video file downloading right now (hidden otherwise). */
    function renderDownload(dl) {
        var card = $('dlCard');
        card.hidden = !dl;
        if (!dl) return;
        var pct = Math.max(0, Math.min(100, dl.pct | 0));
        $('dlPct').textContent = pct + '%';
        $('dlBar').firstElementChild.style.width = pct + '%';
        $('dlBar').setAttribute('aria-valuenow', pct);
        $('dlDetail').textContent = dl.detail || '';
    }

    /* ── Stats tab: detailed report per run ────────────────────────────── */
    var statsRuns = [], statsFilter = 'all';
    function loadStats() {
        if (!selSlug) return;
        var slug = selSlug;
        var btn  = document.querySelector('.t-item[data-slug="' + slug + '"]');
        var api  = btn ? btn.dataset.historyApi : '/tasks/' + slug + '/history';
        statsContent.innerHTML = '<span class="text-muted">Loading&hellip;</span>';
        Promise.all([
            fetch('/tasks/' + slug + '/runs').then(function (r) { return r.json(); }),
            fetch('/tasks/' + slug + '/run').then(function (r) { return r.json(); }),
            fetch(api).then(function (r) { return r.json(); }),
            fetch('/tasks/' + slug + '/logs/archived').then(function (r) { return r.json(); })
        ]).then(function (res) {
            if (slug !== selSlug) return;
            statsRuns = res[0].runs || [];
            var live = res[1].run;
            var opts = [];
            if (live && (live.running || !statsRuns.length || statsRuns[0].started !== live.started))
                opts.push({ id: '__live', label: (live.running ? 'Current run (live) — ' : 'Last run — ') + fmtClock(live.started_ts), run: live });
            statsRuns.forEach(function (r) {
                opts.push({ id: r.id, label: fmtClock(r.started_ts) + ' — ' + r.result + ' — ' + fmtSecs(r.duration) });
            });
            var html = '';
            if (opts.length) {
                html += '<div class="st-pick"><label for="statsRun" class="form-label mb-0">Run</label>'
                    + '<select id="statsRun" class="form-select">' + opts.map(function (o) {
                        return '<option value="' + esc(o.id) + '">' + esc(o.label) + '</option>'; }).join('') + '</select></div>'
                    + '<div id="statsBody"></div>';
            } else {
                html += '<p class="text-muted">No detailed run reports yet. They are saved from the next run on.</p>';
            }
            var hist = res[2].runs || [];
            if (hist.length) {
                html += '<details class="st-older"><summary>All runs (' + hist.length + ')</summary>'
                    + '<table class="table table-sm st-table"><thead><tr><th>Started</th><th>Result</th><th>Duration</th></tr></thead><tbody>';
                hist.slice(0, 50).forEach(function (r) {
                    var res2 = r.stopped ? '<span class="text-warning">stopped</span>' : r.success ? '<span class="text-success">ok</span>' : '<span class="text-danger">failed</span>';
                    html += '<tr><td>' + fmtDate(r.ts) + '</td><td>' + res2 + '</td><td>' + fmtDur(r.duration) + '</td></tr>';
                });
                html += '</tbody></table></details>';
            }
            var arch = res[3];
            if (arch.files && arch.files.length) {
                html += '<details class="st-older"><summary>Saved logs (' + arch.files.length + ')</summary><ul class="list-unstyled mb-0">';
                arch.files.forEach(function (f) {
                    var ts = f.ts.replace('T', ' ').replace(/(\d{2})(\d{2})(\d{2})$/, '$1:$2:$3');
                    html += '<li class="mb-1"><a href="/tasks/' + slug + '/logs/archived/' + f.name + '">' + ts
                        + '</a> <span class="text-muted">(' + fmtBytes(f.size) + ')</span></li>';
                });
                html += '</ul></details>';
            }
            statsContent.innerHTML = html;
            var sel = $('statsRun');
            if (sel) {
                var show = function () {
                    var o = opts.filter(function (x) { return x.id === sel.value; })[0];
                    if (o.run) renderStats(o.run);
                    else fetch('/tasks/' + slug + '/runs/' + o.id).then(function (r) { return r.json(); })
                        .then(function (d) { if (d.run) renderStats(d.run); });
                };
                sel.addEventListener('change', show);
                show();
            }
        }).catch(function () {
            statsContent.innerHTML = '<span class="text-danger">Failed to load stats.</span>';
        });
    }

    function renderStats(run) {
        var c = run.counts, t = run.totals, secs = run.duration || 0;
        var perMin = secs > 0 ? (t.files / (secs / 60)).toFixed(1) : '—';
        var mbs = secs > 0 && t.bytes ? (t.bytes / 1e6 / secs).toFixed(2) + ' MB/s' : '—';
        var result = run.running ? 'Running' : run.result === 'success' ? (c.failed ? 'Finished with errors' : 'Successful')
            : run.result === 'stopped' ? 'Stopped' : run.result === 'failed' ? 'Failed' : run.result;
        var cards = [
            ['Result', result, run.running ? 'run' : run.result === 'success' && !c.failed ? 'ok' : run.result === 'stopped' ? 'stop' : 'bad'],
            ['Started', fmtClock(run.started_ts)],
            ['Finished', run.running ? 'still running' : fmtClock(run.ended_ts)],
            ['Duration', fmtSecs(run.duration)],
            ['URLs', run.seen + ' of ' + run.total + ' processed'],
            ['Galleries', c.done + ' downloaded · ' + c.skipped + ' already had · ' + c.failed + ' failed'],
            ['Images downloaded', t.files.toLocaleString()],
            ['Images skipped', t.skipped.toLocaleString()],
            ['Total size', fmtSize(t.bytes)],
            ['Speed', perMin + ' images/min · ' + mbs],
            ['Rate-limit waits', String(t.waits)],
            ['Errors', String(t.errors)],
            ['URL list', (run.source || 'urls.txt') + (run.input && run.input !== 'urls.txt' ? ' (this run: ' + run.input + ')' : '')],
            ['Mode', run.mode ? run.mode.toUpperCase() + ' (one file per gallery)' : 'Folder (loose images)'],
            ['Download folder', run.destination]
        ];
        var html = '<div class="st-cards">' + cards.map(function (k) {
            return '<div class="st-card' + (k[2] ? ' ' + k[2] : '') + '"><div class="st-k">' + esc(k[0]) + '</div><div class="st-v">' + esc(k[1]) + '</div></div>';
        }).join('') + '</div>'
            + '<div class="st-cmd"><span class="st-k">Command</span><code>' + esc(run.command) + '</code></div>';
        var items = run.items || [];
        html += '<div class="st-filter" role="group">' + ['all', 'done', 'failed', 'skipped'].map(function (f) {
            var n = f === 'all' ? items.length : items.filter(function (i) { return i.status === f; }).length;
            return '<button type="button" class="t-filter-chip' + (statsFilter === f ? ' active' : '') + '" data-f="' + f + '">'
                + { all: 'All', done: 'Downloaded', failed: 'Failed', skipped: 'Already had' }[f] + ' (' + n + ')</button>';
        }).join('') + '</div>';
        var rows = items.filter(function (i) { return statsFilter === 'all' || i.status === statsFilter; });
        html += '<div class="st-table-wrap"><table class="table table-sm st-table"><thead><tr><th>#</th><th>Gallery / URL</th>'
            + '<th>Images</th><th>Size</th><th>Started</th><th>Finished</th><th>Duration</th><th>Status</th></tr></thead><tbody>';
        rows.forEach(function (it) {
            html += '<tr class="st-' + it.status + '"><td>' + it.n + '</td><td><div class="st-name">' + esc(it.name) + '</div>'
                + (it.url ? '<a class="st-url" href="' + esc(it.url) + '" target="_blank" rel="noopener">' + esc(it.url) + '</a>' : '')
                + (it.pack ? '<div class="st-pack">' + esc(it.pack.name) + '</div>' : '') + '</td>'
                + '<td>' + it.files + (it.skipped ? ' <span class="text-muted">(+' + it.skipped + ' skipped)</span>' : '') + '</td>'
                + '<td>' + fmtSize(it.size) + '</td><td>' + fmtTime(it.start) + '</td><td>' + fmtTime(it.end) + '</td>'
                + '<td>' + (it.duration != null ? fmtSecs(it.duration) : '—') + '</td>'
                + '<td><span class="st-badge ' + it.status + '">' + it.status + '</span></td></tr>';
        });
        if (!rows.length) html += '<tr><td colspan="8" class="text-muted">Nothing in this list.</td></tr>';
        html += '</tbody></table></div>';
        if (!run.timed) html += '<p class="text-muted small mt-2">This run was made before per-gallery times were recorded, so start/finish times per gallery are not available.</p>';
        var body = $('statsBody');
        body.innerHTML = html;
        body.querySelectorAll('.st-filter .t-filter-chip').forEach(function (b) {
            b.addEventListener('click', function () { statsFilter = b.dataset.f; renderStats(run); });
        });
    }


  /* ── Remembered view (panel, task, tab) ───────────────────────────────── */
  var VIEW_KEY = 'ssr-tasks-view';
  function saveView() {
    var panel = !pNew.hidden ? 'new' : (selSlug && !pTask.hidden ? 'task' : 'empty');
    try { localStorage.setItem(VIEW_KEY, JSON.stringify({ panel: panel, slug: selSlug, tab: activeTab })); } catch (e) {}
  }
  function loadView() { try { return JSON.parse(localStorage.getItem(VIEW_KEY) || '{}') || {}; } catch (e) { return {}; } }

  /* ── Panels and tabs ─────────────────────────────────────────────────── */
  function showPanel(p) {
    pEmpty.hidden = p !== 'empty'; pNew.hidden = p !== 'new'; pTask.hidden = p !== 'task';
    if (p !== 'task') stopLog();
  }
  function switchTab(t) {
    if (!TABS[t]) t = 'details';
    activeTab = t;
    Object.keys(TABS).forEach(function (k) { $(TABS[k]).hidden = k !== t; });
    document.querySelectorAll('.t-tab').forEach(function (b) { b.classList.toggle('on', b.dataset.tab === t); b.setAttribute('aria-selected', b.dataset.tab === t); });
    if (t === 'logs' && selSlug) startLog(); else stopLog();
    if (t === 'recent' && selSlug && recentOn()) loadRecent(true);
    if (t === 'stats' && selSlug) loadStats();
    if (t === 'details' && selSlug) loadRun();
    saveView();
  }

  /* ── Progress in the list, Retry button ──────────────────────────────── */
  function getProg(btn) { try { return JSON.parse(btn.dataset.progress || 'null'); } catch (e) { return null; } }
  function renderItemProgress(btn) {
    var prog = getProg(btn), show = !!(prog && prog.total > 1 && btn.dataset.status === 'running');
    var el = btn.querySelector('[data-prog]'), bar = btn.querySelector('.t-item-bar');
    el.textContent = show ? '· ' + prog.done + '/' + prog.total : '';
    bar.hidden = !show;
    if (show) bar.firstElementChild.style.width = Math.min(100, prog.done / prog.total * 100).toFixed(1) + '%';
  }
  function renderRetry(btn) {
    var n = +btn.dataset.failed || 0;
    $('fRetry').hidden = !(n > 0 && btn.dataset.status !== 'running');
    $('bRetry').innerHTML = '&#8635; Retry failed (' + n + ')';
  }
  function renderControls(status) {
    var running = status === 'running';
    $('fRun').hidden = running; $('fStop').hidden = !running;
    var b = $('bPause');
    if (status === 'paused') { b.innerHTML = '&#9658; Unpause'; b.className = 't-btn t-btn-run'; }
    else { b.innerHTML = '&#10074;&#10074; Pause'; b.className = 't-btn t-btn-pause'; }
  }

  /* ── Task type: Reading or Video & audio ─────────────────────────────── */
  // Video tasks show their own options and hide the comic-only ones; p is 'c' (New) or 'e' (Edit).
  // Missing chapters of a reading task: one row per series with a "Fetch them" button (action fetch_missing).
  function loadMissingChapters(slug, btn) {
    var box = $('dMissing');
    box.hidden = true;
    if (btn.dataset.kind === 'video') return;
    fetch('/api/tasks/' + encodeURIComponent(slug) + '/missing-chapters').then(function (r) { return r.json(); })
      .then(function (data) {
        if (slug !== selSlug || !data.series || !data.series.length) return;   // another task was picked meanwhile
        var list = $('dMissingList');
        list.textContent = '';
        data.series.forEach(function (s) {
          var f = document.createElement('form');
          f.method = 'post'; f.action = btn.dataset.actionUrl; f.className = 'd-flex align-items-center gap-2 mb-1';
          var shown = s.missing.slice(0, 15).join(', ') + (s.missing.length > 15 ? ' … (' + s.missing.length + ')' : '');
          var label = document.createElement('span');
          label.className = 'small text-break';
          label.textContent = s.series + ': ' + shown;
          [['action', 'fetch_missing'], ['series', s.series], ['chapters', s.missing.join(',')]].forEach(function (kv) {
            var i = document.createElement('input');
            i.type = 'hidden'; i.name = kv[0]; i.value = kv[1]; f.appendChild(i);
          });
          var b = document.createElement('button');
          b.type = 'submit'; b.className = 't-btn t-btn-action'; b.textContent = 'Fetch them';
          b.disabled = !s.url;
          if (!s.url) b.title = 'Run the task once first.';
          f.appendChild(label); f.appendChild(b);
          list.appendChild(f);
        });
        $('dMissingSum').textContent = 'Missing chapters (' + data.series.length + ' series)';
        box.hidden = false;
      }).catch(function () {});
  }

  function syncKind(p) {
    var video = $(p + 'KindVideo').checked, audio = $(p + 'VideoMode').value === 'audio';
    $(p + 'VideoOpts').hidden = !video;
    $(p + 'ReadingOpts').hidden = video;
    $(p + 'MoveWrap').hidden = video;
    $(p + 'Presets').hidden = video;   // the command presets are for comic and gallery sites
    $(p + 'VideoQuality').disabled = audio;
    $(p + 'VideoSubs').disabled = audio;
    $(p + 'VideoAudioWrap').hidden = $(p + 'VideoMode').value === 'video';   // video only has no sound
    $(p + 'VideoAudioExtras').hidden = !audio;      // splitting and evening out volume are for audio files
    $(p + 'VideoSubsRow').hidden = audio;           // audio files have no subtitles
    var d = $(p + 'Dest');
    if (d.dataset.video) d.placeholder = video ? d.dataset.video : d.dataset.reading;
  }
  ['c', 'e'].forEach(function (p) {
    [p + 'KindReading', p + 'KindVideo', p + 'VideoMode'].forEach(function (id) {
      $(id).addEventListener('change', function () { syncKind(p); });
    });
  });
  // New task: pick the type from the first link until the user chooses one themselves.
  var kindChosen = false, kindTimer = null;
  ['cKindReading', 'cKindVideo'].forEach(function (id) { $(id).addEventListener('click', function () { kindChosen = true; }); });
  $('cUrls').addEventListener('input', function () {
    clearTimeout(kindTimer);
    kindTimer = setTimeout(function () {
      var first = ($('cUrls').value.split(/\r?\n/).map(function (l) { return l.trim(); }).filter(Boolean)[0]) || '';
      if (kindChosen || !/^https?:\/\//.test(first)) return;
      fetch('/api/url-kind?url=' + encodeURIComponent(first)).then(function (r) { return r.json(); }).then(function (d) {
        if (kindChosen) return;
        $(d.kind === 'video' ? 'cKindVideo' : 'cKindReading').checked = true;
        syncKind('c');
      }).catch(function () {});
    }, 700);
  });

  /* ── Selecting a task ────────────────────────────────────────────────── */
  var editDraftOpts = {
    afterRestore: function () {
      syncSchedule('e'); syncKind('e'); eCmdH.value = eCmd.value;
      if (eUrls.value.trim()) { eUrls.hidden = false; $('urlGate').hidden = true; $('eKeepUrls').value = '0'; urlsLoaded = true; }
    },
    afterReset: function () { resetUrlGate(); syncSchedule('e'); eCmdH.value = eCmd.value; }
  };

  function selectTask(btn) {
    var slug = btn.dataset.slug;
    if (slug !== selSlug) { urlsLoaded = false; recentLoaded = false; }
    selSlug = slug;
    selUrlCount = +btn.dataset.urlCount || 0;
    selUrlsApi = btn.dataset.urlsApi;
    selHasCookies = btn.dataset.hasCookies === '1';
    document.querySelectorAll('.t-item').forEach(function (b) { b.classList.toggle('sel', b === btn); });

    var st = btn.dataset.status || 'idle';
    $('dName').textContent = btn.dataset.name;
    $('dStatus').className = 't-det-status ' + dotClass(st, btn.dataset.lastRun);
    $('dStatus').textContent = st;
    $('dSched').textContent = describeSchedule(btn.dataset.schedule);
    $('dNextRun').textContent = fmtNext(btn.dataset.nextRun);
    $('dLastRun').textContent = fmtDate(btn.dataset.lastRun);
    $('dUrlCount').textContent = fmtCount(selUrlCount);
    $('dDest').textContent = btn.dataset.destination || '—';
    $('dTimeout').textContent = btn.dataset.timeout ? btn.dataset.timeout + ' s' : '—';
    $('dLastError').hidden = !(btn.dataset.lastError && st === 'error');
    $('dLastErrorText').textContent = btn.dataset.lastError || '';
    ['fRun', 'fStop', 'fPause', 'fRetry', 'fAddUrls', 'fDuplicate', 'fClearLogs', 'fDeleteArchive', 'fDeleteCookies', 'fDelete']
      .forEach(function (id) { $(id).action = btn.dataset.actionUrl; });
    $('bDlLogs').href = btn.dataset.logsDlUrl;
    $('bDlLogTxt').href = btn.dataset.logsDlUrl + '?plain=1';
    $('bDelArchive').hidden = btn.dataset.hasArchive !== '1';
    $('bDelCookies').hidden = !selHasCookies;
    renderControls(st);
    renderRetry(btn);

    // Edit form (save the previous task's draft first)
    if (window.ArtForms) ArtForms.flush(fEdit);
    $('eOrigSlug').value = slug;
    $('eName').value = btn.dataset.name;
    $('eDest').value = btn.dataset.destination || '';
    if ($('eMoveTo')) $('eMoveTo').value = btn.dataset.moveTo || '';
    var isVideo = btn.dataset.kind === 'video', vopts = {};
    try { vopts = JSON.parse(btn.dataset.video || '{}'); } catch (e) {}
    $(isVideo ? 'eKindVideo' : 'eKindReading').checked = true;
    if (isVideo) {
      $('eVideoQuality').value = vopts.quality || '1080';
      $('eVideoPlaylist').checked = vopts.playlist !== false;
      $('eVideoMode').value = vopts.mode || (vopts.audio_only ? 'audio' : 'both');
      $('eVideoAudio').value = vopts.audio || 'medium';
      $('eVideoSponsor').checked = vopts.sponsor_marks !== false;
      $('eVideoSubLangs').value = vopts.sub_langs || 'en';
      $('eVideoAutoSubs').checked = !!vopts.auto_subs;
      $('eVideoSplit').checked = !!vopts.split_chapters;
      $('eVideoNormalize').checked = !!vopts.normalize;
      $('eVideoSkipShorts').checked = vopts.skip_shorts !== false;
      $('eVideoSkipLive').checked = !!vopts.skip_live;
      $('eVideoMinMinutes').value = vopts.min_minutes || 0;
      $('eVideoAfterDate').value = vopts.after_date || '';
      $('eVideoKeepNewest').value = vopts.keep_newest || 0;
      $('eVideoSubs').checked = !!vopts.subtitles;
    }
    var ropts = {};
    try { ropts = JSON.parse(btn.dataset.reading || '{}'); } catch (e) {}
    $('eReadingDirection').value = ropts.direction || '';
    $('eReadingGroups').value = ropts.groups || '';
    syncKind('e');
    loadMissingChapters(slug, btn);
    $('eSched').value = btn.dataset.schedule || '';
    $('eModeCron').checked = !!btn.dataset.schedule;
    $('eModeManual').checked = !btn.dataset.schedule;
    $('eOauthSite').value = btn.dataset.oauthSite || '';
    eCmd.value = eCmdH.value = btn.dataset.command || '';
    document.querySelectorAll('.gde').forEach(function (cb) { cb.checked = hasFlag(eCmd.value, cb.dataset.flag); });
    $('eUrlCntLbl').textContent = selUrlCount ? '(' + fmtCount(selUrlCount) + ')' : '';
    $('eCookieStatus').innerHTML = selHasCookies ? '<span class="text-success">&#10003; cookies.txt present</span>' : '<span class="text-muted">No cookies file</span>';
    syncSchedule('e', true);
    resetUrlGate();
    if (window.ArtForms) ArtForms.attach(fEdit, 'tasks:edit:' + slug, editDraftOpts);
    if (window.__ePresets) window.__ePresets.refresh();

    showPanel('task');
    switchTab(activeTab);
    if (window.innerWidth < 768) pTask.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  /* ── Schedule fields ─────────────────────────────────────────────────── */
  // A Recurring schedule is picked with Time + Days + Repeat boxes and saved as a cron schedule:
  //   Daily "MM HH * * *" · Weekly "MM HH * * mon,thu" · Monthly "MM HH 1-7 * sun" (the first Sunday of each month:
  //   a day 1-7 that is also a Sunday; the scheduler needs both to match). Custom shows the cron text itself.
  // Day names (not numbers) are used because the scheduler and cron number the weekdays differently.
  var DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
  var DAY_NAMES = { mon: 'Monday', tue: 'Tuesday', wed: 'Wednesday', thu: 'Thursday', fri: 'Friday', sat: 'Saturday', sun: 'Sunday' };
  var CRON_RE = /^(\d{1,2}) (\d{1,2}) (\*|1-7) \* (\*|[a-z]{3}(?:,[a-z]{3})*)$/;

  function schedDays(p) { return DAYS.filter(function (d) { return $(p + 'Day' + d.charAt(0).toUpperCase() + d.slice(1)).checked; }); }
  function schedFreq(p) { var r = document.querySelector('#' + p + 'SchedBox input[name="sched_freq"]:checked'); return r ? r.value : 'daily'; }
  function pad2(n) { return (n < 10 ? '0' : '') + n; }
  // "Monday", "Monday and Thursday", "Monday, Wednesday and Friday" - in week order.
  function dayWords(days) {
    var names = DAYS.filter(function (d) { return days.indexOf(d) >= 0; }).map(function (d) { return DAY_NAMES[d]; });
    return names.length > 1 ? names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1] : names.join('');
  }

  // Fill the boxes from a saved cron schedule; anything the boxes can't show opens as Custom.
  function loadSchedule(p, cron) {
    var m = CRON_RE.exec((cron || '').trim()), freq = 'custom';
    if (!cron) { m = null; freq = 'daily'; }
    if (m && +m[1] < 60 && +m[2] < 24) {
      var days = m[4] === '*' ? [] : m[4].split(',');
      if (days.every(function (d) { return DAYS.indexOf(d) >= 0; })) {
        freq = m[3] === '1-7' ? (days.length ? 'monthly' : 'custom') : (days.length ? 'weekly' : 'daily');
        if (freq !== 'custom') {
          $(p + 'SchedTime').value = pad2(+m[2]) + ':' + pad2(+m[1]);
          DAYS.forEach(function (d) { $(p + 'Day' + d.charAt(0).toUpperCase() + d.slice(1)).checked = days.indexOf(d) >= 0; });
        }
      }
    }
    if (!cron) $(p + 'SchedTime').value = '15:00';
    document.querySelectorAll('#' + p + 'SchedBox input[name="sched_freq"]').forEach(function (r) { r.checked = r.value === freq; });
  }

  // Write the cron schedule from the boxes (Custom leaves the typed text alone) and explain it in words.
  function buildSchedule(p) {
    var freq = schedFreq(p), box = $(p + 'Sched'), time = $(p + 'SchedTime'), help = $(p + 'SchedHelp');
    var days = schedDays(p), first = $(p + 'DayMon'), m = /^([01]?\d|2[0-3]):([0-5]\d)$/.exec(time.value.trim());
    var custom = freq === 'custom';
    box.hidden = !custom; time.disabled = custom;
    DAYS.forEach(function (d) { $(p + 'Day' + d.charAt(0).toUpperCase() + d.slice(1)).disabled = custom || freq === 'daily'; });
    time.setCustomValidity(custom || m ? '' : 'Enter a 24-hour time, e.g. 15:00');
    first.setCustomValidity(!custom && freq !== 'daily' && !days.length ? 'Tick at least one day' : '');
    if (custom) {
      help.innerHTML = 'Cron: minute hour day month weekday. <code>0 3 * * *</code> = every night at 03:00 · <code>*/30 * * * *</code> = every 30 minutes';
      return;
    }
    if (!m || (freq !== 'daily' && !days.length)) { help.textContent = ''; return; }
    var at = pad2(+m[1]) + ':' + m[2], names = dayWords(days);
    box.value = +m[2] + ' ' + +m[1] + ' ' + (freq === 'monthly' ? '1-7' : '*') + ' * ' + (freq === 'daily' ? '*' : days.join(','));
    help.textContent = freq === 'daily' ? 'Runs every day at ' + at + ' (24-hour time, by the clock on this PC).' :
      freq === 'weekly' ? 'Runs every ' + names + ' at ' + at + '.' :
      'Runs on the first ' + names + ' of each month at ' + at + '.';
  }

  // Manual / Recurring switch. fromSaved: fill the boxes from the "schedule" field first (when a task is opened).
  function syncSchedule(p, fromSaved) {
    var cron = $(p + 'ModeCron').checked, box = $(p + 'Sched');
    if (fromSaved) loadSchedule(p, box.value);
    $(p + 'SchedBox').hidden = !cron; $(p + 'SchedHelp').hidden = !cron;
    box.disabled = !cron;
    if (!cron) { box.hidden = true; box.value = ''; $(p + 'SchedTime').setCustomValidity(''); $(p + 'DayMon').setCustomValidity(''); return; }
    buildSchedule(p);
  }

  // Short words for the task details panel ("Weekly: Monday at 15:00"); other schedules show as cron.
  function describeSchedule(cron) {
    var m = CRON_RE.exec((cron || '').trim());
    if (!cron) return 'Manual only (on demand)';
    if (!m || +m[1] > 59 || +m[2] > 23) return cron;
    var at = pad2(+m[2]) + ':' + pad2(+m[1]), days = m[4] === '*' ? '' : dayWords(m[4].split(','));
    if (m[3] === '1-7') return days ? 'Monthly: the first ' + days + ' at ' + at : cron;
    return days ? 'Weekly: ' + days + ' at ' + at : 'Daily at ' + at;
  }

  /* ── URL list in the edit form (loaded on request) ───────────────────── */
  function resetUrlGate() {
    eUrls.hidden = true; eUrls.value = ''; $('urlGate').hidden = false; $('eKeepUrls').value = '1';
    var msg = $('urlGateMsg'), b = $('bLoadUrls');
    if (selUrlCount > 100000) { msg.textContent = fmtCount(selUrlCount) + ' - too many to edit in the browser; upload a new list instead.'; b.hidden = true; }
    else if (!selUrlCount) { msg.textContent = 'No URLs yet.'; b.hidden = true; }
    else { msg.textContent = fmtCount(selUrlCount) + ' - load them to edit, or upload a new list below.'; b.hidden = false; b.disabled = false; }
  }
  function loadUrls() {
    var b = $('bLoadUrls'); b.disabled = true; $('urlGateMsg').textContent = 'Loading…';
    fetch(selUrlsApi).then(function (r) { return r.json(); }).then(function (d) {
      eUrls.value = d.content || ''; eUrls.hidden = false; $('urlGate').hidden = true; $('eKeepUrls').value = '0'; urlsLoaded = true;
    }).catch(function () { $('urlGateMsg').textContent = 'Could not load the URLs.'; b.disabled = false; });
  }

  /* ── Command box ↔ tick boxes ────────────────────────────────────────── */
  function escRe(re) { return re.replace(/[-[\]{}()*+?.,\\^$|#\s]/g, '\\$&'); }
  function hasFlag(cmd, flag) { return new RegExp('(^|\\s)' + escRe(flag) + '(?=\\s|$)').test(cmd || ''); }
  function setFlag(box, hidden, flag, on) {
    var cmd = box.value;
    if (on && !hasFlag(cmd, flag)) cmd = cmd.indexOf('--input-file') >= 0 ? cmd.replace('--input-file', flag + ' --input-file') : cmd.trim() + ' ' + flag;
    if (!on) cmd = cmd.replace(new RegExp('\\s*' + escRe(flag) + '(?=\\s|$)', 'g'), '');
    box.value = hidden.value = cmd.replace(/\s+/g, ' ').trim();
    box.dispatchEvent(new Event('input', { bubbles: true }));
  }
  // A new task starts with the server's default command (it includes the download archive), plus any
  // ticked "gallery-dl options" boxes when those are shown (Config > Task Scheduler).
  function defaultCreateCmd() {
    var cmd = cCmd.dataset.default || 'gallery-dl --input-file urls.txt';
    document.querySelectorAll('.gdc:checked').forEach(function (cb) {
      if (!hasFlag(cmd, cb.dataset.flag)) cmd = cmd.replace(' --input-file', ' ' + cb.dataset.flag + ' --input-file');
    });
    cCmd.value = cCmdH.value = cmd;
    document.querySelectorAll('.gdc').forEach(function (cb) { cb.checked = hasFlag(cmd, cb.dataset.flag); });
  }

  /* ── Live log ────────────────────────────────────────────────────────── */
  function colorize(t) {
    t = t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\x1b\[[0-9;]*m/g, '');
    return t.replace(/\[(error|warning|info|debug)\]/gi, function (m, lvl) { return '<span class="log-' + lvl.toLowerCase() + '">' + m + '</span>'; });
  }
  function renderLog() {
    logBox.innerHTML = '<pre>' + colorize(logBuffer || '(nothing logged yet)') + '</pre>';
    if (autoScroll) logBox.scrollTop = logBox.scrollHeight;
  }
  function stopLog() {
    if (logSource) { logSource.close(); logSource = null; }
    if (logTimer) { clearInterval(logTimer); logTimer = null; }
  }
  function fetchLog() {
    fetch('/tasks/' + selSlug + '/logs?tail=' + LOG_LINES).then(function (r) { return r.json(); })
      .then(function (d) { logBuffer = d.content || ''; renderLog(); }).catch(function () {});
  }
  function startLog() {
    stopLog();
    $('logStatusText').textContent = (logLive ? 'Live' : 'Paused') + ' · last ' + LOG_LINES + ' lines shown';
    if (!logLive) { fetchLog(); return; }
    logSource = new EventSource('/tasks/' + selSlug + '/logs/stream');
    logSource.onmessage = function (e) {
      var d = JSON.parse(e.data);
      logBuffer = d.reset ? (d.content || '') : logBuffer + (d.content || '');
      var lines = logBuffer.split('\n');
      if (lines.length > LOG_LINES + 20) logBuffer = lines.slice(-LOG_LINES).join('\n');
      renderLog();
    };
    logSource.onerror = function () { stopLog(); logTimer = setInterval(fetchLog, 3000); };
  }

  /* ── Recent thumbnails ───────────────────────────────────────────────── */
  function loadRecent(force) {
    if (!selSlug || (recentLoaded && !force)) return;
    var grid = $('recentGrid');
    grid.innerHTML = '<p class="text-muted">Loading…</p>';
    fetch('/tasks/' + selSlug + '/recent').then(function (r) { return r.json(); }).then(function (d) {
      recentLoaded = true;
      var items = d.items || [];
      if (!items.length) { grid.innerHTML = '<p class="text-muted">No recent image or video files (CBZ/ZIP downloads are packed, so there is nothing to preview).</p>'; return; }
      grid.innerHTML = items.map(function (it) {
        return '<a class="r-item' + (it.is_image ? '' : ' r-item-video') + '" href="' + it.url + '" target="_blank" rel="noopener">'
          + (it.is_image ? '<img src="' + it.url + '" loading="lazy" alt="">' : '<span>&#127916;</span>')
          + '<span class="r-item-label">' + it.filename.replace(/</g, '&lt;') + '</span></a>';
      }).join('');
    }).catch(function () { grid.innerHTML = '<p class="text-danger">Could not load recent files.</p>'; });
  }

  /* ── Status polling ──────────────────────────────────────────────────── */
  function pollStatus() {
    fetch('/api/tasks').then(function (r) { return r.json(); }).then(function (list) {
      list.forEach(function (t) {
        var btn = item(t.slug); if (!btn) return;
        btn.dataset.status = t.status;
        if (t.last_run) btn.dataset.lastRun = t.last_run;
        btn.dataset.nextRun = t.next_run || '';
        btn.dataset.hasArchive = t.has_archive ? '1' : '0';
        btn.dataset.hasCookies = t.has_cookies ? '1' : '0';
        setArchived(btn, !!t.archived);
        btn.dataset.progress = t.progress ? JSON.stringify(t.progress) : '';
        btn.dataset.failed = t.failed || 0;
        if (t.destination) btn.dataset.destination = t.destination;
        btn.querySelector('[data-sstatus]').className = 't-dot ' + dotClass(t.status, btn.dataset.lastRun);
        btn.querySelector('[data-stext]').textContent = t.status;
        var nx = btn.querySelector('.t-item-next'); if (nx) nx.textContent = fmtNext(t.next_run);
        renderItemProgress(btn);
        if (t.slug === selSlug) {
          $('dStatus').className = 't-det-status ' + dotClass(t.status, t.last_run);
          $('dStatus').textContent = t.status;
          $('dLastRun').textContent = fmtDate(t.last_run);
          $('dNextRun').textContent = fmtNext(t.next_run);
          $('bDelArchive').hidden = !t.has_archive;
          $('bDelCookies').hidden = !t.has_cookies;
          renderControls(t.status);
          renderRetry(btn);
          if (activeTab === 'details') loadRun();
        }
      });
      applyFilters();
      if (sortBy === 'failed' || sortBy === 'last') sortList();
    }).catch(function () {});
  }
  function loadQueue() {
    fetch('/api/queue').then(function (r) { return r.json(); }).then(function (d) {
      var max = d.max_concurrent || 1;
      $('queueVal').textContent = d.running + ' / ' + max + ' running';
      $('queueFill').style.width = Math.min(100, d.running / max * 100) + '%';
      $('queueSub').textContent = d.queued ? d.queued + ' waiting in the queue' : (d.running ? 'Working' : 'Idle');
    }).catch(function () {});
  }
  function loadDisk() {
    fetch('/api/disk').then(function (r) { return r.json(); }).then(function (d) {
      if (d.error) return;
      var pct = d.used / d.total * 100;
      $('diskVal').textContent = fmtBytes(d.used) + ' / ' + fmtBytes(d.total);
      $('diskFill').style.width = pct.toFixed(1) + '%';
      $('diskFill').classList.toggle('danger', pct >= 90);
      $('diskSub').textContent = fmtBytes(d.free) + ' free (' + Math.round(pct) + '% used)';
    }).catch(function () {});
  }

  /* ── Search + status filter ──────────────────────────────────────────── */
  var filter = 'all';
  try { filter = localStorage.getItem('ssr-task-filter') || 'all'; } catch (e) {}
  function applyFilters() {
    var q = $('taskSearch').value.trim().toLowerCase(), total = 0, archived = 0;
    document.querySelectorAll('.t-item').forEach(function (b) {
      var arch = b.dataset.archived === '1';
      if (arch) archived++; else total++;
      var okQ = !q || b.dataset.name.toLowerCase().indexOf(q) >= 0;
      // Archived tasks only show in the Archived view - never under All or a status.
      var okF = filter === 'archived' ? arch
        : filter === 'reading' || filter === 'video' ? (!arch && (b.dataset.kind || 'reading') === filter)
        : (!arch && (filter === 'all' || b.dataset.status === filter));
      b.hidden = !(okQ && okF);
    });
    var cnt = $('taskCount');
    if (cnt) cnt.textContent = total + ' task' + (total === 1 ? '' : 's') + (archived ? ' · ' + archived + ' archived' : '');
    document.querySelectorAll('.t-filter-chip').forEach(function (c) { c.classList.toggle('active', c.dataset.filter === filter); });
    $('taskSearchClear').hidden = !q;
  }

  /* ── Sort ────────────────────────────────────────────────────────────── */
  var sortBy = 'name';
  try { sortBy = localStorage.getItem('ssr-task-sort') || 'name'; } catch (e) {}
  function sortList() {
    var list = document.querySelector('.t-list'); if (!list) return;
    var rows = Array.prototype.slice.call(list.querySelectorAll('.t-item'));
    var num = function (b, k) { return parseFloat(b.dataset[k]) || 0; };
    rows.sort(function (a, b) {
      if (sortBy === 'last') return (b.dataset.lastRun || '').localeCompare(a.dataset.lastRun || '');
      if (sortBy === 'urls') return num(b, 'urlCount') - num(a, 'urlCount');
      if (sortBy === 'failed') return num(b, 'failed') - num(a, 'failed');
      return a.dataset.name.localeCompare(b.dataset.name, undefined, { numeric: true, sensitivity: 'base' });
    });
    rows.forEach(function (r) { list.appendChild(r); });
  }
  if ($('taskSort')) {
    $('taskSort').value = sortBy;
    $('taskSort').addEventListener('change', function () {
      sortBy = this.value;
      try { localStorage.setItem('ssr-task-sort', sortBy); } catch (e) {}
      sortList();
    });
  }

  /* ── Archive ─────────────────────────────────────────────────────────── */
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || '';
  function setArchived(btn, on) {
    btn.dataset.archived = on ? '1' : '0';
    btn.classList.toggle('archived', on);
    var a = btn.querySelector('[data-arch]');
    if (a) {
      var label = (on ? 'Unarchive ' : 'Archive ') + btn.dataset.name;
      a.setAttribute('aria-label', label);
      a.title = on ? 'Unarchive: show it under All again' : 'Archive: hide it from All (find it under Archived)';
    }
  }
  function toggleArchive(btn) {
    var on = btn.dataset.archived !== '1';
    fetch('/api/tasks/' + encodeURIComponent(btn.dataset.slug) + '/archive', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
      body: JSON.stringify({ archived: on })
    }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (d) {
      setArchived(btn, d.archived);
      applyFilters();
    }).catch(function () { alert('Could not ' + (on ? 'archive' : 'unarchive') + ' the task. Is Simple Site Rip still running?'); });
  }

  /* ── Select mode + bulk actions ──────────────────────────────────────── */
  var selecting = false, picked = new Set();
  function updateBulk() {
    $('bulkCount').textContent = picked.size + ' selected';
    fBulk.querySelectorAll('button[type="submit"]').forEach(function (b) { b.disabled = !picked.size; });
  }
  function setSelecting(on) {
    selecting = on;
    document.body.classList.toggle('t-selecting', on);
    fBulk.hidden = !on;
    $('btnSelect').classList.toggle('on', on);
    $('btnSelect').innerHTML = on ? '&#10005; Done' : '&#9745; Select';
    if (!on) { picked.clear(); document.querySelectorAll('.t-item.picked').forEach(function (b) { b.classList.remove('picked'); }); }
    updateBulk();
  }

  /* ── Start-up ────────────────────────────────────────────────────────── */
  document.querySelectorAll('.t-item').forEach(function (btn) {
    setArchived(btn, btn.dataset.archived === '1');
    var arch = btn.querySelector('[data-arch]');
    if (arch) {
      arch.addEventListener('click', function (e) { e.stopPropagation(); e.preventDefault(); toggleArchive(btn); });
      arch.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') { e.stopPropagation(); e.preventDefault(); toggleArchive(btn); }
      });
    }
    btn.addEventListener('click', function () {
      if (!selecting) { selectTask(btn); return; }
      var s = btn.dataset.slug;
      if (picked.has(s)) picked.delete(s); else picked.add(s);
      btn.classList.toggle('picked', picked.has(s));
      updateBulk();
    });
    var nx = btn.querySelector('.t-item-next'); if (nx) nx.textContent = fmtNext(btn.dataset.nextRun);
  });
  sortList();
  $('btnNew').addEventListener('click', function () {
    selSlug = null;
    document.querySelectorAll('.t-item.sel').forEach(function (b) { b.classList.remove('sel'); });
    showPanel('new'); saveView();
    if (window.innerWidth < 768) pNew.scrollIntoView({ behavior: 'smooth' });
  });
  document.querySelectorAll('.t-tab').forEach(function (b) { b.addEventListener('click', function () { switchTab(b.dataset.tab); }); });
  ['c', 'e'].forEach(function (p) {
    [$(p + 'ModeManual'), $(p + 'ModeCron')].forEach(function (r) { r.addEventListener('change', function () { syncSchedule(p); }); });
    $(p + 'SchedBox').addEventListener('input', function () { buildSchedule(p); });
    $(p + 'SchedBox').addEventListener('change', function (e) {
      // Weekly / Monthly with no day ticked yet: start with today's weekday.
      if (e.target.name === 'sched_freq' && e.target.value !== 'daily' && e.target.value !== 'custom' && !schedDays(p).length) {
        var today = DAYS[(new Date().getDay() + 6) % 7];
        $(p + 'Day' + today.charAt(0).toUpperCase() + today.slice(1)).checked = true;
      }
      buildSchedule(p);
    });
  });
  document.querySelectorAll('.gdc').forEach(function (cb) { cb.addEventListener('change', function () { setFlag(cCmd, cCmdH, cb.dataset.flag, cb.checked); }); });
  document.querySelectorAll('.gde').forEach(function (cb) { cb.addEventListener('change', function () { setFlag(eCmd, eCmdH, cb.dataset.flag, cb.checked); }); });
  cCmd.addEventListener('input', function () { cCmdH.value = cCmd.value; });
  eCmd.addEventListener('input', function () { eCmdH.value = eCmd.value; });
  $('bLoadUrls').addEventListener('click', loadUrls);
  $('bLogToggle').addEventListener('click', function () {
    logLive = !logLive;
    this.textContent = logLive ? 'Pause refresh' : 'Resume refresh';
    if (activeTab === 'logs' && selSlug) startLog();
  });
  $('bLogCopy').addEventListener('click', function () {
    var btn = this, text = (logBuffer || '').replace(/\x1b\[[0-9;]*m/g, '');   // without the colour codes
    function done(ok) {
      btn.innerHTML = ok ? '&#10003;' : '&#10005;';
      btn.title = ok ? 'Copied' : 'Could not copy';
      setTimeout(function () { btn.innerHTML = '&#128203;'; btn.title = 'Copy the log text'; }, 1500);
    }
    // navigator.clipboard only works on https or localhost; over plain http (e.g. from a phone on the home network)
    // fall back to the older select-and-copy way.
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(false); });
      return;
    }
    var ta = document.createElement('textarea');
    ta.value = text; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) {}
    ta.remove();
    done(ok);
  });
  logBox.addEventListener('scroll', function () { autoScroll = logBox.scrollTop + logBox.clientHeight >= logBox.scrollHeight - 10; });
  bRecentRefresh.addEventListener('click', function () { loadRecent(true); });
  var recentShow = $('recentShow');
  recentShow.checked = recentOn();
  applyRecentSwitch();
  recentShow.addEventListener('change', function () {
    try { localStorage.setItem('ssr-recent-show', recentShow.checked ? '1' : '0'); } catch (e) {}
    applyRecentSwitch();
    if (recentShow.checked) loadRecent(true);
  });
  $('ckToggle').addEventListener('click', function () {
    ckHidden = !ckHidden;
    try { localStorage.setItem('ssr-ck-hidden', ckHidden ? '1' : '0'); } catch (e) {}
    if (lastRun) renderRun(lastRun);
  });

  $('taskSearch').addEventListener('input', function () {
    try { sessionStorage.setItem('ssr-task-search', this.value); } catch (e) {}
    applyFilters();
  });
  $('taskSearchClear').addEventListener('click', function () { $('taskSearch').value = ''; try { sessionStorage.removeItem('ssr-task-search'); } catch (e) {} applyFilters(); });
  document.querySelectorAll('.t-filter-chip').forEach(function (c) {
    c.addEventListener('click', function () { filter = c.dataset.filter; try { localStorage.setItem('ssr-task-filter', filter); } catch (e) {} applyFilters(); });
  });
  try { $('taskSearch').value = sessionStorage.getItem('ssr-task-search') || ''; } catch (e) {}

  $('btnSelect').addEventListener('click', function () { setSelecting(!selecting); });
  $('bulkAll').addEventListener('click', function () {
    document.querySelectorAll('.t-item').forEach(function (b) { if (!b.hidden) { picked.add(b.dataset.slug); b.classList.add('picked'); } });
    updateBulk();
  });
  $('bulkNone').addEventListener('click', function () {
    picked.clear(); document.querySelectorAll('.t-item.picked').forEach(function (b) { b.classList.remove('picked'); }); updateBulk();
  });
  fBulk.addEventListener('submit', function (e) {
    var act = e.submitter ? e.submitter.value : '';
    if (!picked.size) { e.preventDefault(); return; }
    if (act === 'delete' && !confirm('Delete ' + picked.size + ' task(s)?\n\nTheir URL lists, logs and archives are removed. Downloaded files are kept. Running tasks are skipped.')) { e.preventDefault(); return; }
    if (act === 'stop' && !confirm('Stop ' + picked.size + ' task(s)?')) { e.preventDefault(); return; }
    $('bulkSlugs').innerHTML = '';
    picked.forEach(function (s) { var i = document.createElement('input'); i.type = 'hidden'; i.name = 'slugs'; i.value = s; $('bulkSlugs').appendChild(i); });
  });

  // Confirmations + no double submit on the action forms
  document.querySelectorAll('form[data-confirm], #fRun, #fStop, #fPause, #fRetry, #fDuplicate').forEach(function (f) {
    f.addEventListener('submit', function (e) {
      if (f.dataset.confirm && !confirm(f.dataset.confirm)) { e.preventDefault(); return; }
      var b = f.querySelector('button[type="submit"]'); if (b) setTimeout(function () { b.disabled = true; }, 0);
    });
  });
  // "Use cookies" needs a cookies file
  fCreate.addEventListener('submit', function (e) {
    if ($('cc9').checked && !$('cCookies').value) { e.preventDefault(); alert('Choose a cookies.txt file, or untick "Use cookies".'); }
  });

  // Drafts (static/forms.js) and command presets (static/cmdpresets.js)
  defaultCreateCmd();
  syncSchedule('c');
  syncKind('c');
  if (window.ArtForms) ArtForms.attach(fCreate, 'tasks:new', {
    afterRestore: function () { syncSchedule('c'); syncKind('c'); cCmdH.value = cCmd.value; },
    afterReset: function () { syncSchedule('c'); defaultCreateCmd(); kindChosen = false; syncKind('c'); }
  });
  function lines(t) { return (t || '').split(/\r?\n/).map(function (l) { return l.trim(); }).filter(Boolean); }
  if (window.ArtPresets) {
    var cP = ArtPresets.mount($('cPresets'), {
      cmd: cCmd, hid: cCmdH, isRecurring: function () { return $('cModeCron').checked; },
      getUrls: function () {
        var f = $('cUrlsFile').files[0], typed = lines($('cUrls').value);
        return f ? f.slice(0, 2 * 1024 * 1024).text().then(function (t) { return typed.concat(lines(t)); }) : typed;
      },
      onChange: function (cmd) { document.querySelectorAll('.gdc').forEach(function (cb) { cb.checked = hasFlag(cmd, cb.dataset.flag); }); }
    });
    window.__ePresets = ArtPresets.mount($('ePresets'), {
      cmd: eCmd, hid: eCmdH, isRecurring: function () { return $('eModeCron').checked; },
      getUrls: function () {
        if (eUrls.value.trim()) return lines(eUrls.value);
        if (!selUrlsApi || selUrlCount > 20000) return [];
        return fetch(selUrlsApi).then(function (r) { return r.json(); }).then(function (d) { return lines(d.content); }).catch(function () { return []; });
      },
      onChange: function (cmd) { document.querySelectorAll('.gde').forEach(function (cb) { cb.checked = hasFlag(cmd, cb.dataset.flag); }); }
    });
    var t = null;
    $('cUrls').addEventListener('input', function () { clearTimeout(t); t = setTimeout(cP.refresh, 600); });
    [$('cUrlsFile'), $('cModeManual'), $('cModeCron')].forEach(function (el) { el.addEventListener('change', cP.refresh); });
  }

  // Which panel to show first
  var view = loadView(), params = new URLSearchParams(location.search);
  if (view.tab) activeTab = view.tab;
  var want = params.get('selected') ? item(params.get('selected')) : null;
  if (params.get('panel') === 'new' || (!want && !params.get('selected') && view.panel === 'new')) $('btnNew').click();
  else {
    if (!want && view.panel === 'task' && view.slug) want = item(view.slug);
    if (want) selectTask(want); else showPanel('empty');
  }
  applyFilters();
  pollStatus(); setInterval(pollStatus, 5000);
  loadQueue(); setInterval(loadQueue, 5000);
  loadDisk(); setInterval(loadDisk, 60000);
})();
