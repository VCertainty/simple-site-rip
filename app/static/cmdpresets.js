/* Ready-made gallery-dl options under the Command box, with site-aware recommendations.
 * The 5 "common" ones are always shown; the rest sit under an "Advanced options" switch.
 *
 * ArtPresets.mount(box, { cmd, hid, getUrls }) - box: container element,
 * cmd/hid: the visible command textarea and its hidden copy, getUrls(): Promise<[url]>
 * of the URLs this task will download (used to recommend options per site).
 */
(function () {
  'use strict';

  // General-purpose sites only. Extra domains for each kind can be listed in
  // config/site_kinds.json (loaded from /api/site-kinds) so they never appear in the page code.
  var BASE = {
    manga: ['mangadex', 'mangapark', 'mangasee123', 'tcbscans', 'tcbonepiecechapters', 'fanfox', 'mangafox', 'mangahere',
            'natomanga', 'manganato', 'mangakakalot', 'kaliscan', 'dynasty-scans', 'comick', 'bato', 'mangakatana',
            'mangoread', 'toonily', 'webtoons'],
    booru: ['safebooru', 'zerochan', 'konachan'],
    social: ['twitter', 'x', 'instagram', 'pixiv', 'deviantart', 'artstation', 'tumblr', 'reddit', 'bsky', 'patreon',
             'fanbox', 'newgrounds', 'imgur', 'flickr', 'bluesky'],
    slow: ['instagram', 'twitter', 'x'],
    login: ['twitter', 'x', 'instagram', 'patreon', 'fanbox', 'pixiv']
  };
  var KIND = {};
  function buildKinds(extra) {
    Object.keys(BASE).forEach(function (k) {
      var names = BASE[k].concat((extra && extra[k]) || []).map(function (n) { return n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); });
      KIND[k] = new RegExp('(^|\\.)(' + names.join('|') + ')\\.', 'i');
    });
  }
  buildKinds(null);
  var kindsReady = fetch('/api/site-kinds').then(function (r) { return r.ok ? r.json() : null; })
    .then(function (d) { buildKinds(d); }).catch(function () {});

  // id, title, flags, what it does, rec(ctx) -> reason or '', avoid(ctx) -> reason or '', group (mutually
  // exclusive), common (shown without opening "Advanced options"). Common ones come first, in display order.
  //
  // Chapter ranges: gallery-dl lists a series' chapters OLDEST first (it reverses the site's newest-first list),
  // and chapters count as "child" items, so --chapter-range picks them. chapter-reverse=true flips the list to
  // newest first. --post-range covers profiles and feeds, which list their newest posts first.
  var PRESETS = [
    { id: 'cbz', title: 'Pack each gallery as one .cbz (comic file)', flag: '--cbz', group: 'pack', common: true,
      desc: 'Every gallery/chapter becomes a single .cbz that comic readers (CDisplayEx, YACReader, Tachiyomi) open directly. Loose images are deleted afterwards.',
      rec: function (c) { return c.manga ? 'manga / comic site' : ''; },
      avoid: function (c) { return (c.booru || c.social) && !c.manga ? 'single-image posts, a .cbz per post is not useful' : ''; } },
    { id: 'newest', title: 'Only the newest 25 posts / chapters', flag: '--chapter-range 1-25 -o chapter-reverse=true --post-range 1-25',
      group: 'range', common: true,
      desc: 'The 25 newest chapters of a series (the highest chapter numbers on most sites), or the 25 newest posts of a profile or feed. For another number, change both 25s in the Command box.',
      rec: function () { return ''; } },
    // chapter-reverse=false is gallery-dl's default; it is spelled out so this flag is never part of 'newest'
    // (otherwise 'newest' would also show as Added here, and removing one would break the other).
    { id: 'oldest', title: 'Only the oldest 25 posts / chapters', flag: '--chapter-range 1-25 -o chapter-reverse=false', group: 'range', common: true,
      desc: 'The first 25 chapters of a series, to try a new series before downloading all of it. Change it in the Command box, e.g. 26-50 for the next ones.',
      rec: function () { return ''; },
      avoid: function (c) { return (c.booru || c.social) && !c.manga ? 'works on manga series only, not profiles or feeds' : ''; } },
    { id: 'zip', title: 'Pack each gallery as one .zip', flag: '--zip', group: 'pack', common: true,
      desc: 'Same as .cbz but a normal ZIP archive. Use .cbz instead if you read them in a comic reader.',
      rec: function () { return ''; },
      avoid: function (c) { return c.booru ? 'single-image posts' : ''; } },
    { id: 'rate', title: 'Limit download speed to 6 MB/s per task', flag: '--limit-rate 6M', common: true,
      desc: 'Leaves bandwidth for other things (games, streaming). Remember several tasks can run at once.',
      rec: function () { return ''; } },
    { id: 'archive', title: 'Remember what was downloaded', flag: '--download-archive archive.sqlite',
      desc: 'Records every finished gallery so later runs skip it, even after you move the files away. Needed for Retry failed and clean Stop. New tasks start with it.',
      rec: function (c) { return c.urls ? 'always useful' : ''; } },
    { id: 'sleepreq', title: 'Go slow: 1-2 s between page requests', flag: '--sleep-request 1.0-2.0',
      desc: 'Fewer "429 Too Many Requests" blocks on sites that rate-limit. Slightly slower per gallery.',
      rec: function (c) { return c.slow ? 'this site rate-limits' : (c.count > 100 ? 'long URL list' : ''); } },
    { id: 'sleep429', title: 'Wait 60 s when the site says "too many requests"', flag: '--sleep-429 60',
      desc: 'On a 429 answer, pause a full minute before trying again instead of failing.',
      rec: function (c) { return c.slow ? 'this site rate-limits' : ''; } },
    { id: 'retries', title: 'Retry failed downloads up to 10 times', flag: '--retries 10',
      desc: 'Helps with flaky connections or busy image servers (default is 4).',
      rec: function (c) { return c.count > 100 ? 'long URL list' : ''; } },
    { id: 'abort', title: 'Stop after 20 already-downloaded files in a row', flag: '--abort 20',
      desc: 'For repeat/scheduled runs of a profile, tag or feed: once it reaches files you already have, it moves on instead of scanning everything again.',
      rec: function (c) { return c.recurring ? 'recurring schedule' : ((c.booru || c.social) ? 'profiles / tags / feeds' : ''); },
      avoid: function (c) { return c.manga && !c.recurring ? 'could skip new chapters in the middle of a series' : ''; } },
    { id: 'tags', title: 'Save the tags of every image (.txt)', flag: '--write-tags',
      desc: 'A .txt next to each image listing its tags, handy for searching or AI training datasets.',
      rec: function (c) { return c.booru ? 'booru site with tags' : ''; } },
    { id: 'meta', title: 'Save full details of every file (.json)', flag: '--write-metadata',
      desc: 'Title, artist, tags, date, source URL and more in a .json next to each file.',
      rec: function (c) { return c.social ? 'artist / social site' : ''; } },
    { id: 'mtime', title: "Use the site's upload date as the file date", flag: '--mtime date',
      desc: 'Sorting by "Date modified" in Explorer then matches the order things were posted.',
      rec: function (c) { return c.social || c.booru ? 'posts with dates' : ''; } },
    { id: 'images', title: 'Images only (skip videos and archives)', flag: "--filter \"extension in ('jpg','jpeg','png','webp','gif')\"",
      desc: 'Downloads only picture files. Remove it to get videos and zips too.',
      rec: function () { return ''; } },
    { id: 'browser', title: 'Use your Opera login cookies automatically', flag: '--cookies-from-browser opera',
      desc: 'Reads cookies straight from Opera instead of a cookies.txt. Opera may need to be closed; if it fails, export a cookies.txt and use "Use cookies" instead.',
      rec: function (c) { return c.loginUrl ? 'favourites / bookmarks need your login' : (c.login ? 'this site needs a login' : ''); } },
    { id: 'errfile', title: 'Keep a list of URLs that failed', flag: '--error-file failed.txt',
      desc: 'Writes every URL that ended with an error to failed.txt in the task folder (the Retry failed button works without it).',
      rec: function () { return ''; } }
  ];

  function hostOf(u) {
    try { return new URL(u.trim()).hostname.replace(/^www\./, ''); } catch (e) { return ''; }
  }

  function context(urls, recurring) {
    var hosts = {}, c = { urls: urls.length > 0, count: urls.length, recurring: recurring };
    urls.forEach(function (u) {
      var h = hostOf(u); if (!h) return;
      hosts[h] = (hosts[h] || 0) + 1;
      var hh = '.' + h + '.';
      Object.keys(KIND).forEach(function (k) { if (KIND[k].test(hh.slice(1))) c[k] = true; });
      if (/favou?rites?|bookmark|follow|watchlist|likes/i.test(u)) c.loginUrl = true;
    });
    c.hosts = Object.keys(hosts).sort(function (a, b) { return hosts[b] - hosts[a]; });
    c.hostCount = hosts;
    return c;
  }

  function kindLabel(h) {
    var hh = h + '.';
    if (KIND.manga.test(hh)) return 'manga';
    if (KIND.booru.test(hh)) return 'image board';
    if (KIND.social.test(hh)) return 'artist / social';
    return 'other';
  }

  function has(cmd, flag) {
    var esc = flag.replace(/[-[\]{}()*+?.,\\^$|#\s]/g, '\\$&');
    return new RegExp('(^|\\s)' + esc + '(?=\\s|$)').test(cmd);
  }
  function add(cmd, flag) {
    return cmd.indexOf('--input-file') >= 0 ? cmd.replace('--input-file', flag + ' --input-file') : cmd.trim() + ' ' + flag;
  }
  function remove(cmd, flag) {
    var esc = flag.replace(/[-[\]{}()*+?.,\\^$|#\s]/g, '\\$&');
    return cmd.replace(new RegExp('\\s*' + esc + '(?=\\s|$)', 'g'), '');
  }

  function byId(id) { return PRESETS.filter(function (p) { return p.id === id; })[0]; }

  function mount(box, opts) {
    var KEY = 'ssr-advanced-open';
    var urls = [], ctx = context([], false);
    box.innerHTML =
      '<div class="cp-head"><span class="sw-label">Common options</span><span class="cp-hint"></span></div>' +
      '<div class="cp-sites"></div><div class="cp-list cp-common"></div>' +
      '<div class="cp-head mt-2">' +
      '<label class="sw"><input type="checkbox" class="cp-toggle"><span class="sw-track" aria-hidden="true"></span>' +
      '<span class="sw-label">Advanced options</span></label></div>' +
      '<div class="cp-body" hidden><div class="cp-list cp-advanced"></div></div>';
    var tog = box.querySelector('.cp-toggle'), body = box.querySelector('.cp-body');
    var lists = { common: box.querySelector('.cp-common'), advanced: box.querySelector('.cp-advanced') };
    var sites = box.querySelector('.cp-sites'), hint = box.querySelector('.cp-hint');
    try { tog.checked = localStorage.getItem(KEY) === '1'; } catch (e) {}
    body.hidden = !tog.checked;
    tog.addEventListener('change', function () {
      body.hidden = !tog.checked;
      try { localStorage.setItem(KEY, tog.checked ? '1' : '0'); } catch (e) {}
    });

    function setCmd(v) {
      v = v.replace(/\s+/g, ' ').trim();
      opts.cmd.value = v;
      if (opts.hid) opts.hid.value = v;
      opts.cmd.dispatchEvent(new Event('input', { bubbles: true }));
      if (opts.onChange) opts.onChange(v);
    }

    // One option row: the Add/Added button, its title with any Recommended / Not useful tags, the flag and what it does.
    function itemHtml(p, cmd) {
      var on = has(cmd, p.flag), rec = p.rec(ctx), avoid = p.avoid ? p.avoid(ctx) : '';
      return '<div class="cp-item' + (on ? ' on' : '') + (rec ? ' rec' : '') + (avoid ? ' avoid' : '') + '">' +
        '<button type="button" class="cp-btn" data-id="' + p.id + '" aria-pressed="' + on + '">' + (on ? '&#10003; Added' : '+ Add') + '</button>' +
        '<div class="cp-txt"><div class="cp-title">' + p.title +
        (rec ? ' <span class="cp-tag rec">Recommended: ' + rec + '</span>' : '') +
        (avoid ? ' <span class="cp-tag avoid">Not useful here: ' + avoid + '</span>' : '') + '</div>' +
        '<code class="cp-flag" data-id="' + p.id + '"></code><div class="cp-desc">' + p.desc + '</div></div></div>';
    }

    function render() {
      var cmd = opts.cmd.value, recN = 0, html = { common: '', advanced: '' };
      PRESETS.forEach(function (p) {
        if (p.rec(ctx) && !has(cmd, p.flag)) recN++;
        html[p.common ? 'common' : 'advanced'] += itemHtml(p, cmd);
      });
      Object.keys(lists).forEach(function (k) { lists[k].innerHTML = html[k]; });
      box.querySelectorAll('.cp-flag').forEach(function (el) { el.textContent = byId(el.dataset.id).flag; });
      box.querySelectorAll('.cp-btn').forEach(function (b) {
        b.addEventListener('click', function () {
          var p = byId(b.dataset.id), cmd = opts.cmd.value;
          if (has(cmd, p.flag)) cmd = remove(cmd, p.flag);
          else {
            if (p.group) PRESETS.forEach(function (o) { if (o.group === p.group && o !== p) cmd = remove(cmd, o.flag); });
            cmd = add(cmd, p.flag);
          }
          setCmd(cmd);
          render();
        });
      });
      if (ctx.hosts.length) {
        sites.innerHTML = 'Detected in your URLs: ' + ctx.hosts.slice(0, 6).map(function (h) {
          return '<span class="cp-site">' + h + ' <small>' + kindLabel(h) + ' &middot; ' + ctx.hostCount[h] + '</small></span>';
        }).join(' ') + (ctx.hosts.length > 6 ? ' …' : '');
      } else {
        sites.textContent = 'Add URLs above (or attach a .txt) to get site-specific recommendations.';
      }
      hint.textContent = recN ? recN + ' recommended for your URLs' : '';
    }

    function refresh() {
      Promise.all([kindsReady, opts.getUrls ? opts.getUrls() : []]).then(function (res) { var u = res[1];
        urls = (u || []).filter(function (x) { return /^https?:\/\//i.test((x || '').trim()); });
        ctx = context(urls, opts.isRecurring ? opts.isRecurring() : false);
        render();
      });
    }

    opts.cmd.addEventListener('input', render);
    box.addEventListener('presets:refresh', refresh);
    refresh();
    return { refresh: refresh };
  }

  window.ArtPresets = { mount: mount, list: PRESETS };
})();
