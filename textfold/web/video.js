// A YouTube video's transcript, in the reader (textfold/youtube.py): the video plays beside its text, the two kept
// together. Each paragraph carries the moment it is said (a chip at its left: a click plays the video from there), and
// while the video plays the paragraph being said is lit, and followed down the page unless the reader turns that off.
// The player is YouTube's own, in a frame (youtube-nocookie.com), driven by the messages its embed API listens for
// (seekTo, playVideo) and answering with where it is (infoDelivery): no script of YouTube's runs in this page.
(() => {
  'use strict';
  const R = window.__reader;
  if (!R || !R.study) return;
  const S = R.study, D = S.data, V = D.video;
  if (!V || !V.id || !/^[A-Za-z0-9_-]{11}$/.test(V.id)) return;
  const esc = S.esc, T = () => S.T;
  const store = { get(k) { try { return localStorage.getItem(k); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { /* private window */ } } };
  const h = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const clock = (s) => { s = Math.max(0, Math.floor(s)); const hh = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60; return hh ? `${hh}:${String(m).padStart(2, '0')}:${String(x).padStart(2, '0')}` : `${m}:${String(x).padStart(2, '0')}`; };
  const times = Object.entries(V.times || {}).filter(([, t]) => typeof t === 'number').sort((a, b) => a[1] - b[1]);
  const ICON = '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="2.5" y="4.5" width="15" height="11" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="m8.5 7.6 4 2.4-4 2.4z" fill="currentColor"/></svg>';

  // ── the button, in the top bar, and the pane ──
  const bar = document.querySelector('.topbar');
  const btn = h('button', 'videobtn');
  btn.type = 'button';
  const before = bar && (bar.querySelector('.studybtn') || bar.querySelector('.cmpbtn') || bar.querySelector('.langpick'));
  if (before) before.before(btn); else if (bar) bar.append(btn);
  const pane = h('div', 'vidpane');
  pane.hidden = true;
  document.body.append(pane);
  let frame = null, ready = false, follow = store.get('textfold.video.follow') !== '0', big = store.get('textfold.video.big') === '1';
  let now = 0, playing = false, lit = null, pendingSeek = null;

  function labels() {
    const t = T();
    btn.innerHTML = `${ICON}<span>${esc(t.vd_btn)}</span>`;
    btn.title = t.vd_tip;
    if (!pane.hidden) head();
  }
  function head() {
    const t = T(), hd = pane.querySelector('.vp-head');
    if (!hd) return;
    hd.innerHTML = `<b>${esc(t.vd_btn)}</b><label class="vp-follow" title="${esc(t.vd_follow_tip)}"><input type="checkbox"${follow ? ' checked' : ''}> ${esc(t.vd_follow)}</label>` +
      `<button type="button" class="vp-size" title="${esc(big ? t.vd_smaller : t.vd_larger)}" aria-label="${esc(big ? t.vd_smaller : t.vd_larger)}">${big ? '−' : '+'}</button>` +
      `<a class="vp-yt" href="https://www.youtube.com/watch?v=${V.id}${now ? `&t=${Math.floor(now)}s` : ''}" target="_blank" rel="noopener" title="${esc(t.vd_on_yt)}">↗</a>` +
      `<button type="button" class="vp-x" aria-label="${esc(t.lr_x || '×')}">×</button>`;
  }
  function open(at) {
    if (!frame) {
      pane.innerHTML = '<div class="vp-head"></div><div class="vp-box"></div>';
      frame = document.createElement('iframe');
      const start = at ? `&start=${Math.floor(at)}` : '';
      frame.src = `https://www.youtube-nocookie.com/embed/${V.id}?enablejsapi=1&rel=0&playsinline=1&origin=${encodeURIComponent(location.origin)}${start}${at != null ? '&autoplay=1' : ''}`;
      frame.title = D.meta.title || 'YouTube';
      frame.allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen';
      frame.referrerPolicy = 'strict-origin-when-cross-origin';
      frame.allowFullscreen = true;
      frame.addEventListener('load', () => { ready = true; listen(); if (pendingSeek != null) { seek(pendingSeek); pendingSeek = null; } });
      pane.querySelector('.vp-box').append(frame);
    } else if (at != null) seek(at);
    pane.hidden = false;
    pane.classList.toggle('big', big);
    btn.classList.add('on');
    document.documentElement.classList.add('video-on');
    head();
  }
  function close() {
    command('pauseVideo');
    pane.hidden = true;
    btn.classList.remove('on');
    document.documentElement.classList.remove('video-on');
    light(null);
  }
  btn.addEventListener('click', () => (pane.hidden ? open() : close()));
  pane.addEventListener('click', (e) => {
    if (e.target.closest('.vp-x')) close();
    else if (e.target.closest('.vp-size')) { big = !big; store.set('textfold.video.big', big ? '1' : '0'); pane.classList.toggle('big', big); head(); }
  });
  pane.addEventListener('change', (e) => {
    if (!e.target.closest('.vp-follow')) return;
    follow = e.target.checked; store.set('textfold.video.follow', follow ? '1' : '0');
    if (follow && lit) lit.scrollIntoView({ block: 'center', behavior: 'smooth' });
  });

  // ── the player's own messages (YouTube's embed API, by postMessage) ──
  const ORIGIN = 'https://www.youtube-nocookie.com';
  function post(msg) { if (frame && frame.contentWindow) frame.contentWindow.postMessage(JSON.stringify(msg), ORIGIN); }
  function command(func, args = []) { post({ event: 'command', func, args }); }
  function listen() { post({ event: 'listening', id: 'textfold', channel: 'widget' }); }
  function seek(t) {
    if (!ready) { pendingSeek = t; return; }
    command('seekTo', [t, true]);
    command('playVideo');
    now = t; follow && place(t, true);
  }
  addEventListener('message', (e) => {
    if (!frame || e.source !== frame.contentWindow || !/^https:\/\/www\.youtube(-nocookie)?\.com$/.test(e.origin)) return;
    let d;
    try { d = typeof e.data === 'string' ? JSON.parse(e.data) : e.data; } catch { return; }
    if (!d || typeof d !== 'object') return;
    if (d.event === 'onReady' || d.event === 'initialDelivery') listen();
    const info = d.info || {};
    if (typeof info.playerState === 'number') playing = info.playerState === 1;
    if (typeof info.currentTime === 'number') { now = info.currentTime; place(now); }
  });

  // ── the paragraph being said, lit (and followed) ──
  function at(t) {   // the last paragraph that begins at or before t
    let lo = 0, hi = times.length - 1, got = null;
    while (lo <= hi) { const mid = (lo + hi) >> 1; if (times[mid][1] <= t + 0.25) { got = times[mid][0]; lo = mid + 1; } else hi = mid - 1; }
    return got;
  }
  function light(el) {
    if (lit && lit !== el) lit.classList.remove('tf-playing');
    lit = el;
    if (el) el.classList.add('tf-playing');
  }
  function place(t, force = false) {
    const uid = at(t), el = uid && S.el(uid);
    if (!el || (el === lit && !force)) return;
    light(el);
    if (!follow) return;
    const r = el.getBoundingClientRect();
    if (force || r.top < 70 || r.bottom > innerHeight - 120) el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }

  // ── each paragraph's moment, a chip at its left; drawn again when the text is (another language) ──
  function chips() {
    const t = T();
    for (const [uid, s] of times) {
      const el = S.el(uid);
      if (!el || el.querySelector(':scope > .vt')) continue;
      const b = h('button', 'vt', esc(clock(s)));
      b.type = 'button';
      b.dataset.t = String(s);
      b.title = t.vd_play_from.replace('{t}', clock(s));
      el.prepend(b);
    }
  }
  document.addEventListener('click', (e) => {
    const b = e.target.closest && e.target.closest('.vt');
    if (!b) return;
    e.preventDefault(); e.stopPropagation();   // (not the paragraph's own click, which opens it)
    open(+b.dataset.t);
    seek(+b.dataset.t);
  }, true);
  const doc = document.getElementById('doc');
  if (doc) new MutationObserver(() => { clearTimeout(chips.t); chips.t = setTimeout(chips, 120); }).observe(doc, { childList: true });
  document.addEventListener('tf-lang', () => { labels(); chips(); });
  labels();
  chips();
  window.__video = { open, close, seek, get now() { return now; }, get playing() { return playing; }, place };
})();
