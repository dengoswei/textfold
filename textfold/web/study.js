// Study, in the reader: learning the text, not only reading it (textfold/learn.py). The fold is already a ladder of
// questions and answers: a section's title cues its takeaway, a paragraph's topic its takeaway, the takeaway its reason,
// and the author's sentences (Brief) check them. Three ways in, for a section or the whole text:
//   Predict: before it is read, what will it argue? (guessing first makes what follows stick)
//   Recall: after, from memory, what did each paragraph establish?
//   Explain: in the reader's own words, typed or dictated; the model compares it with the section's own lines and says
//            what they got, missed and got wrong, each with its paragraphs. What they missed comes back as cards.
// Each item is graded by the reader (missed it, partly, got it, easy); the grade schedules when it is asked again, on
// the notes page's Review (review.js). And Listen: the text read aloud at the level being read, from where the reader
// is, each paragraph lit as it is read (the system's voices: speechSynthesis).
(() => {
  'use strict';
  const R = window.__reader;
  if (!R || !R.study) return;
  const S = R.study, D = S.data, APP = !!D.app, PID = D.meta.id;
  const esc = S.esc;
  const T = () => S.T;
  const store = { get(k) { try { return localStorage.getItem(k); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { /* private window */ } } };
  const h = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const ICON = {
    study: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M2.5 7 10 3.5 17.5 7 10 10.5z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="M5.5 8.6v3.6c1.2 1.3 2.7 2 4.5 2s3.3-.7 4.5-2V8.6M17.5 7v4.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
    listen: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3.5 8v4h3l4 3.5v-11l-4 3.5z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="M13.5 7.5a3.5 3.5 0 0 1 0 5M15.5 5.5a6.4 6.4 0 0 1 0 9" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
    stop: '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="5.5" y="5.5" width="9" height="9" rx="1.5" fill="currentColor"/></svg>',
    mic: '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="7.5" y="3" width="5" height="9" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M5 9.5a5 5 0 0 0 10 0M10 14.5V17" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
  };
  const sectionsWith = () => D.chunks.filter((c) => { const s = S.section(c.id); return s && (s.take || s.units.length); }).map((c) => c.id);
  const whereOf = (s) => (s ? `${s.num ? `§${s.num} ` : ''}${s.title}`.trim() : '');

  // ── the buttons, in the top bar beside Original ──
  const bar = document.querySelector('.topbar');
  const studyBtn = h('button', 'studybtn'), listenBtn = h('button', 'listenbtn');
  studyBtn.type = listenBtn.type = 'button';
  const voiceOk = 'speechSynthesis' in window && typeof SpeechSynthesisUtterance === 'function';
  listenBtn.hidden = !voiceOk;
  const before = bar && (bar.querySelector('.cmpbtn') || bar.querySelector('.notespick') || bar.querySelector('.langpick'));
  if (before) before.before(studyBtn, listenBtn); else if (bar) bar.append(studyBtn, listenBtn);
  function labels() {
    const t = T();
    studyBtn.innerHTML = `${ICON.study}<span>${esc(t.lr_btn)}</span>${dueCount ? `<i class="st-due">${dueCount}</i>` : ''}`;
    studyBtn.title = t.lr_btn_tip;
    listenBtn.innerHTML = speaking ? `${ICON.stop}<span>${esc(t.lr_ls_stop)}</span>` : `${ICON.listen}<span>${esc(t.lr_ls_btn)}</span>`;
    listenBtn.title = t.lr_ls_tip;
  }

  // ── the cards already made on this text (for each item: when it is asked again) ──
  let cards = [], explains = [], dueCount = 0;
  async function loadCards() {
    if (!APP) return;
    try {
      const r = await fetch(`/api/learn/${encodeURIComponent(PID)}`);
      if (!r.ok) return;
      const d = await r.json();
      cards = d.cards || []; explains = d.explains || []; dueCount = d.due || 0;
      labels();
    } catch { /* (the panel works without them) */ }
  }
  const cardFor = (kind, target) => cards.find((c) => c.kind === kind && c.lang === S.lang && (c.target || {}).unit === (target.unit || null) && (c.target || {}).section === (target.section || null));
  function when(iso) {
    const ms = Date.parse(iso) - Date.now(), rtf = new Intl.RelativeTimeFormat(I18Nui(), { numeric: 'auto' });
    const min = Math.round(ms / 60000);
    if (Math.abs(min) < 60) return rtf.format(Math.max(1, min), 'minute');
    const hrs = Math.round(ms / 3600000);
    if (Math.abs(hrs) < 24) return rtf.format(hrs, 'hour');
    const days = Math.round(ms / 86400000);
    return Math.abs(days) < 45 ? rtf.format(days, 'day') : rtf.format(Math.round(days / 30), 'month');
  }
  const I18Nui = () => (window.DR_I18N ? window.DR_I18N.htmlLang(S.ui) : 'en');

  // ── the panel ──
  const panel = h('div', 'study');
  panel.hidden = true;
  panel.setAttribute('role', 'dialog');
  document.body.append(panel);
  let mode = store.get('textfold.study.mode') || 'predict', scope = null, queue = [], at = 0, revealed = false, graded = 0, note = '';
  if (!['predict', 'recall', 'explain'].includes(mode)) mode = 'predict';
  let pending = null, result = null, micOn = null;

  function build() {
    const ids = sectionsWith();
    if (scope === null || (scope && !ids.includes(scope))) { const here = S.here().section; scope = here && ids.includes(here) ? here : (ids[0] || ''); }
    queue = [];
    if (mode === 'predict') queue = (scope ? [scope] : ids).map((cid) => ({ kind: 'predict', section: cid }));
    else if (mode === 'recall') {
      if (scope) {
        const s = S.section(scope);
        queue = s ? s.units.filter((uid) => { const u = S.unit(uid); return u && u.take; }).map((uid) => ({ kind: 'recall', unit: uid, section: scope })) : [];
        if (!queue.length && s && s.take) queue = [{ kind: 'recall', section: scope }];
      } else queue = ids.map((cid) => ({ kind: 'recall', section: cid }));
    }
    at = 0; revealed = false; graded = 0; note = ''; result = null;
  }
  function open(opts) {   // (opts: {mode, scope}, '' the whole text: from the end of the text, below)
    const chatX = document.querySelector('.chat:not([hidden]) .ch-x');
    if (chatX) chatX.click();
    if (opts && opts.mode) { mode = opts.mode; store.set('textfold.study.mode', mode); }
    if (opts && opts.scope !== undefined) scope = opts.scope;
    build();
    panel.hidden = false;
    studyBtn.classList.add('on');
    render();
    loadCards().then(() => { if (!panel.hidden && !revealed) render(); });
  }
  function close() { panel.hidden = true; studyBtn.classList.remove('on'); stopMic(); if (panel.contains(document.activeElement)) document.activeElement.blur(); }
  studyBtn.addEventListener('click', () => (panel.hidden ? open() : close()));

  function head() {
    const t = T(), ids = sectionsWith();
    const opts = [`<option value=""${scope === '' ? ' selected' : ''}>${esc(t.lr_whole)}</option>`,
      ...ids.map((cid) => `<option value="${esc(cid)}"${cid === scope ? ' selected' : ''}>${esc(whereOf(S.section(cid)))}</option>`)].join('');
    const tab = (k) => `<button type="button" role="radio" data-mode="${k}" aria-checked="${k === mode}">${esc(t[`lr_${k}`])}</button>`;
    return `<div class="st-head"><b>${esc(t.lr_title)}</b><select class="st-scope" aria-label="${esc(t.lr_title)}">${opts}</select>` +
      `<button type="button" class="st-x" aria-label="${esc(t.lr_x)}" title="${esc(t.lr_x)}">×</button></div>` +
      `<div class="st-tabs" role="radiogroup">${tab('predict')}${tab('recall')}${APP ? tab('explain') : ''}</div>`;
  }
  const gradeRow = () => { const t = T(); return `<div class="st-grade"><span>${esc(t.lr_grade)}</span><div>${[1, 2, 3, 4].map((g) => `<button type="button" class="g${g}" data-g="${g}">${esc(t[`lr_g${g}`])}</button>`).join('')}</div></div>`; };
  const sents = (xs) => xs.filter(Boolean).map((x) => `<p>${esc(x)}</p>`).join('');

  function itemHtml(it) {
    const t = T(), s = S.section(it.section), u = it.unit ? S.unit(it.unit) : null;
    const k = u && s ? s.units.indexOf(it.unit) + 1 : 0;
    const where = u ? whereOf(s) + (k ? ` · ${t.lr_para.replace('{k}', k)}` : '') : '';   // (a section's name is its cue)
    const card = APP ? cardFor(it.kind, { unit: it.unit || null, section: it.unit ? null : it.section }) : null;
    const status = card && card.srs && card.srs.reps ? `<span class="st-when">${esc(t.lr_next_due.replace('{when}', when(card.srs.due)))}</span>` : '';
    const q = it.kind === 'predict' ? t.lr_predict_q : u ? t.lr_recall_q : t.lr_recall_qs;
    const cue = u ? (u.topic || u.take.split(/\s+/).slice(0, 4).join(' ') + '…') : `${s ? s.title : ''}${s && s.topic ? ` <em>· ${esc(s.topic)}</em>` : ''}`;
    let out = `<div class="st-where"><span>${esc(where)}</span><span class="st-n">${esc(t.lr_of.replace('{i}', at + 1).replace('{n}', queue.length))}</span></div>` +
      `<div class="st-cue">${u ? esc(cue) : cue}</div><div class="st-q">${esc(q)}${status}</div>`;
    const local = u ? u.local : !!s && s.units.length > 0 && s.units.every((uid) => { const x = S.unit(uid); return !x || x.local; });
    if (local) out += `<p class="st-local">${esc(t.lr_local)}</p>`;
    if (!revealed) {
      return out + `<textarea class="st-try" rows="2" placeholder="${esc(it.kind === 'predict' ? t.lr_guess_ph : t.lr_recall_ph)}">${esc(note)}</textarea>` +
        `<div class="st-acts"><button type="button" class="st-skip">${esc(t.lr_skip)}</button><button type="button" class="st-reveal">${esc(t.lr_reveal)}</button></div>`;
    }
    if (note.trim()) out += `<div class="st-yours"><span>${esc(t.lr_yours)}</span>${esc(note)}</div>`;
    if (u) {
      out += `<div class="st-ans"><span class="st-l">${esc(t.lr_take)} · ${esc(t.lr_model)}</span><p class="st-take">${esc(u.take)}</p>` +
        (u.reason ? `<span class="st-l">${esc(t.lr_reason)}</span><p>${esc(u.reason)}</p>` : '') +
        `<span class="st-l">${esc(t.lr_authors)}</span><div class="st-src">${sents(u.brief.length ? u.brief : [u.full])}</div></div>`;
    } else if (s) {
      const paras = s.units.map((uid) => S.unit(uid)).filter((x) => x && x.take).slice(0, 8);
      out += `<div class="st-ans">${s.take ? `<span class="st-l">${esc(t.lr_take)} · ${esc(t.lr_model)}</span><p class="st-take">${esc(s.take)}</p>` : ''}` +
        (paras.length ? `<span class="st-l">${esc(t.lr_paras)}</span><ul>${paras.map((x) => `<li>${esc(x.take)}</li>`).join('')}</ul>` : '') + '</div>';
    }
    return out + gradeRow() + `<div class="st-acts left"><button type="button" class="st-show">${esc(it.kind === 'predict' ? t.lr_read : t.lr_show)}</button></div>`;
  }

  function explainHtml() {
    const t = T(), s = scope ? S.section(scope) : null;
    const q = s ? t.lr_explain_q.replace('{where}', whereOf(s)) : t.lr_explain_qw;
    let out = `<div class="st-q">${esc(q)}</div>`;
    const rec = window.SpeechRecognition || window.webkitSpeechRecognition;
    out += `<div class="st-ex"><textarea class="st-text" rows="7" placeholder="${esc(t.lr_explain_ph)}"${pending ? ' disabled' : ''}>${esc(note)}</textarea>` +
      (rec ? `<button type="button" class="st-mic${micOn ? ' on' : ''}" title="${esc(micOn ? t.lr_mic_stop : t.lr_mic)}" aria-label="${esc(micOn ? t.lr_mic_stop : t.lr_mic)}">${ICON.mic}</button>` : '') + '</div>' +
      `<p class="st-micmsg" hidden></p>` +
      `<div class="st-acts"><button type="button" class="st-check"${pending || !note.trim() ? ' disabled' : ''}>${esc(pending ? t.lr_checking : t.lr_check)}</button></div>`;
    if (result && result.error) out += `<p class="st-err">${esc(result.error === 'no-model' ? t.lr_no_model : `${t.lr_failed}: ${result.error}`)}</p>`;
    else if (result) out += feedbackHtml(result.explain, result.cards.length);
    const mine = explains.filter((x) => (x.section || '') === (scope || '') && (!result || x.id !== result.explain.id)).reverse();
    if (mine.length) {
      out += `<details class="st-earlier"><summary>${esc(t.lr_earlier)} (${mine.length})</summary>${mine.map((x) => `<div class="st-old" data-x="${esc(x.id)}">` +
        `<div class="st-old-h"><span>${esc(new Date(x.at).toLocaleString(I18Nui()))}</span><button type="button" class="st-forget" title="${esc(t.lr_forget)}" aria-label="${esc(t.lr_forget)}">×</button></div>` +
        `<p class="st-old-t">${esc(x.text)}</p>${feedbackHtml(x, (x.cards || []).length, true)}</div>`).join('')}</details>`;
    }
    return out;
  }
  const chips = (cites) => (cites || []).map((c) => {
    const s = S.section(c.section), k = c.unit && s ? s.units.indexOf(c.unit) + 1 : 0;
    const label = c.unit ? (k ? `${s.num ? `§${s.num}` : ''} ${T().lr_para.replace('{k}', k)}`.trim() : '¶') : (s ? (s.num ? `§${s.num}` : s.title.slice(0, 24)) : '§');
    return `<button type="button" class="st-cite" ${c.unit ? `data-u="${esc(c.unit)}"` : `data-s="${esc(c.section || '')}"`}>${esc(label)}</button>`;
  }).join('');
  function feedbackHtml(x, made, old = false) {
    const t = T();
    const list = (title, cls, items, line) => (items && items.length ? `<div class="st-fb ${cls}"><span class="st-l">${esc(title)}</span><ul>${items.map((y) => `<li>${line(y)} ${chips(y.cites)}</li>`).join('')}</ul></div>` : '');
    return `<div class="st-feedback">${x.verdict ? `<p class="st-verdict">${esc(x.verdict)}</p>` : ''}` +
      list(t.lr_got, 'got', x.got, (y) => esc(y.point)) +
      list(t.lr_missed, 'missed', x.missed, (y) => esc(y.point)) +
      list(t.lr_wrong, 'wrong', x.wrong, (y) => `<s>${esc(y.said)}</s> ${esc(t.lr_text_says)}${esc(y.correct)}`) +
      (made && !old ? `<p class="st-made">${esc(t.lr_cards.replace('{n}', made))} · <a href="/notes#review">${esc(t.lr_review_link)} →</a></p>` : '') + '</div>';
  }

  function render() {
    const t = T();
    let body;
    if (mode === 'explain') body = explainHtml();
    else if (!queue.length) body = `<p class="st-empty">${esc(t.lr_empty)}</p>`;
    else if (at >= queue.length) body = `<p class="st-done">${esc(t.lr_done.replace('{n}', graded))}</p><div class="st-acts"><button type="button" class="st-again">${esc(t.lr_again)}</button>${APP ? `<a class="st-golink" href="/notes#review">${esc(t.lr_review_link)} →</a>` : ''}</div>`;
    else body = itemHtml(queue[at]);
    panel.innerHTML = head() + `<div class="st-body" data-mode="${mode}">${body}${!APP && mode !== 'explain' ? `<p class="st-static">${esc(t.lr_static)}</p>` : ''}</div>` +
      `<p class="st-toast" hidden></p>`;
    S.texify(panel);
    const f = panel.querySelector('.st-try, .st-text');
    if (f && !pending) { f.focus(); f.setSelectionRange(f.value.length, f.value.length); }
  }
  function toast(text) {
    const el = panel.querySelector('.st-toast');
    if (!el) return;
    el.textContent = text; el.hidden = false;
    clearTimeout(toast.timer); toast.timer = setTimeout(() => { el.hidden = true; }, 3200);
  }

  async function grade(g) {
    const it = queue[at];
    const target = { unit: it.unit || null, section: it.unit ? null : it.section };
    at += 1; revealed = false; note = ''; graded += 1;
    render();
    if (!APP) return;
    const s = S.section(it.section), u = it.unit ? S.unit(it.unit) : null;
    try {
      const card = await S.post(`/api/learn/${encodeURIComponent(PID)}`, { op: 'grade', g, kind: it.kind, target, lang: S.lang,
        front: u ? (u.topic || whereOf(s)) : whereOf(s), back: u ? u.take : (s ? s.take : '') });
      cards = cards.filter((c) => c.id !== card.id).concat([card]);
      toast(T().lr_saved_due.replace('{when}', when(card.srs.due)));
    } catch (err) { toast(String(err.message || err)); }
  }

  async function check() {
    const text = note.trim();
    if (!text || pending) return;
    stopMic();
    pending = true; result = null;
    render();
    try {
      result = await S.post('/api/learn/explain', { paper: PID, section: scope || null, text, lang: S.lang, ui: S.readerLang() });
      explains = explains.concat([result.explain]);
      cards = cards.concat(result.cards || []);
    } catch (err) { result = { error: String(err.message || err).slice(0, 300) }; }
    pending = false;
    render();
    const fb = panel.querySelector('.st-feedback, .st-err');
    if (fb) fb.scrollIntoView({ block: 'nearest' });
  }

  // dictation, where the browser has it (Chrome, Edge; not the app's Electron, which has no speech service: the
  // system's own dictation types into the field there)
  function stopMic() { if (micOn) { const m = micOn; micOn = null; try { m.stop(); } catch { /* ended */ } } }
  function startMic(btn) {
    const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
    const field = panel.querySelector('.st-text'), msg = panel.querySelector('.st-micmsg');
    if (!Rec || !field) return;
    const rec = new Rec();
    rec.lang = S.htmlLang(); rec.continuous = true; rec.interimResults = true;
    const base = field.value.replace(/\s*$/, ''), finals = [];
    rec.onresult = (e) => {
      let interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        if (e.results[i].isFinal) finals.push(e.results[i][0].transcript.trim()); else interim += e.results[i][0].transcript;
      }
      field.value = [base, ...finals, interim.trim()].filter(Boolean).join(' ');
      note = field.value;
      const b = panel.querySelector('.st-check'); if (b) b.disabled = !note.trim();
    };
    rec.onerror = (e) => { if (msg && e.error !== 'aborted' && e.error !== 'no-speech') { msg.textContent = T().lr_mic_no; msg.hidden = false; } };
    rec.onend = () => { if (micOn === rec) micOn = null; const b = panel.querySelector('.st-mic'); if (b) { b.classList.remove('on'); b.title = T().lr_mic; } };
    try { rec.start(); } catch { if (msg) { msg.textContent = T().lr_mic_no; msg.hidden = false; } return; }
    micOn = rec;
    btn.classList.add('on'); btn.title = T().lr_mic_stop;
  }

  panel.addEventListener('input', (e) => {
    if (e.target.matches('.st-try, .st-text')) {
      note = e.target.value;
      const b = panel.querySelector('.st-check'); if (b) b.disabled = !note.trim() || !!pending;
    }
  });
  panel.addEventListener('change', (e) => {
    if (!e.target.matches('.st-scope')) return;
    scope = e.target.value;
    build(); render();
  });
  panel.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.classList.contains('st-x')) { close(); return; }
    if (b.dataset.mode) { mode = b.dataset.mode; store.set('textfold.study.mode', mode); build(); render(); return; }
    if (b.classList.contains('st-reveal')) { revealed = true; render(); return; }
    if (b.classList.contains('st-skip')) { at += 1; note = ''; revealed = false; render(); return; }
    if (b.dataset.g) { grade(+b.dataset.g); return; }
    if (b.classList.contains('st-again')) { build(); render(); return; }
    if (b.classList.contains('st-show')) { const it = queue[at]; if (it.unit) S.show(it.unit); else S.showSection(it.section); return; }
    if (b.classList.contains('st-check')) { check(); return; }
    if (b.classList.contains('st-mic')) { if (micOn) stopMic(); else startMic(b); return; }
    if (b.classList.contains('st-cite')) { if (b.dataset.u) S.show(b.dataset.u); else if (b.dataset.s) S.showSection(b.dataset.s); return; }
    if (b.classList.contains('st-forget')) {
      const id = b.closest('.st-old').dataset.x;
      S.post(`/api/learn/${encodeURIComponent(PID)}`, { op: 'forget', explain: id })
        .then((d) => { cards = d.cards || []; explains = d.explains || []; render(); }, () => {});
    }
  });
  panel.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { e.preventDefault(); close(); return; }
    e.stopPropagation();   // (the reader's keys, 1 to 5 and the rest, are not for the panel's fields)
    if (e.target.matches('.st-try') && e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); revealed = true; render(); return; }
    if (e.target.matches('.st-text') && e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); check(); return; }
    if (revealed && !e.target.matches('textarea') && /^[1-4]$/.test(e.key)) { e.preventDefault(); grade(+e.key); }
  });

  // ── Listen: the text read aloud at the level being read, from the paragraph in view; each paragraph lit while it is
  //    read. A level changed while it reads: the next paragraph is read at the new level ──
  let speaking = null;   // {i, steps, el}
  const RATES = [0.8, 1, 1.2, 1.5, 1.8, 2.2];
  let rate = +store.get('textfold.listen.rate') || 1;
  const sayable = (x) => String(x || '').replace(/\$\$?[^$]+\$\$?/g, ` ${T().lr_ls_formula} `).replace(/\[\[[^\]]*\]\]/g, '').replace(/\s+/g, ' ').trim();
  function steps() {   // every section's heading, then its paragraphs, in reading order
    const out = [];
    for (const c of D.chunks) {
      out.push({ section: c.id });
      for (const uid of c.units) if (D.units[uid]) out.push({ unit: uid, section: c.id });
    }
    return out;
  }
  function linesAt(st) {   // what a step reads at the level being read
    const L = S.level;
    if (!st.unit) {
      const s = S.section(st.section);
      if (!s) return [];
      return [whereOf(s).replace(/^§/, ''), ...(L <= 1 && s.take ? [s.take] : [])];
    }
    if (L === 0) return [];
    const u = S.unit(st.unit);
    if (!u) return [];
    if (L >= 4) return u.full ? u.full.split(/(?<=[.!?。！？])\s+/) : [];
    if (L === 3) return u.brief.length ? u.brief : [u.take];
    return [L === 2 ? u.key : u.take];
  }
  function pickVoice() {
    const want = (S.htmlLang() || 'en').toLowerCase(), base = want.split('-')[0];
    const vs = speechSynthesis.getVoices().filter((v) => v && typeof v.lang === 'string');
    const chosen = store.get(`textfold.listen.voice.${base}`);
    return vs.find((v) => v.voiceURI === chosen) || vs.find((v) => v.lang.toLowerCase() === want && v.localService) || vs.find((v) => v.lang.toLowerCase() === want)
      || vs.find((v) => v.lang.toLowerCase().startsWith(base)) || null;
  }
  function light(el) {
    if (speaking && speaking.el && speaking.el !== el) speaking.el.classList.remove('tf-speaking');
    if (!el) return;
    el.classList.add('tf-speaking');
    if (speaking) speaking.el = el;
    const r = el.getBoundingClientRect();
    if (r.top < 70 || r.bottom > innerHeight - 90) el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }
  function next() {
    if (!speaking) return;
    const all = speaking.steps;
    while (speaking.i < all.length) {
      const st = all[speaking.i++];
      const lines = linesAt(st).map(sayable).filter(Boolean);
      if (!lines.length) continue;
      light(st.unit ? S.el(st.unit) : S.head(st.section));
      const me = speaking, voice = pickVoice();
      lines.forEach((line, k) => {
        const u = new SpeechSynthesisUtterance(line);
        u.lang = S.htmlLang(); u.rate = rate;
        if (voice) try { u.voice = voice; } catch { /* (not a voice of this system) */ }
        if (k === lines.length - 1) u.onend = () => { if (speaking === me) next(); };
        u.onerror = (e) => { if (speaking === me && e.error !== 'interrupted' && e.error !== 'canceled') stopListen(); };
        speechSynthesis.speak(u);
      });
      return;
    }
    stopListen();
  }
  function startListen() {
    const all = steps(), here = S.here();
    let i = here.unit ? all.findIndex((s) => s.unit === here.unit) : here.section ? all.findIndex((s) => !s.unit && s.section === here.section) : 0;
    if (i < 0) i = 0;
    speechSynthesis.cancel();
    speaking = { i, steps: all, el: null };
    labels();
    listenBtn.classList.add('on');
    rateBox.hidden = false;
    const go = () => { if (speaking) next(); };
    if (!speechSynthesis.getVoices().length) {   // (the voices arrive a moment after the page: wait for them, a little)
      let started = false;
      const once = () => { if (!started) { started = true; go(); } };
      speechSynthesis.addEventListener('voiceschanged', once, { once: true });
      setTimeout(once, 800);
    } else go();
  }
  function stopListen() {
    const was = speaking;
    speaking = null;
    speechSynthesis.cancel();
    if (was && was.el) was.el.classList.remove('tf-speaking');
    listenBtn.classList.remove('on');
    rateBox.hidden = true;
    labels();
  }
  listenBtn.addEventListener('click', () => (speaking ? stopListen() : startListen()));
  // the speed, while it reads: beside the button
  const rateBox = h('select', 'listenrate');
  rateBox.hidden = true;
  rateBox.innerHTML = RATES.map((r) => `<option value="${r}"${r === rate ? ' selected' : ''}>${r}×</option>`).join('');
  listenBtn.after(rateBox);
  rateBox.addEventListener('change', () => {
    rate = +rateBox.value; store.set('textfold.listen.rate', String(rate));
    if (speaking) { const i = Math.max(0, speaking.i - 1); speechSynthesis.cancel(); speaking = { ...speaking, i }; setTimeout(next, 50); }
  });
  addEventListener('keydown', (e) => { if (e.key === 'Escape' && speaking && !e.target.closest('input, textarea, select')) stopListen(); });
  addEventListener('pagehide', () => { if (speaking) speechSynthesis.cancel(); });

  document.addEventListener('tf-lang', () => { labels(); rateBox.title = T().lr_ls_rate; if (!panel.hidden) render(); });
  labels();
  rateBox.title = T().lr_ls_rate;
  loadCards();
  // ── how far it is read, and the end of the text (app only: library.py keeps them). The furthest paragraph reached, as
  //    the share of the text's words before it (reader.js, study.share), goes to the library as the reader scrolls (only
  //    ever further). Past the last section, a card: mark it done (it goes to the Archive, out of the library's list), or
  //    first test oneself on it while it is fresh ──
  if (APP) {
    const ids = D.chunks.flatMap((c) => c.units).filter((uid) => D.units[uid]);
    const index = new Map(ids.map((uid, k) => [uid, k]));
    let far = 0, sent = 0, timer = 0;
    const send = (keepalive = false) => {
      if (far <= sent + 0.004) return;
      sent = far;
      fetch('/api/papers/progress', { method: 'POST', headers: { 'Content-Type': 'application/json' }, keepalive,
        body: JSON.stringify({ paper: PID, share: far }) }).catch(() => {});
    };
    const reached = (share) => { if (share > far) { far = share; clearTimeout(timer); timer = setTimeout(send, 2500); } };
    let ticking = false;
    addEventListener('scroll', () => {
      if (ticking) return;
      ticking = true;
      setTimeout(() => {
        ticking = false;
        const share = S.share ? S.share() : null, at = share == null && S.here().unit;   // (by the words, as the top bar has it)
        if (share != null) reached(share);
        else if (at && index.has(at) && ids.length) reached((index.get(at) + 1) / ids.length);
      }, 700);
    }, { passive: true });
    addEventListener('pagehide', () => send(true));

    const end = h('section', 'tf-end');
    end.setAttribute('aria-label', T().rd_end_title);
    const docEl = document.getElementById('doc');
    if (docEl) docEl.after(end);
    const isDone = () => !!(window.DRApp && window.DRApp.isDone && window.DRApp.isDone());
    function drawEnd() {
      const t = T();
      end.innerHTML = isDone()
        ? `<p class="tf-end-done">✓ ${esc(t.rd_end_done)}</p><div class="tf-end-acts"><button type="button" data-end="undo">${esc(t.rd_end_undo)}</button></div>`
        : `<h3>${esc(t.rd_end_title)}</h3><p>${esc(t.rd_end_sub)}</p><div class="tf-end-acts">` +
          `<button type="button" class="primary" data-end="done">✓ ${esc(t.rd_end_mark)}</button>` +
          `<button type="button" data-end="explain">${esc(t.rd_end_explain)}</button><button type="button" data-end="recall">${esc(t.rd_end_recall)}</button></div>`;
    }
    end.addEventListener('click', (e) => {
      const b = e.target.closest('button[data-end]');
      if (!b) return;
      const act = b.dataset.end;
      if (act === 'done' || act === 'undo') {
        if (window.DRApp && window.DRApp.done) { b.disabled = true; window.DRApp.done(act === 'done'); }
      } else open({ mode: act, scope: '' });
    });
    new IntersectionObserver((xs) => { if (xs.some((x) => x.isIntersecting)) { reached(1); drawEnd(); } }).observe(end);
    document.addEventListener('tf-done', drawEnd);
    document.addEventListener('tf-lang', drawEnd);
    drawEnd();
    setTimeout(drawEnd, 0);   // (once app.js, after this script, knows whether it is done)
  }

  window.__study = { open, close, get mode() { return mode; }, listen: startListen, stopListen, get speaking() { return !!speaking; } };
})();
