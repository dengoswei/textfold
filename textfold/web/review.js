// Review, on the notes page (/notes#review): the cards of the whole library that are due, one at a time, the most
// overdue first (textfold/learn.py, /api/review). A card asks (a paragraph's topic, a section's title, a question an
// explanation missed, a note); the reader recalls, shows the answer with the author's words that bear it out, and grades
// it (1 missed it, 2 partly, 3 got it, 4 easy: the keys too, Space to show), which schedules it again. The cards go out
// as a file for Anki's import or Obsidian's Spaced Repetition plugin. notes.js shows this view; it is drawn here.
window.TFReview = (() => {
  'use strict';
  let data = null, i = 0, shown = false, reviewed = 0, ahead = false, loading = null, root = null, ctx = null;
  const KIND = { recall: 'lr_rv_kind_recall', predict: 'lr_rv_kind_predict', gap: 'lr_rv_kind_gap', note: 'lr_rv_kind_note' };

  async function load() {
    loading = fetch(`/api/review${ahead ? '?ahead=1' : ''}`, { cache: 'no-store' }).then((r) => r.json());
    try { data = await loading; } catch { data = { cards: [], total: 0, due: 0, soon: 0 }; }
    loading = null; i = 0; shown = false;
    draw();
  }
  function placeOf(x) {
    const f = x.face || {}, lang = x.card.lang ? `?lang=${encodeURIComponent(x.card.lang)}` : '';
    const frag = x.card.kind === 'note' && x.card.note ? `#n=${encodeURIComponent(x.card.note)}` : f.unit ? `#u=${encodeURIComponent(f.unit)}` : f.section ? `#s=${encodeURIComponent(f.section)}` : '';
    return `/p/${encodeURIComponent(x.paper)}${lang}${frag}`;
  }
  const para = (s, esc) => String(s || '').split('\n').filter((x) => x.trim()).map((x) => `<p>${esc(x.replace(/^- /, '• '))}</p>`).join('');

  function draw() {
    if (!root || !ctx) return;
    const { T, esc } = ctx;
    if (!data) { root.innerHTML = `<p class="rv-empty">${esc(T.nb_loading || '…')}</p>`; return; }
    const head = `<div class="rv-head"><div class="rv-counts">` +
      `<b>${esc(T.lr_rv_due.replace('{n}', Math.max(0, data.due - reviewed)))}</b>` +
      (data.soon ? `<span>${esc(T.lr_rv_soon.replace('{n}', data.soon))}</span>` : '') +
      `<span>${esc(T.lr_rv_total.replace('{n}', data.total))}</span></div><div class="rv-tools">` +
      (data.total ? `<button type="button" class="rv-out" data-fmt="anki" title="${esc(T.lr_rv_anki_tip)}">${esc(T.lr_rv_anki)}</button>` +
        `<button type="button" class="rv-out" data-fmt="obsidian" title="${esc(T.lr_rv_obs_tip)}">${esc(T.lr_rv_obsidian)}</button>` : '') + '</div></div>';
    let body;
    const x = data.cards[i];
    if (!data.total) body = `<p class="rv-empty">${esc(T.lr_rv_none)}</p>`;
    else if (!x) {
      body = `<div class="rv-card rv-fin"><p>${esc(reviewed ? T.lr_rv_done.replace('{n}', reviewed) : T.lr_rv_clear)}</p>` +
        (!ahead ? `<button type="button" class="rv-ahead">${esc(T.lr_rv_ahead)}</button>` : '') + '</div>';
    } else {
      const f = x.face || {};
      body = `<div class="rv-card"><div class="rv-meta"><span class="rv-kind k-${esc(x.card.kind)}">${esc(T[KIND[x.card.kind]] || x.card.kind)}</span>` +
        `<a href="/p/${encodeURIComponent(x.paper)}">${esc(x.title)}</a>${f.where ? `<span>· ${esc(f.where)}</span>` : ''}` +
        `<span class="rv-pos">${i + 1} / ${data.cards.length}</span></div>` +
        `<div class="rv-front">${esc(f.front || '')}</div>` +
        (f.gone ? `<p class="rv-gone">${esc(T.lr_rv_gone)}</p>` : '') +
        (shown ? `<div class="rv-back"><div class="rv-ans">${para(f.back, esc)}</div>` +
          (f.more ? `<div class="rv-more">${para(f.more, esc)}</div>` : '') +
          (f.check && f.check.length ? `<div class="rv-check"><span>${esc(T.lr_authors)}</span>${f.check.map((s) => `<p>${esc(s)}</p>`).join('')}</div>` : '') +
          `</div><div class="rv-grade">${[1, 2, 3, 4].map((g) => `<button type="button" class="g${g}" data-g="${g}"><kbd>${g}</kbd>${esc(T[`lr_g${g}`])}</button>`).join('')}</div>`
          : `<p class="rv-hint">${esc(T.lr_rv_think)}</p><div class="rv-acts"><button type="button" class="rv-show"><kbd>␣</kbd>${esc(T.lr_rv_show)}</button></div>`) +
        `<div class="rv-foot"><a href="${placeOf(x)}">${esc(T.lr_rv_open)} →</a><button type="button" class="rv-del">${esc(T.lr_rv_delete)}</button></div></div>`;
    }
    root.innerHTML = head + body + '<p class="rv-toast" hidden></p>';
  }
  function toast(text) {
    const el = root && root.querySelector('.rv-toast');
    if (!el) return;
    el.textContent = text; el.hidden = false;
    clearTimeout(toast.t); toast.t = setTimeout(() => { el.hidden = true; }, 3500);
  }
  const post = (pid, body) => fetch(`/api/learn/${encodeURIComponent(pid)}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    .then((r) => r.json().then((d) => (r.ok ? d : Promise.reject(new Error(d.error || r.status)))));

  async function grade(g) {
    const x = data && data.cards[i];
    if (!x || !shown) return;
    i += 1; shown = false; reviewed += 1;
    draw();
    try { await post(x.paper, { op: 'grade', id: x.card.id, g }); } catch (err) { toast(String(err.message || err)); }
  }
  async function remove() {
    const x = data && data.cards[i];
    if (!x) return;
    data.cards.splice(i, 1); data.total -= 1; data.due = Math.max(0, data.due - 1); shown = false;
    draw();
    try { await post(x.paper, { op: 'delete', id: x.card.id }); } catch (err) { toast(String(err.message || err)); }
  }
  async function out(fmt) {
    const { T } = ctx;
    const got = await fetch(`/api/review/export?fmt=${fmt}`).then((r) => r.json());
    const type = fmt === 'anki' ? 'text/plain' : 'text/markdown';
    let name = got.name;
    if (window.desktop && window.desktop.saveFile) name = await window.desktop.saveFile(got.name, got.text);
    else {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([got.text], { type: `${type};charset=utf-8` }));
      a.download = got.name; document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    }
    if (name) toast(T.lr_rv_saved.replace('{name}', name));
  }

  function bind(el) {
    el.addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.classList.contains('rv-show')) { shown = true; draw(); }
      else if (b.dataset.g) grade(+b.dataset.g);
      else if (b.classList.contains('rv-del')) remove();
      else if (b.classList.contains('rv-ahead')) { ahead = true; reviewed = 0; load(); }
      else if (b.classList.contains('rv-out')) out(b.dataset.fmt).catch((err) => toast(String(err.message || err)));
    });
  }
  addEventListener('keydown', (e) => {
    if (!root || root.hidden || !data || e.metaKey || e.ctrlKey || e.altKey || e.target.closest('input, textarea, select')) return;
    if (e.key === ' ' && !shown && data.cards[i]) { e.preventDefault(); shown = true; draw(); }
    else if (shown && /^[1-4]$/.test(e.key)) { e.preventDefault(); grade(+e.key); }
  });

  return {
    // drawn into el with the page's words (T) and escaping (esc); the cards fetched again when the view is opened
    render(el, c) {
      ctx = c;
      if (root !== el) { root = el; bind(el); }
      if (!data && !loading) load(); else draw();
    },
    refresh() { data = null; reviewed = 0; ahead = false; load(); },
  };
})();
