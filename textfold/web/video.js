// A YouTube video's transcript, in the reader (textfold/youtube.py): watch the video beside its text, the two kept
// together, and stop at any moment to ask about it or note it.
//   - Each paragraph carries the moment it is said (a chip at its left: a click plays the video from there); while it
//     plays, the paragraph being said is lit, and followed down the page unless Follow is off.
//   - Video, in the top bar: the player beside the text (at the left, the text at the right), or floating over it.
//   - Ask about this moment (A) and Note at this moment (N): the video pauses there, and a question (or a note) opens on
//     the paragraph being said, which keeps that moment (its anchor's "at"). In the TextFold app the frame on screen is
//     taken too (the desktop app's captureRect: the page can draw no picture of another site's player) and kept with
//     the note; a question about it is asked with the frame, for a model that sees pictures (notes.py, llm.py), and with
//     what was said around that moment.
//   - Your moments, under the player: every note and question made on a moment, by time; a click goes there.
// The player is YouTube's own, in a frame (youtube-nocookie.com), driven by the messages its embed API listens for
// (seekTo, playVideo, pauseVideo) and answering with where it is (infoDelivery): no script of YouTube's runs here.
(() => {
  'use strict';
  const R = window.__reader;
  if (!R || !R.study) return;
  const S = R.study, D = S.data, V = D.video, PID = D.meta.id;
  if (!V || !V.id || !/^[A-Za-z0-9_-]{11}$/.test(V.id)) return;
  const esc = S.esc, T = () => S.T;
  const store = { get(k) { try { return localStorage.getItem(k); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { /* private window */ } } };
  const h = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const clock = (s) => { s = Math.max(0, Math.floor(s)); const hh = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60; return hh ? `${hh}:${String(m).padStart(2, '0')}:${String(x).padStart(2, '0')}` : `${m}:${String(x).padStart(2, '0')}`; };
  const times = Object.entries(V.times || {}).filter(([, t]) => typeof t === 'number').sort((a, b) => a[1] - b[1]);
  const ICON = '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="2.5" y="4.5" width="15" height="11" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="m8.5 7.6 4 2.4-4 2.4z" fill="currentColor"/></svg>';
  const APP = !!D.app, SNAP = !!(window.desktop && window.desktop.captureRect);   // (the frame: in the TextFold app)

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
  let side = store.get('textfold.video.side') !== '0';   // beside the text (on a screen wide enough), else floating
  let now = 0, playing = false, lit = null, pendingSeek = null, busy = false;

  function labels() {
    const t = T();
    btn.innerHTML = `${ICON}<span>${esc(t.vd_btn)}</span>`;
    btn.title = t.vd_tip;
    if (!pane.hidden) { head(); foot(); moments(true); }
  }
  function head() {
    const t = T(), hd = pane.querySelector('.vp-head');
    if (!hd) return;
    hd.innerHTML = `<b>${esc(t.vd_btn)}</b><label class="vp-follow" title="${esc(t.vd_follow_tip)}"><input type="checkbox"${follow ? ' checked' : ''}> ${esc(t.vd_follow)}</label>` +
      `<button type="button" class="vp-side" title="${esc(side ? t.vd_float : t.vd_side)}" aria-label="${esc(side ? t.vd_float : t.vd_side)}">${side ? '⧉' : '◧'}</button>` +
      (side ? '' : `<button type="button" class="vp-size" title="${esc(big ? t.vd_smaller : t.vd_larger)}" aria-label="${esc(big ? t.vd_smaller : t.vd_larger)}">${big ? '−' : '+'}</button>`) +
      `<a class="vp-yt" href="https://www.youtube.com/watch?v=${V.id}${now ? `&t=${Math.floor(now)}s` : ''}" target="_blank" rel="noopener" title="${esc(t.vd_on_yt)}">↗</a>` +
      `<button type="button" class="vp-x" aria-label="${esc(t.lr_x || '×')}">×</button>`;
  }
  function foot() {
    const t = T(), ft = pane.querySelector('.vp-bar');
    if (!ft) return;
    ft.innerHTML = `<span class="vp-now">${esc(clock(now))}</span>` +
      (APP ? `<button type="button" class="vp-ask" title="${esc(t.vd_ask_tip)}"><kbd>A</kbd>${esc(t.vd_ask)}</button>` +
        `<button type="button" class="vp-note"><kbd>N</kbd>${esc(t.vd_note)}</button>` : '') +
      (APP && !SNAP ? `<span class="vp-nosnap" title="${esc(t.vd_noframe)}">ⓘ</span>` : '');
  }
  function layout() {
    const wide = innerWidth >= 1100;
    document.documentElement.classList.toggle('watch', !pane.hidden && side && wide);
    pane.classList.toggle('side', side && wide);
    pane.classList.toggle('big', !side && big);
  }
  addEventListener('resize', () => { if (!pane.hidden) layout(); });
  function open(at, play = true) {
    if (!frame) {
      pane.innerHTML = '<div class="vp-head"></div><div class="vp-box"></div><div class="vp-bar"></div><div class="vp-moments"></div>';
      frame = document.createElement('iframe');
      const start = at ? `&start=${Math.floor(at)}` : '';
      frame.src = `https://www.youtube-nocookie.com/embed/${V.id}?enablejsapi=1&rel=0&playsinline=1&origin=${encodeURIComponent(location.origin)}${start}${at != null && play ? '&autoplay=1' : ''}`;
      frame.title = D.meta.title || 'YouTube';
      frame.allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen';
      frame.referrerPolicy = 'strict-origin-when-cross-origin';
      frame.allowFullscreen = true;
      frame.addEventListener('load', () => { ready = true; listen(); if (pendingSeek != null) { const [t, p] = pendingSeek; pendingSeek = null; seek(t, p); } });
      pane.querySelector('.vp-box').append(frame);
    } else if (at != null) seek(at, play);
    pane.hidden = false;
    store.set('textfold.video.open', '1');
    btn.classList.add('on');
    document.documentElement.classList.add('video-on');
    layout(); head(); foot(); moments(true);
  }
  function close() {
    command('pauseVideo');
    pane.hidden = true;
    store.set('textfold.video.open', '0');
    btn.classList.remove('on');
    document.documentElement.classList.remove('video-on');
    layout();
    light(null);
  }
  btn.addEventListener('click', () => (pane.hidden ? open() : close()));
  pane.addEventListener('click', (e) => {
    if (e.target.closest('.vp-x')) close();
    else if (e.target.closest('.vp-side')) { side = !side; store.set('textfold.video.side', side ? '1' : '0'); layout(); head(); }
    else if (e.target.closest('.vp-size')) { big = !big; store.set('textfold.video.big', big ? '1' : '0'); layout(); head(); }
    else if (e.target.closest('.vp-ask')) here('ask');
    else if (e.target.closest('.vp-note')) here('note');
    else {
      const m = e.target.closest('.vp-m[data-n]');
      if (m) { const n = S.notes.find((x) => x.id === m.dataset.n); if (n) { seek(n.anchor.at, false); S.openNote(n); } }
    }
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
  function seek(t, play = true) {
    if (!ready) { pendingSeek = [t, play]; return; }
    command('seekTo', [t, true]);
    if (play) command('playVideo');
    now = t; shownNow(); if (follow) place(t, true);
  }
  function shownNow() { const el = pane.querySelector('.vp-now'); if (el) el.textContent = clock(now); }
  addEventListener('message', (e) => {
    if (!frame || e.source !== frame.contentWindow || !/^https:\/\/www\.youtube(-nocookie)?\.com$/.test(e.origin)) return;
    let d;
    try { d = typeof e.data === 'string' ? JSON.parse(e.data) : e.data; } catch { return; }
    if (!d || typeof d !== 'object') return;
    if (d.event === 'onReady' || d.event === 'initialDelivery') listen();
    const info = d.info || {};
    if (typeof info.playerState === 'number') playing = info.playerState === 1;
    if (typeof info.currentTime === 'number') { now = info.currentTime; shownNow(); place(now); }
  });

  // ── the paragraph being said, lit (and followed) ──
  function at(t) {   // the last paragraph that begins at or before t
    let lo = 0, hi = times.length - 1, got = null;
    while (lo <= hi) { const mid = (lo + hi) >> 1; if (times[mid][1] <= t + 0.25) { got = times[mid][0]; lo = mid + 1; } else hi = mid - 1; }
    return got || (times[0] && times[0][0]) || null;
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

  // ── a moment, asked about or noted: the video stops there, its frame taken (in the app), a note opens on the
  //    paragraph being said ──
  async function snap() {   // the frame on screen, before the player's own pause screen covers it
    if (!SNAP || !frame) return null;
    try {
      const r = frame.getBoundingClientRect();
      const bytes = await window.desktop.captureRect({ x: r.left, y: r.top, width: r.width, height: r.height });
      if (!bytes || !bytes.byteLength) return null;
      const u8 = new Uint8Array(bytes);
      let bin = '';
      for (let i = 0; i < u8.length; i += 0x8000) bin += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
      return btoa(bin);
    } catch { return null; }
  }
  async function here(kind) {
    if (busy || !APP) return;
    busy = true;
    try {
      if (pane.hidden) open();
      const t = now, uid = at(t);
      if (!uid) return;
      const id = S.noteId(), data = await snap();
      command('pauseVideo');
      let shot = null;
      if (data) {
        try { shot = (await S.post(`/api/frame/${encodeURIComponent(PID)}`, { note: id, data })).frame; } catch { /* asked without it */ }
      }
      const unit = D.units[uid], sec = (D.chunks.find((c) => c.units.includes(uid)) || {}).id || null;
      const anchor = { unit: uid, section: (unit && unit.chunk) || sec, lang: S.lang, level: S.level, tokens: null, sents: null,
        quote: { exact: '' }, at: Math.round(t * 10) / 10, ...(shot ? { frame: shot } : {}) };
      place(t, true);
      S.openNote(kind === 'ask' ? { id, kind: 'ask', anchor, text: '', thread: [] } : { id, kind: 'highlight', anchor, text: '' }, true);
      const field = document.querySelector('.npop .np-input, .npop .np-text');
      if (field && kind === 'ask') field.placeholder = T().vd_ask_ph;
    } finally { busy = false; }
  }
  addEventListener('keydown', (e) => {
    if (pane.hidden || e.metaKey || e.ctrlKey || e.altKey || (e.target.closest && e.target.closest('input, textarea, select, [contenteditable]'))) return;
    if (e.key === 'a' || e.key === 'A') { e.preventDefault(); here('ask'); }
    else if (e.key === 'n' || e.key === 'N') { e.preventDefault(); here('note'); }
  });

  // ── Your moments: every note and question made on a moment, by time (drawn again as they change) ──
  let sig = '';
  function moments(force = false) {
    const box = pane.querySelector('.vp-moments');
    if (!box || pane.hidden) return;
    const list = S.notes.filter((n) => n.anchor && typeof n.anchor.at === 'number').sort((a, b) => a.anchor.at - b.anchor.at);
    const now_ = list.map((n) => `${n.id}:${n.updated || ''}:${(n.thread || []).length}`).join('|');
    if (now_ === sig && !force) return;
    sig = now_;
    const t = T();
    const line = (n) => {
      const turns = n.thread || [], said = n.kind === 'ask' ? (turns[0] || {}).q || '' : n.text || '';
      return `<button type="button" class="vp-m" data-n="${esc(n.id)}"><span class="vp-mt">${esc(clock(n.anchor.at))}</span>` +
        `<span class="vp-mk ${n.kind === 'ask' ? 'ask' : 'note'}">${n.kind === 'ask' ? '?' : '✎'}</span><span class="vp-ms">${esc(said || '…')}</span>` +
        (n.anchor.frame ? `<img alt="" src="/p/${encodeURIComponent(PID)}/${esc(n.anchor.frame)}">` : '') + '</button>';
    };
    box.innerHTML = `<div class="vp-mh">${esc(t.vd_moments)}</div>` + (list.length ? list.map(line).join('') : `<p class="vp-mnone">${esc(APP ? t.vd_moments_none : '')}</p>`);
  }
  setInterval(() => moments(), 1500);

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
    const b = e.target.closest && e.target.closest('.vt, .np-moment');
    if (b) {
      e.preventDefault(); e.stopPropagation();   // (not the paragraph's own click, which opens it)
      const play = b.classList.contains('vt');
      open(+b.dataset.t, play);
      seek(+b.dataset.t, play);
      return;
    }
    const c = !pane.hidden && e.target.closest && e.target.closest('.np-cite[data-to]');   // an answer's citation: that moment too
    if (c) { const tm = (V.times || {})[c.dataset.to]; if (typeof tm === 'number') seek(tm, false); }
  }, true);
  const doc = document.getElementById('doc');
  if (doc) new MutationObserver(() => { clearTimeout(chips.t); chips.t = setTimeout(chips, 120); }).observe(doc, { childList: true });
  document.addEventListener('tf-lang', () => { labels(); chips(); });
  labels();
  chips();
  if (APP && side && innerWidth >= 1100 && store.get('textfold.video.open') !== '0') open(null, false);   // (a video opens beside its text)
  window.__video = { open, close, seek, here, get now() { return now; }, get playing() { return playing; }, place, moments };
})();
