// TextFold's button in the browser: the page in the tab, as its reader sees it (snapshot.js, in each frame the tab
// lets it into), and its article as reading views read it (reader.js, on that snapshot), sent to TextFold on this
// computer by native messaging (textfold/capture.py). The extension asks for the tab only when the reader clicks
// (activeTab): no page is read otherwise, and no port is opened on this computer. When TextFold cannot be reached
// (not installed, too old to let this extension in, its helper gone), a page of the extension says what to do
// (setup.html); its words, and the button's, are in the browser's language (_locales).
importScripts('connect.js');   // (HOST, PROTOCOL, unreachable, reach: setup.html's too)
const READERS = ['vendor/defuddle/defuddle.js', 'vendor/readability/Readability.js', 'reader.js'];
const say = (key, subs) => (chrome.i18n && chrome.i18n.getMessage(key, subs)) || key;
// TextFold's errors the reader can do something about, in the reader's words; the rest as TextFold said them
const ERRORS = { 'web-notext': 'err_notext', 'not-a-web-page': 'err_notweb', 'no-page': 'err_nopage', 'update-textfold': 'err_update',
  'youtube-notranscript': 'err_notranscript' };

function setup(why, tab) {
  chrome.tabs.create({ url: chrome.runtime.getURL(`setup.html#${why}`), ...(tab ? { index: tab.index + 1 } : {}) });
}


const badge = (tabId, text, color) => {
  chrome.action.setBadgeText({ tabId, text });
  if (color) chrome.action.setBadgeBackgroundColor({ tabId, color });
};

// the frames' own pages, put where the page shows them, and their own frames in them (again, a few deep at most):
// each by its frame's id where the snapshot has it (snapshot.js), else by its address, in order
function withFrames(top, frames) {
  const left = [...frames];
  const PLACE = /<div([^>]*?) data-tf-frame-src="([^"]*)"([^>]*)><!--TF-FRAME-(\d+)--><\/div>/g, ID = / data-tf-frame-id="(\d+)"/;
  const unq = (s) => s.replace(/&quot;/g, '"').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
  const fill = (html) => html.replace(PLACE, (all, a, src, b) => {
    const id = ID.exec(b), i = id ? left.findIndex((f) => f.frameId === +id[1]) : left.findIndex((f) => f.url === unq(src));
    if (i < 0) return all;
    const body = /<body[^>]*>([\s\S]*)<\/body>/.exec(left.splice(i, 1)[0].html);
    return `<div${a} data-tf-frame-src="${src}"${b.replace(ID, '')}>${body ? body[1] : ''}</div>`;
  });
  let html = top.html;
  for (let n = 0; n < 8; n++) { const next = fill(html); if (next === html) break; html = next; }
  // (the ids are the tab's, of this capture: not sent; a frame not found keeps its place, empty)
  return html.replace(PLACE, (all, a, src, b, k) => `<div${a} data-tf-frame-src="${src}"${b.replace(ID, '')}><!--TF-FRAME-${k}--></div>`);
}

// Run in the page's own world, not the extension's: where the page's MathJax drew a formula (its drawing has no
// MathML in it since MathJax 4), the formula's source, TeX or MathML, written on the drawing (data-tf-math) for the
// snapshot to keep. MathJax 3 and 4 list their formulas in startup.document.math, MathJax 2 in Hub.getAllJax().
// Nothing else of the page is read or changed.
function mathSources() {
  const MJ = window.MathJax;
  let n = 0;
  const mark = (el, src, mathml, display) => {
    if (!el || !el.setAttribute || typeof src !== 'string' || !src.trim()) return;
    el.setAttribute('data-tf-math', src.trim());
    el.setAttribute('data-tf-math-in', mathml ? 'mathml' : 'tex');
    if (display) el.setAttribute('data-tf-math-display', 'block');
    n += 1;
  };
  try {
    const doc = MJ && MJ.startup && MJ.startup.document;
    if (doc && doc.math) {
      for (const item of doc.math) mark(item.typesetRoot, item.math, /mathml/i.test((item.inputJax && item.inputJax.name) || ''), item.display);
    } else if (MJ && MJ.Hub && MJ.Hub.getAllJax) {
      for (const jax of MJ.Hub.getAllJax()) {
        const frame = document.getElementById(`${jax.inputID}-Frame`);
        const display = !!(jax.root && jax.root.Get && jax.root.Get('display') === 'block');
        mark(display && frame ? frame.parentNode : frame, jax.originalText, /mathml/i.test(String(jax.inputJax || '')), display);
      }
    }
  } catch (e) { /* a MathJax of another make: its formulas are read as drawn */ }
  return n;
}

// the snapshot's article, read in the tab's page (a service worker has no DOM to read it in); what went wrong, if
// either reader failed: TextFold reads the snapshot itself then
async function readings(tabId, html, url) {
  try {
    const target = { tabId, frameIds: [0] };
    await chrome.scripting.executeScript({ target, files: READERS });
    const [r] = await chrome.scripting.executeScript({ target, func: (h, u) => self.tfRead(h, u), args: [html, url] });
    return (r && r.result) || { errors: ['no-result'] };
  } catch (e) {
    return { errors: [String(e && e.message)] };
  }
}

// a YouTube video's page: its transcript too, read in the page (reader.js, tfYouTube; textfold/youtube.py)
const VIDEO = /^https:\/\/(?:(?:www|m)\.youtube\.com\/(?:watch\?|shorts\/|live\/)|youtu\.be\/)/;
async function transcriptOf(tabId, url) {
  try {
    const [r] = await chrome.scripting.executeScript({ target: { tabId, frameIds: [0] }, func: (u) => self.tfYouTube(u), args: [url] });
    return (r && r.result) || { errors: ['no-result'] };
  } catch (e) {
    return { errors: [String(e && e.message)] };
  }
}

async function capture(tab) {
  badge(tab.id, '…', '#6b6f76');
  chrome.action.setTitle({ tabId: tab.id, title: say('sending') });
  try {
    try {
      await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, world: 'MAIN', func: mathSources });
    } catch (e) { /* a frame it may not run in: its formulas are read as drawn */ }
    const got = await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, files: ['snapshot.js'] });
    const top = (got.find((r) => r.frameId === 0) || {}).result;
    if (!top || !top.html) throw new Error('no-page');
    const frames = got.filter((r) => r.frameId !== 0 && r.result && r.result.html).map((r) => ({ ...r.result, frameId: r.frameId }));
    const html = withFrames(top, frames);
    let read = await readings(tab.id, html, top.url);
    if (VIDEO.test(top.url)) read = { ...read, youtube: await transcriptOf(tab.id, top.url) };   // (after readings: its readers are in the page)
    const message = { format: 'textfold/snapshot', version: PROTOCOL, url: top.url, title: top.title, html,
                      read, taken: new Date().toISOString(), how: 'extension' };
    let reply;
    try {
      reply = await chrome.runtime.sendNativeMessage(HOST, message);
    } catch (e) {
      const why = unreachable(e && e.message);
      if (why) { setup(why, tab); throw new Error(why); }
      throw e;
    }
    if (!reply || !reply.ok) {
      if (reply && reply.error === 'update-textfold') setup('update', tab);
      throw new Error((reply && reply.error) || 'no-reply');
    }
    badge(tab.id, '✓', '#3f7d52');
    chrome.action.setTitle({ tabId: tab.id, title: say(!reply.open ? 'saved_closed' : reply.new === false ? 'already' : 'saved') });
    if (reply.open) chrome.tabs.create({ url: reply.open, index: tab.index + 1 });
    return reply;
  } catch (e) {
    const code = e && e.message;
    badge(tab.id, '!', '#b3412e');
    const said = ERRORS[code] ? say(ERRORS[code]) : ['missing', 'forbidden', 'exited'].includes(code) ? say('err_setup') : say('err_other', [String(code)]);
    chrome.action.setTitle({ tabId: tab.id, title: `TextFold: ${said}` });
    return { ok: false, error: code };
  }
}

chrome.action.onClicked.addListener(capture);
// once installed, a reader who has no TextFold yet (or one that does not let this extension in) is told what to do
chrome.runtime.onInstalled.addListener(async ({ reason }) => {
  if (reason !== 'install') return;
  const { why } = await reach();
  if (why) setup(why);
});
self.capture = capture;   // (TextFold's tests call it as a click would, and mathSources on pages of their own)
self.mathSources = mathSources;
self.reach = reach;   // (and setup.html's check)
