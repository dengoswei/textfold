"""A reader's notes on a paper: highlights, notes, and questions answered by the model.

One file per paper, papers/<id>/notes.json, in the format of docs/notes-format.md (the contract for every export).
The notes are the reader's own: they are kept apart from the generated layers, and nothing here rewrites a layer.
"""
import difflib
import functools
import inspect
import json
import math
import re
import sys
import threading
import time
from collections import Counter

from . import atomic, kinds, langs, llm, store
from .tokens import plain

FORMAT, VERSION = "textfold/notes", 1   # (files written under earlier names say "paperfold/notes" or "dynamic-reader/notes")
_LOCK = threading.RLock()   # the server answers on several threads; one writer at a time (read takes it too: _load)
_STOPPED = set()           # the questions the reader stopped (by their request's id), until their answers come back
_STOP_LOCK = threading.Lock()


class Stopped(Exception):
    """A question the reader stopped while the model was answering it: its answer, come back, is not kept."""


def stop(req):
    """The reader stopped a question (its words wrong, say). The model call under way is not called back; its answer,
    when it comes, goes nowhere."""
    with _STOP_LOCK:
        _STOPPED.add(str(req))


def _file(pid):
    return store.pdir(pid) / "notes.json"


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def kind(n):
    """A note's kind, as the reader counts them: a question ("ask"), a note with words ("note"), a highlight ("hl")."""
    return "ask" if n.get("kind") == "ask" else "note" if (n.get("text") or "").strip() else "hl"


def _parse(f):
    try:
        data = json.loads(store.read_text(f))
    except ValueError:
        return False
    return data if isinstance(data, dict) else False


def _load(f):
    """notes.json as written; None when there is none. One that does not read (cut short, emptied by a sync) is moved
    aside to notes.json.bad-<time>, kept to be recovered, rather than every read and write of the notes failing on it."""
    if not f.exists():
        return None
    data = _parse(f)
    if data is not False:
        return data
    with _LOCK:   # (read again inside: a writer of this process may have put a whole one in place meanwhile)
        if not f.exists():
            return None
        data = _parse(f)
        if data is not False:
            return data
        bad, n = f.with_name(f"{f.name}.bad-{time.strftime('%Y%m%d-%H%M%S')}"), 1
        while bad.exists():
            bad, n = f.with_name(f"{f.name}.bad-{time.strftime('%Y%m%d-%H%M%S')}-{n}"), n + 1
        f.replace(bad)
        print(f"textfold: {f} did not read as notes; moved aside to {bad.name}", file=sys.stderr, flush=True)
        return None


def read(pid):
    f = _file(pid)
    data = _load(f)
    if data is not None:
        data = {**data, "format": FORMAT}   # (an older file's name for the same format, renewed)
        base = store.text_lang(pid)
        if base != "en" and "en" not in store.languages(pid):
            for n in data.get("notes", []):
                _relabel(n, base)
        return data
    meta = json.loads(store.read_text(store.pdir(pid) / "meta.json"))
    return {"format": FORMAT, "version": VERSION,
            "paper": {"id": pid, "version": meta.get("version", ""), "title": meta.get("title", ""), "url": meta.get("abs_url", "")},
            "notes": []}


def _write(pid, data):
    atomic.write_json(_file(pid), data, indent=1)


def _relabel(note, base):
    """A note made on the ladder of a text in another language than English said "en": the ladder had that name when
    it was always English. Read as the text's own language (base) while the text has no English translation, the
    note stays where it was made; True when it said "en"."""
    said = False
    for x in [note.get("anchor") or {}, *turns(note)]:
        if x.get("lang") == "en":
            x["lang"], said = base, True
    return said


def settle_base(pid, base):
    """Before a text in another language than English is first translated into English: its notes that said "en"
    (_relabel) say its own language in the file, so that "en" from then on is the translation."""
    with _LOCK:
        data = None if base == "en" else _load(_file(pid))
        if data is None:
            return
        if any([_relabel(n, base) for n in data.get("notes", [])]):
            _write(pid, data)


def correct(pid, change):
    """The notes file changed by change(data) and written, one writer at a time: a correction of a translation kept
    (corrections.py: its "corrections"), the notes made in it moved with their words."""
    with _LOCK:
        data = read(pid)
        change(data)
        _write(pid, data)


def put(pid, note, frame=None):
    """Add a note, or replace the one with its id. The server stamps the times."""
    if not isinstance(note, dict) or not str(note.get("id", "")).startswith("n-") or not isinstance(note.get("anchor"), dict):
        raise ValueError("bad note")
    with _LOCK:
        data = read(pid)
        old = next((n for n in data["notes"] if n["id"] == note["id"]), None)
        note["created"] = (old or {}).get("created") or note.get("created") or now()
        note["updated"] = now()
        data["notes"] = [n for n in data["notes"] if n["id"] != note["id"]] + [note]
        a = note["anchor"]
        if "at" in a and not is_moment(a["at"]):
            raise ValueError("bad video time")
        if frame is not None:
            if "at" not in a:
                raise ValueError("a frame needs a video time")
            a["frame"] = save_frame(pid, note["id"], frame)
        try:
            _write(pid, data)
        except OSError:
            if frame is not None:
                _remove_unused_frame(pid, a["frame"], read(pid)["notes"])
            raise
        if old:
            _remove_unused_frame(pid, old["anchor"].get("frame"), data["notes"])
    return data


def delete(pid, nid):
    with _LOCK:
        data = read(pid)
        old = next((n for n in data["notes"] if n["id"] == nid), None)
        data["notes"] = [n for n in data["notes"] if n["id"] != nid]
        _write(pid, data)
        if old:
            _remove_unused_frame(pid, old["anchor"].get("frame"), data["notes"])
    return data


ASK_SCHEMA = {"type": "object", "properties": {
    "answer": {"type": "string"}, "takeaway": {"type": "string"},
    "next": {"type": "array", "items": {"type": "string"}}}, "required": ["answer", "takeaway", "next"]}
# a long text's first call, from its map: the paragraphs whose words it needs too (need; an empty list when none), which
# a second call gives it with ASK_SCHEMA, so that it asks once at most (optional: Codex's strict output lists it anyway)
ASK_MAP_SCHEMA = {**ASK_SCHEMA, "properties": {**ASK_SCHEMA["properties"], "need": {"type": "array", "items": {"type": "string"}}}}


def turns(note):
    """A question note's conversation: thread (from v0.9), or the single ask of the first notes."""
    return note.get("thread") or ([note["ask"]] if note.get("ask") else [])


def _text(u, atoms, lang):
    z = (u.get("tr") or {}).get(lang)   # (none in the text's own language)
    return plain(z["toks"] if z else u["toks"], atoms)


SYSTEM_ASK = ("You help a reader understand a research paper. You answer from the paper's own text and say where it says "
              "so. When the paper does not say something, you say that plainly and keep any general knowledge apart. "
              "You answer with JSON only.")
# the levels as the reader names them, and whose words each one holds
LEVELS = {4: ("Full", "the authors' own words"), 3: ("Brief", "the authors' own key sentences"),
          2: ("Key", "a two-sentence summary written by a model"), 1: ("Takeaway", "a one-line summary written by a model"),
          0: ("Topic", "a few words written by a model")}
STOP = set("the a an of and or to in on for with by at from as is are was were be been this that these those it its we our "
           "their they which what who how why when where does do did can could would should may might not no than then "
           "there here into about over under also such only more most less very mean means meaning".split())
# the pairs of characters a question is asked with, in Chinese, Japanese and Korean (what, why, how, meaning, this...):
# they say nothing about where the answer is, and would find any paragraph that happens to contain them
CJK_STOP = set("什么 是什 么意 意思 么是 怎么 怎样 为什 如何 哪些 哪个 这个 那个 这里 这些 那些 是否 能否 可以 一下 解释 请问 "
               "指的 是指 含义 為什 甚麼 這個 這裡 とは 何で 何を どう どう いう 意味 です すか って 무엇 의미 뭐야 이것".split())


def _terms(text):
    """The words a question can be matched on: Latin words and symbols (D=4 stays D=4), and pairs of CJK characters."""
    low = text.lower()
    latin = [w for w in re.findall(r"[a-z][a-z0-9]*(?:[=<>≤≥]\d+)?|\d+(?:\.\d+)?", low) if w not in STOP and len(w) > 1]
    cjk = re.findall(r"[぀-ヿ㐀-鿿가-힯]{2,}", text)
    return latin + [b for w in cjk for i in range(len(w) - 1) if (b := w[i:i + 2]) not in CJK_STOP]


def retrieve(doc, query, lang, skip=(), k=5):
    """The paragraphs anywhere in the paper that share the most telling words with the question and the selection
    (in the authors' text, and in the reader's language when it is another), best first."""
    units, atoms = doc["units"], doc["atoms"]
    bags = {uid: set(_terms(plain(u["toks"], atoms) + (" " + _text(u, atoms, lang) if lang in (u.get("tr") or {}) else ""))) for uid, u in units.items()}
    df = {}
    for bag in bags.values():
        for w in bag:
            df[w] = df.get(w, 0) + 1
    q, n = set(_terms(query)), len(units)
    score = {uid: sum(math.log(n / df[w]) for w in q if w in bag) for uid, bag in bags.items() if uid not in skip}
    return [uid for uid, sc in sorted(score.items(), key=lambda x: -x[1]) if sc > 0][:k]


TOOLS = """
You can search the web and open pages with your tools: use them for what the paper does not give, such as a work it
cites or builds on, a term it takes as known, or a figure to check. A statement from outside the paper ends with [[?]],
and each page you drew on is given where you use it, as a Markdown link [its title](https://…). The paper's own text
comes first."""


FULL_TOKENS = 20000   # the paper in full for every question, when it is no longer (a paper's body, most often): about
                      # 80,000 characters of English or 20,000 of Chinese. A longer text, a book, is given as its map
                      # (MAP_TOKENS) and the paragraphs the question needs, in the authors' words (see prompt)
FULL_MOST = 60000     # in full whenever the model takes it (CONTEXTS full), up to this (or the reader's own number, if
                      # more): a model whose error does not say it was too long (TOO_LONG), or that cuts it short
                      # without a word, is not sent a whole book on the chance
FULL_HEAD = "The paper in full, section by section, each paragraph in the authors' words after its number:"
MAP_HEAD = ("The paper's map, section by section (§1, §2...): each section's summary, then each paragraph's point after its "
            "number (a line written by a model, or the paragraph's first words). The authors' own words of the paragraphs "
            "the question needs are given below the map.")
MAP_TOKENS = 15000    # the map at most: a long text keeps every section, fewer paragraphs' points each (_map)
NEAR = 2              # the paragraphs either side of a selected one, given in the authors' words with it
SECTION_TOKENS = 6000  # a selected section's own paragraphs in the authors' words, at most (the best for the question first)
OPEN_TOKENS = 12000   # the paragraphs a second call is given in the authors' words, at most (open)
OPEN_MOST = 12        # the paragraphs (or sections) the model may ask for by number
TOO_LONG = re.compile(r"context[ _-]?(length|window|limit)|maximum context|too many tokens|token limit|reduce the length"
                      r"|(prompt|input|request) is too (long|large)|HTTP 413", re.I)


def _rough_tokens(text):
    """About as many tokens as a model counts in text, or a few more: a CJK character one, four other characters one."""
    cjk = len(re.findall(r"[぀-ヿ㐀-鿿가-힯]", text))
    return cjk + (len(text) - cjk) // 4


def _sections(doc):
    """The paper's sections with their paragraphs, in reading order, and last, untitled, the paragraphs no section has."""
    units, secs, seen = doc["units"], [], set()
    for c in doc["chunks"]:
        us = [u for u in c["units"] if u in units and u not in seen]
        seen.update(us)
        secs.append((c, us))
    rest = [u for u in units if u not in seen]
    return secs + ([(None, rest)] if rest else [])


def _numbered(doc):
    """Every paragraph's number, in reading order: the same for every question about the paper, and in both calls of
    one question (a number is copied right far more often than an id like S3.SS2.p4.1)."""
    nums = {}
    for _, us in _sections(doc):
        for u in us:
            nums.setdefault(u, str(len(nums) + 1))
    return nums


def _full(doc, tag, limit=None):
    """The paper in full, its paragraphs numbered in order (tag), under its sections' titles; None when it is longer
    than limit (tokens; FULL_TOKENS when not given)."""
    units, atoms = doc["units"], doc["atoms"]
    secs = [((f"## {c.get('num') or ''} {c.get('title') or ''}".replace("##  ", "## ").rstrip() if c else ""), us)
            for c, us in _sections(doc)]
    texts = {u: plain(units[u]["toks"], atoms) for _, us in secs for u in us}
    limit = FULL_TOKENS if limit is None else limit
    if _rough_tokens("".join(texts.values())) > limit:
        return None
    return "\n\n".join(((head + "\n") if head else "") + "\n".join(f"[{tag(u)}] {texts[u]}" for u in us) for head, us in secs if us)


def _point(doc, uid):
    """A paragraph's point, as the map gives it: its takeaway; or, where it has none (a line not generated, a
    paragraph folded away), its first words."""
    u, atoms = doc["units"][uid], doc["atoms"]
    lad = u.get("lad") or {}
    line = plain(lad["brief"][:lad["tn"]], atoms) if lad.get("brief") and lad.get("tn") else ""
    if line.strip():
        return line
    text = plain(u["toks"], atoms)
    return text if len(text) <= 160 else text[:160].rsplit(" ", 1)[0] + "…"


def _map(doc, tag, budget=None):
    """The paper's map: each section (§k, its number and title, and its summary where it has one), then each of its
    paragraphs' points after their numbers. Within budget (tokens, MAP_TOKENS): a long text keeps every section, and
    fewer paragraphs each, the first ones; a paragraph left out can still be asked for by its section."""
    budget, atoms = budget or MAP_TOKENS, doc["atoms"]
    secs = [(k, c, us) for k, (c, us) in enumerate(_sections(doc), 1)]
    points = {u: _point(doc, u) for _, _, us in secs for u in us}

    def head(k, c):
        title = f"{c.get('num') or ''} {c.get('title') or ''}".strip() if c else "(not in a section)"
        take = plain(c["lad"]["take"], atoms) if c and c.get("lad") and c["lad"].get("take") else ""
        return f"## §{k} {title}" + (f": {take}" if take else "")
    for per in (10 ** 6, 12, 6, 3, 1, 0):
        out = "\n".join(head(k, c) + "".join(f"\n[{tag(u)}] {points[u]}" for u in us[:per]) +
                        (f"\n  (… {len(us) - per} more paragraphs: ask for §{k})" if len(us) > per else "") for k, c, us in secs)
        if _rough_tokens(out) <= budget:
            return out
    return out[:budget * 4]


def _fit(doc, uids, budget, query, lang):
    """Of the paragraphs uids, those that fit in budget (tokens) in the authors' words: all of them when they fit, else
    the ones that share the most telling words with the query, then the first; in reading order."""
    units, atoms = doc["units"], doc["atoms"]
    size = {u: _rough_tokens(plain(units[u]["toks"], atoms)) for u in uids}
    if sum(size.values()) <= budget:
        return list(uids)
    inside = set(uids)
    ranked = retrieve(doc, query, lang, skip=set(units) - inside, k=len(uids))
    chosen, used = set(), 0
    for u in ranked + [u for u in uids if u not in set(ranked)]:
        if used + size[u] <= budget:
            chosen.add(u)
            used += size[u]
    return [u for u in uids if u in chosen]


# How much of a text a question is asked with, as the reader chose in the settings (models.ask_context):
#   lean  the fewest tokens: always its map and the paragraphs the question needs (a second call when it needs more)
#   auto  in full when it is short (FULL_TOKENS, or the reader's own number), else as lean
#   full  in full whenever the model takes it, up to FULL_MOST (or the reader's own number, if more); longer, or too
#         long for the model: as lean
CONTEXTS = ("lean", "auto", "full")


def prompt(doc, note, question, lang, earlier=(), ui=None, tools=False, full=True, context="auto", limit=None, info=None, guide=False,
           moment=None):
    """What the model is given (see _prompt): the prompt and the numbers, {"12": "S3.SS2.p4.1", ...}. info, a dict:
    filled with what the prompt was (_prompt's third value). guide: the reader asked to be led to the answer rather than
    given it (GUIDE). moment: a question about a moment of a video (_moment)."""
    text, nums, plan = _prompt(doc, note, question, lang, earlier, ui, tools, full, context, limit, guide, moment)
    if info is not None:
        info.update(plan)
    return text, nums


def _prompt(doc, note, question, lang, earlier=(), ui=None, tools=False, full=True, context="auto", limit=None, guide=False, moment=None):
    """What the model is given. A paper short enough (FULL_TOKENS; full) is given in full, first, so that a service that
    keeps a prompt's beginning (DeepSeek, OpenAI, Anthropic) reads it once for every question about it. A longer one is
    given as its map (_map: the sections' summaries and every paragraph's point), first and the same for every
    question, and then, in the authors' words, what the question is about: the selected paragraph and the ones either
    side of it (or the selected section's paragraphs), the passages from anywhere in it that share the question's words,
    and the paragraphs the earlier answers cited; the model may ask for more by number (need), which a second call
    gives it (ask, open). Then where the reader is and whose words they selected, the selection, the conversation so
    far. Paragraphs go by short numbers ([12]), which the answer cites inline and ask() turns back into paragraph ids.
    Returns the prompt, the numbers, and what the prompt was: {"map": True when it is the map's, "given": the paragraphs
    it gives in the authors' words, "secs": the sections by their § numbers}."""
    order = _numbered(doc)
    tag = lambda uid: order[uid]  # noqa: E731
    full = full and context != "lean"
    paper = _full(doc, tag, max(FULL_MOST, limit or 0) if context == "full" else limit) if full else None
    if paper is None:
        return _map_prompt(doc, note, question, lang, earlier, ui, tools, order, guide, moment)
    a = note["anchor"]
    units, atoms, chunks = doc["units"], doc["atoms"], doc["chunks"]
    unit = units.get(a.get("unit"))
    whole = a.get("on") == "paper"
    chunk = _chunk_of(doc, a)
    sec_name = f"{(chunk or {}).get('num') or ''} {(chunk or {}).get('title') or ''}".strip()
    line = lambda uid: plain(units[uid]["lad"]["brief"][:units[uid]["lad"]["tn"]], atoms)  # noqa: E731
    outline = "\n".join(f"- {c.get('num') or ''} {c['title']}: {plain(c['lad']['take'], atoms)}".strip() + ("   <- the reader is here" if c is chunk else "")
                        for c in chunks if c.get("lad"))
    name, whose = LEVELS.get(a.get("level", 4), LEVELS[4])
    quote = _quote(a)
    if whole:
        where = (f"They are reading at the {name} level of a zoomable reader and asked about the paper as a whole. Answer "
                 "from the authors' text, given in full above.")
        body = ""
    elif unit:
        where = _where_unit(a, name, whose, sec_name)
        body = f"The paragraph, in the authors' words:\n{plain(unit['toks'], atoms)}"
        if (unit.get("tr") or {}).get(lang):
            body += f"\n\n(The same paragraph in {langs.name(lang)}, as the reader sees it:)\n{_text(unit, atoms, lang)}"
    else:
        sec_units = (chunk or {}).get("units", [])
        what = "the title of" if a.get("on") == "title" else "the one-line summary (written by a model) of"
        where = (f"They are reading at the {name} level of a zoomable reader and selected text in {what} section {sec_name}. "
                 "Answer from the authors' text, given in full above: the section's paragraphs are summed up below.")
        take = plain(chunk["lad"]["take"], atoms) if chunk and chunk.get("lad") else ""
        body = (f"The section's summary: {take}\n\nThe section, paragraph by paragraph (each paragraph's point):\n"
                + "\n".join(f"[{tag(uid)}] {line(uid)}" for uid in sec_units[:40] if uid in units))
    talk = _talk(earlier)
    selected = f'The selected text:\n"{quote}"\n\n' if quote else ""
    said, _ = _moment(doc, a, tag, moment)
    text = f"""Paper: {doc['meta']['title']}

{FULL_HEAD}

{paper}

A reader of this paper {"asked about it" if whole else "selected some text and asked about it"}.

The paper, one line per section:
{outline}

{where}

{selected}{body}{said}

{talk}The question:
{question}

{_rules(whole, ui, lang, tools, guide)}

Paragraphs you may cite:
Any paragraph number in the paper above.
"""
    return kinds.adapt(text, doc["meta"]), {v: k for k, v in order.items()}, {"map": False, "given": set(units), "secs": []}


MOMENT_BEFORE, MOMENT_AFTER = 90, 30   # what was said around a moment of a video: from a minute and a half before it


def _moment(doc, a, tag, moment):
    """A question asked about a moment of a video (the note's anchor "at", its seconds; video.js): what was said around
    it, each paragraph with when it begins, and whether a frame of the video then is attached (moment: {"times":
    {paragraph id: start}, "frame": True}). Returns the prompt's words for it ("" for any other question) and the
    paragraphs given."""
    if not moment or not is_moment(a.get("at")):
        return "", []
    from .youtube import clock
    at, units = float(a["at"]), doc["units"]
    near = sorted((t, uid) for uid, t in (moment.get("times") or {}).items()
                  if uid in units and at - MOMENT_BEFORE <= t <= at + MOMENT_AFTER)
    lines = "\n".join(f"[{tag(uid)}] ({clock(t)}) {plain(units[uid]['toks'], doc['atoms'])}" for t, uid in near)
    frame = bool(moment.get("frame"))
    text = (f"\n\nThey paused the video at {clock(at)} and asked about that moment"
            + f". What was being said around then, paragraph by paragraph with when each begins (the last to begin before "
            f"{clock(at)} was being said at that moment):\n{lines or '(nothing)'}\n\nWords like now, here, this, he or she in the "
            "question mean that moment." + (" If an image is attached, it shows the video frame at that moment. Describe only "
                                            "what is visible in the image." if frame else ""))
    return text, [uid for _, uid in near]


def _chunk_of(doc, a):
    if a.get("on") == "paper":
        return None
    sec_id = (doc["units"].get(a.get("unit")) or {}).get("chunk") or a.get("section")
    return next((c for c in doc["chunks"] if c["id"] == sec_id), None)


def _quote(a):
    """What they selected: on a written line (Key, Takeaway), its words as the model wrote them; else the passage."""
    return (a.get("shown") or {}).get("exact") or (a.get("quote") or {}).get("exact", "")


def _where_unit(a, name, whose, sec_name):
    where = (f"They are reading at the {name} level of a zoomable reader, which shows {whose}, and selected text in a "
             f"paragraph of section {sec_name}.")
    if a.get("eq"):   # an equation set apart (reader.js eqEls): the selection is the formula, beside its paragraph
        where = (f"They are reading at the {name} level of a zoomable reader, which shows {whose}, and selected an "
                 f"equation set apart from the text in section {sec_name}, next to the paragraph below. The "
                 "selected text is that equation, in LaTeX.")
    elif a.get("level", 4) <= 2:
        where += (" The selection is the model's wording, not the authors': answer from the authors' text below, "
                  "and say so if that text does not bear the summary out.")
    return where


def _talk(earlier):
    return ("Earlier in this conversation:\n" + "".join(f"Q: {t['q']}\nA: {t['a']}\n\n" for t in earlier)) if earlier else ""


# a question asked with "Guide me" on (reader.js composer): the reader is led to the answer, a step at a time, as a tutor
# leads, rather than given it; an answer handed over is learned less than one found (a model that answers outright helps
# practice and harms the exam after it: Bastani et al., PNAS 2025). The answer comes once they have tried twice or ask.
GUIDE = """Guide the reader to the answer rather than giving it, as a good tutor does. Unless the conversation above shows
they have tried at least twice already, or they ask for the answer outright, do not state the answer. Instead, in at most
70 words: if they offered an answer, say in a line what is right in it and what is not yet; then ask one short question that
takes them one step closer, and point them to the paragraph to read, by its number, like [[12]]. Never ask more than one
question at a time. Once they have tried twice, or ask for the answer, give it plainly in at most 120 words, citing as below,
and say what their tries got right."""
ALSO = """Also give: the answer in one sentence of at most 20 words, with no numbers (takeaway); and two short questions a reader of
this paper might ask next (next): answerable from the paper, different from what has been asked, at most 15 words each, in the
language of the question."""
GUIDE_ALSO = """Also give: the step you ask them to take, or the answer once you give it, in one sentence of at most 20 words, with
no numbers (takeaway); and two short replies the reader might give next (next), at most 12 words each, in the language
of the question."""


def _rules(whole, ui, lang, tools, guide=False):
    how = GUIDE if guide else ("Conclusion first, then\nthe grounds. Be precise about what the paper says, and say so when it does "
                               f"not say it. At most {200 if whole else 120} words;")
    return f"""Answer in the language the question is written in (when that is unclear, in {langs.name(ui or lang)}). {how}
Markdown is fine, math as $...$.{TOOLS if tools else ""}

Cite as you write: right after each statement drawn from the paper, put the number of the paragraph that bears it out most
directly in double brackets, like [[12]], or two, [[12]][[30]], when one is not enough. Every statement from the paper carries
a number, and only numbers listed here are used. A sentence that is your own inference or general knowledge rather than the paper's ends with [[?]].

{GUIDE_ALSO if guide else ALSO}"""


NEED_RULE = f"""
What you have of the paper: its map, every paragraph's point, and the authors' own words of the paragraphs given above.
Answer from the authors' words. When they are not enough, because the answer rests on paragraphs you see only as their
points in the map, list those paragraphs' numbers in need, like "12", or a whole section as "§4", at most {OPEN_MOST}, and
answer as well as you can meanwhile: you will be given their words and asked again. When what is above is enough, need is
an empty list."""


def _map_prompt(doc, note, question, lang, earlier, ui, tools, order, guide=False, moment=None):
    """A paper longer than FULL_TOKENS (or than the model takes): _prompt."""
    tag = lambda uid: order[uid]  # noqa: E731
    a = note["anchor"]
    units, atoms, chunks = doc["units"], doc["atoms"], doc["chunks"]
    unit = units.get(a.get("unit"))
    whole = a.get("on") == "paper"
    chunk = _chunk_of(doc, a)
    secs = [c["id"] if c else None for c, _ in _sections(doc)]
    k = secs.index(chunk["id"]) + 1 if chunk and chunk["id"] in secs else None
    sec_name = (f"{(chunk or {}).get('num') or ''} {(chunk or {}).get('title') or ''}".strip() + (f" (§{k} in the map)" if k else "")).strip()
    name, whose = LEVELS.get(a.get("level", 4), LEVELS[4])
    quote = _quote(a)
    words = lambda uid: f"[{tag(uid)}] {plain(units[uid]['toks'], atoms)}"  # noqa: E731
    opening = [uid for c in chunks if c["id"] == "abstract" for uid in c["units"] if uid in units]   # (given in its words, as read)
    abstract = " ".join(plain(units[uid]["toks"], atoms) for uid in opening)
    if whole:
        where = (f"They are reading at the {name} level of a zoomable reader and asked about the paper as a whole. Answer "
                 "from the authors' text: the map above gives every paragraph's point; passages in the authors' words follow.")
        body, own = "", []
    elif unit:
        where = _where_unit(a, name, whose, sec_name)
        body = f"The paragraph, in the authors' words:\n{words(a['unit'])}"
        if (unit.get("tr") or {}).get(lang):
            body += f"\n\n(The same paragraph in {langs.name(lang)}, as the reader sees it:)\n{_text(unit, atoms, lang)}"
        flat = list(order)
        at = flat.index(a["unit"]) if a["unit"] in order else 0
        around = [u for u in flat[max(0, at - NEAR): at + NEAR + 1] if u != a["unit"]]
        if around:
            body += "\n\nThe paragraphs around it, in the authors' words:\n" + "\n".join(words(u) for u in around)
        own = [a["unit"], *around]
    else:
        what = "the title of" if a.get("on") == "title" else "the one-line summary (written by a model) of"
        where = (f"They are reading at the {name} level of a zoomable reader and selected text in {what} section {sec_name}. "
                 "Answer from the authors' text: the section's paragraphs follow in their words"
                 + (", those the question needs most where the section is long." if chunk else "."))
        sec_units = [u for u in (chunk or {}).get("units", []) if u in units]
        own = _fit(doc, sec_units, SECTION_TOKENS, f"{question} {quote}", lang)
        body = "The section's paragraphs, in the authors' words:\n" + "\n".join(words(u) for u in own) if own else ""
    found = retrieve(doc, f"{question} {quote}", lang, skip=set(own) | set(opening), k=8 if whole else 5)
    passages = "\n\n".join(f"[{tag(uid)}] {plain(units[uid]['toks'], atoms)[:900]}" for uid in found)
    cited = [c for t in list(earlier)[-1:] for c in t.get("cites") or [] if c in units and c not in own and c not in found][:4]
    before = ("Paragraphs the earlier answers cited, in the authors' words:\n" + "\n".join(words(u) for u in cited) + "\n\n") if cited else ""
    selected = f'The selected text:\n"{quote}"\n\n' if quote else ""
    said, then = _moment(doc, a, tag, moment)
    text = f"""Paper: {doc['meta']['title']}
Abstract: {abstract}

{MAP_HEAD}

{_map(doc, tag)}

A reader of this paper {"asked about it" if whole else "selected some text and asked about it"}.

{where}

{selected}{body}{said}

Passages from elsewhere in the paper that share words with the question:
{passages or "(none)"}

{before}{_talk(earlier)}The question:
{question}

{_rules(whole, ui, lang, tools, guide)}
{NEED_RULE}

Paragraphs you may cite:
Any paragraph number in the paper's map above.
"""
    given = set(own) | set(found) | set(cited) | set(opening) | set(then)
    return kinds.adapt(text, doc["meta"]), {v: k for k, v in order.items()}, {"map": True, "given": given, "secs": secs}


def wanted(out, nums, doc, given, secs):
    """What a first answer from the map needs in the authors' words: the paragraphs and sections it asked for (need),
    and the paragraphs it cites that it had only as their points. ([], []) when it had what it needed."""
    units, paras, sections = doc["units"], [], []
    for x in out.get("need") or []:
        x = str(x).strip().strip("[]").strip()
        if x.startswith("§") and x[1:].strip().isdigit():
            k = int(x[1:].strip())
            if 1 <= k <= len(secs) and k not in sections:
                sections.append(k)
        elif (uid := nums.get(x.lstrip("#")) or (x if x in units else None)) and uid not in paras:
            paras.append(uid)
    for m in CITE.finditer(out.get("answer") or ""):
        for x in re.split(r"[,;，；]\s*", m.group(1)):
            uid = nums.get(x.strip().lstrip("#"))
            if uid and uid not in paras:
                paras.append(uid)
    paras = [u for u in paras if u not in given][:OPEN_MOST]
    return paras, sections[:OPEN_MOST]


def open_more(doc, paras, sections, nums, given, query, lang):
    """The paragraphs a second call is given in the authors' words, under their sections, in reading order: those asked
    for (and cited unread), the sections asked for (the paragraphs the question needs most, where one is long), then
    the paragraphs either side of those asked for, while they fit in OPEN_TOKENS. None when there is nothing new."""
    units, atoms = doc["units"], doc["atoms"]
    tag = {v: k for k, v in nums.items()}
    secs = _sections(doc)
    size = lambda u: _rough_tokens(plain(units[u]["toks"], atoms))  # noqa: E731
    chosen, left = [], OPEN_TOKENS
    for u in paras:
        if u not in given and u not in chosen and size(u) <= left:
            chosen.append(u)
            left -= size(u)
    for k in sections:
        rest = [u for u in secs[k - 1][1] if u not in given and u not in chosen]
        got = _fit(doc, rest, left, query, lang)
        chosen += got
        left -= sum(size(u) for u in got)
    flat = [u for _, us in secs for u in us]
    for u in list(paras):
        i = flat.index(u) if u in flat else -1
        for v in (flat[i - 1] if i > 0 else None, flat[i + 1] if 0 <= i < len(flat) - 1 else None):
            if v and v not in given and v not in chosen and size(v) <= left:
                chosen.append(v)
                left -= size(v)
    if not chosen:
        return None
    keep, out = set(chosen), []
    for k, (c, us) in enumerate(secs, 1):
        here = [u for u in us if u in keep]
        if here:
            title = f"{c.get('num') or ''} {c.get('title') or ''}".strip() if c else ""
            out.append(f"## §{k} {title}".rstrip() + "\n" + "\n".join(f"[{tag[u]}] {plain(units[u]['toks'], atoms)}" for u in here))
    return ("\n\nThe paragraphs asked for, in the authors' words:\n\n" + "\n\n".join(out) +
            "\n\nNow answer the question from these and the paragraphs above, as asked before; need is not asked for again.\n")


def _ids_out(answer, cites, doc):
    """A paragraph id the model wrote into its answer anyway ([S2.p1.3]) is not for a reader: it joins the cites, and
    the text says the section instead (§2)."""
    units, cites = doc["units"], list(cites)
    num = {c["id"]: c.get("num") for c in doc["chunks"]}

    def swap(m):
        ids = [i.strip() for i in re.split(r"[,;]\s*", next(g for g in m.groups() if g))]
        if not all(i in units for i in ids):
            return m.group(0)
        cites.extend(i for i in ids if i not in cites)
        secs = sorted({f"§{num[units[i].get('chunk')]}" for i in ids if num.get(units[i].get("chunk"))})
        return f" ({', '.join(secs)})" if secs else ""
    ids = r"([A-Za-z]+[\w.~-]*\.p[\w.~-]*(?:[,;]\s*[A-Za-z]+[\w.~-]*\.p[\w.~-]*)*)"
    answer = re.sub(rf"\s*(?:\(\[{ids}\]\)|\[{ids}\]|\({ids}\))", swap, answer)
    return answer.strip(), cites


CITE = re.compile(r"\[\[\s*([^\[\]]+?)\s*\]\]")


def _cited(answer, nums, units):
    """The answer's inline citations as paragraph ids: [[12]] -> [[S3.p2.1]]. [[?]] (the model's own inference) stays;
    a number that names no paragraph becomes [[!12]], which the reader shows as a citation that went wrong rather than
    dropping it. Returns the answer and the paragraphs it cites, in order."""
    cites = []

    def one(x):
        x = x.strip().lstrip("#")
        if x == "?":
            return "[[?]]"
        uid = nums.get(x) or (x if x in units else None)
        if not uid:
            return f"[[!{x}]]"
        if uid not in cites:
            cites.append(uid)
        return f"[[{uid}]]"
    answer = CITE.sub(lambda m: "".join(one(x) for x in re.split(r"[,;，；]\s*", m.group(1)) if x.strip()), answer)
    return answer, cites


def ask(pid, nid, question, spec, timeout=300, ui=None, req=None, context="auto", limit=None, guide=False):
    """Answer a question in note nid's conversation with the model, add the turn to the note, and return the note.
    context, limit: how much of the text it is asked with (CONTEXTS; limit, auto's FULL_TOKENS of the reader's own).
    Stopped meanwhile (stop, by req): Stopped, and the note as it is. guide: led to the answer (GUIDE), the turn says so."""
    doc = store.assemble(pid)
    with _LOCK:
        note = next((n for n in read(pid)["notes"] if n["id"] == nid), None)
    if not note:
        raise ValueError("no such note")
    done = [t for t in turns(note) if t.get("a")]   # answered turns (a pending or failed one is being asked again)
    lang = next((t.get("lang") for t in turns(note) if t.get("lang")), None) or note["anchor"].get("lang") or doc["meta"]["lang"]
    tools = isinstance(spec, dict) and bool(spec.get("tools"))   # (looked up on the web by the agent: the time that takes)
    timeout = max(timeout, 900) if tools else timeout
    ui = ui if ui in langs.LANGS else None
    context = context if context in CONTEXTS else "auto"
    plan = {"map": False}   # (what the prompt was: prompt fills it)
    moment, images = _moment_of(pid, doc, note, spec)
    text, nums = prompt(doc, note, question, lang, done[-6:], ui, tools, context=context, limit=limit, info=plan, guide=guide, moment=moment)
    seen = {}
    def call(text, schema):
        rec = llm.call(text, schema, spec, store.pdir(pid) / "llm-cache", timeout=timeout, system=kinds.adapt(SYSTEM_ASK, doc["meta"]),
                       **({"images": images} if images else {}))
        seen["saw"] = bool(images) and rec[0].get("saw", True)
        return rec
    try:
        rec, _ = call(text, ASK_MAP_SCHEMA if plan.get("map") else ASK_SCHEMA)
    except RuntimeError as e:   # the paper in full, more than this model takes: asked again as a long paper is
        if plan.get("map") or not TOO_LONG.search(str(e)):
            raise
        text, nums = prompt(doc, note, question, lang, done[-6:], ui, tools, full=False, info=plan, guide=guide, moment=moment)
        rec, _ = call(text, ASK_MAP_SCHEMA)
    out = rec["out"]
    if plan.get("map"):   # answered from the map: once more with the paragraphs it asked for, or cited unread, in their words
        paras, secs = wanted(out, nums, doc, plan["given"], plan["secs"])
        more = (paras or secs) and open_more(doc, paras, secs, nums, plan["given"], f"{question} {_quote(note['anchor'])}", lang)
        if more:
            with _STOP_LOCK:   # (stopped meanwhile: no second call)
                if req and req in _STOPPED:
                    _STOPPED.discard(req)
                    raise Stopped(req)
            rec, _ = call(text + kinds.adapt(more, doc["meta"]), ASK_SCHEMA)
            out = rec["out"]
    answer, cites = _cited(out["answer"], nums, doc["units"])
    held = []   # the citations kept aside while an id written out in full (not as a citation) becomes its section
    bare = CITE.sub(lambda m: held.append(m.group(0)) or f"\ue000{len(held) - 1}\ue001", answer)
    bare, more = _ids_out(bare, [], doc)
    answer = re.sub("\ue000(\\d+)\ue001", lambda m: held[int(m.group(1))], bare)
    cites += [c for c in more if c not in cites]
    nxt = [re.sub(r"\s+", " ", CITE.sub("", q)).strip() for q in (out.get("next") or []) if isinstance(q, str)]
    return _settle(pid, nid, {"q": question, "a": answer, "takeaway": CITE.sub("", out["takeaway"]).strip(),
                              "cites": cites, "next": [q for q in nxt if q][:2],
                              "model": spec["id"], "lang": lang, "at": now(), **({"tools": True} if tools else {}),
                              **({"guide": True} if guide else {}), **({"saw": True} if seen.get("saw") else {})}, req)


FRAME = re.compile(r"frames/n-[a-z0-9]{1,24}\.(?:jpg|png)")


def is_moment(at):
    return type(at) in (int, float) and 0 <= at < math.inf


def frame_path(pid, rel):
    """A note's frame (its anchor's "frame": frames/<note id>.jpg, in its document's folder), or None."""
    if not isinstance(rel, str) or not FRAME.fullmatch(rel):
        return None
    f = store.pdir(pid) / rel
    return f if f.is_file() else None


def note_frame(pid, rel):
    """Serve only frames still referenced by a saved note."""
    f = frame_path(pid, rel)
    if f and _has_frame(rel, read(pid)["notes"]):
        return f
    return None


def _has_frame(rel, notes):
    return any(n["anchor"].get("frame") == rel for n in notes)


def _remove_unused_frame(pid, rel, notes):
    f = frame_path(pid, rel)
    if f and not _has_frame(rel, notes):
        f.unlink(missing_ok=True)


def _moment_of(pid, doc, note, spec):
    """For a question on a moment of a video: what the prompt says of it (_moment), and its frame, for a model that sees
    pictures (llm.sees). (None, []) for any other question."""
    a = note.get("anchor") or {}
    if not is_moment(a.get("at")):
        return None, []
    from . import youtube
    v = youtube.reader_data(pid, doc) or {}
    f = frame_path(pid, a.get("frame"))
    images = [f] if f and llm.sees(spec) else []
    return {"times": v.get("times") or {}, "frame": bool(images)}, images


def save_frame(pid, nid, data):
    """A note's frame, as the reader's app took it (video.js): JPEG or PNG bytes, kept as frames/<note id>.jpg (.png).
    Returns its path as the note's anchor names it."""
    if not re.fullmatch(r"n-[a-z0-9]{1,24}", nid or ""):
        raise ValueError("bad note")
    if not data or len(data) > 4 * 2**20:
        raise ValueError("bad frame")
    ext = "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "jpg" if data[:3] == b"\xff\xd8\xff" else None
    if not ext:
        raise ValueError("bad frame")
    rel = f"frames/{nid}.{ext}"
    f = store.pdir(pid) / rel
    f.parent.mkdir(exist_ok=True)
    if not f.exists():
        atomic.write_bytes(f, data, mode=0o600)
    return rel


def _spent(f):
    """A question's stop forgotten once it is over, answered or failed (a stop of one whose model call failed stayed)."""
    @functools.wraps(f)
    def run(*a, **k):
        try:
            return f(*a, **k)
        finally:
            req = inspect.signature(f).bind(*a, **k).arguments.get("req")
            if req:
                with _STOP_LOCK:
                    _STOPPED.discard(req)
    return run


ask = _spent(ask)


def _settle(pid, nid, turn, req):
    """An answer come back, put in its note as the note is now, not as it was when asked (minutes before: edited
    since, or another question answered in it): its answered turns, then this one. The note deleted meanwhile is not
    made again, and a question stopped is not kept: Stopped."""
    with _STOP_LOCK:   # (a stop and the answer crossing: the one second knows of the other)
        if req and req in _STOPPED:
            _STOPPED.discard(req)
            raise Stopped(req)
        with _LOCK:
            note = next((n for n in read(pid)["notes"] if n["id"] == nid), None)
            if not note:
                raise Stopped(req)
            note["thread"] = [t for t in turns(note) if t.get("a")] + [turn]
            note.pop("ask", None)
            note["kind"] = "ask"
            put(pid, note)
    return note


# ── after the text changed (a Markdown document replaced by its edited text, local.replace_text) ───────

def reanchor(pid, old, new):
    """Every note found again in the new text (new, parsed) of a paper whose old text was old. A paragraph still there,
    word for word, keeps its notes as they were (only its id may be another: one read before ids were made from words).
    A note on an edited or moved paragraph is found by its quote: its words where the words around them fit best, else
    what now stands between the words that were around them. A note whose passage is gone is kept, marked "lost" with
    where it was: on the edited paragraph it was on if that is still there, else on its section's title, so that the
    reader lists and shows it; the next replace looks for it again. A conversation's citations follow the paragraphs."""
    with _LOCK:
        if not _file(pid).exists():
            return None
        data = read(pid)
        moves = Moves(old, new, store.text_lang(pid))
        data["notes"] = [moves.note(n) for n in data["notes"]]
        data["paper"] = {**data.get("paper", {}), "title": new["meta"].get("title", "")}
        _write(pid, data)
    return data


def _order(doc):
    first = [uid for c in doc["chunks"] for uid in c["units"] if uid in doc["units"]]
    return first + [uid for uid in doc["units"] if uid not in set(first)]


def _piece(tk, atoms):
    """A token as the reader quotes it (reader.js, tokPlain): a formula as $LaTeX$, another atom as its text."""
    if "a" in tk:
        at = atoms.get(tk["a"], {})
        return f"${at.get('alt', '')}$" if at.get("kind") == "math" else (at.get("text") or "")
    return f"${tk['x']}$" if "x" in tk else tk.get("t", "")


def _quoted(toks, atoms, a, b, after=False, before=False):
    """Tokens a..b as the reader quotes them (reader.js, toksText), with their spaces."""
    s = ""
    for i in range(a, b + 1):
        s += _piece(toks[i], atoms) + (" " if toks[i].get("s") and (i < b or after) else "")
    return (" " if before and 0 < a <= len(toks) and toks[a - 1].get("s") else "") + s


def _spans(toks, atoms):
    """A unit's text as the reader quotes it, and where each token lies in it."""
    s, spans = "", []
    for i, tk in enumerate(toks):
        piece = _piece(tk, atoms)
        spans.append((len(s), len(s) + len(piece)))
        s += piece + (" " if tk.get("s") and i < len(toks) - 1 else "")
    return s, spans


def _at(doc, uid, start, end):
    """The anchor of characters [start, end) of a unit's text, as the reader makes one: tokens, sentences, quote."""
    u, A = doc["units"][uid], doc["atoms"]
    toks = u["toks"]
    inside = [i for i, (a, b) in enumerate(_spans(toks, A)[1]) if b > start and a < end]
    if not inside:
        return None
    t0, t1 = inside[0], inside[-1]
    return {"unit": uid, "section": u.get("chunk"), "tokens": [t0, t1],
            "sents": [k for k, (a, b) in enumerate(u["sents"]) if b > t0 and a <= t1],
            "quote": {"exact": _quoted(toks, A, t0, t1), "prefix": _quoted(toks, A, max(0, t0 - 12), t0 - 1, after=True)[-40:],
                      "suffix": _quoted(toks, A, t1 + 1, min(len(toks) - 1, t1 + 12), before=True)[:40]}}


def _sentences(doc, uid, sents):
    """The quote of a unit's sentences (first to last) in the text's own words: what a note made in a translation is
    found again by, since its tokens and its quote are the translation's, which is made again."""
    u = doc["units"].get(uid)
    if not u or not sents or max(sents) >= len(u["sents"]):
        return None
    spans = _spans(u["toks"], doc["atoms"])[1]
    got = _at(doc, uid, spans[u["sents"][min(sents)][0]][0], spans[u["sents"][max(sents)][1] - 1][1])
    return got and got["quote"]


def _common(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


EDGE = 20   # what a passage at the start (or end) of its paragraph scores there, when it was at the start before too
FIT = 8     # of several places with the same words, the words around one must fit this far to be chosen (a word or two)


class Moves:
    """Where the old text's paragraphs are in the new one, found by aligning the two in reading order: the paragraphs
    still there word for word (same: a paragraph that repeats another is told apart by its place among the rest), the
    ones edited (near: the most alike, at least half, of the new ones in their place), and where each one is or was among
    the new paragraphs (at)."""

    def __init__(self, old, new, base="en"):
        self.old, self.new, self.base = old, new, base   # (base: the language of the text's own words, a note made on them)
        a, self.order = _order(old), _order(new)
        ta = [plain(old["units"][u]["toks"], old["atoms"]) for u in a]
        tb = [plain(new["units"][u]["toks"], new["atoms"]) for u in self.order]
        self.texts = {uid: _spans(new["units"][uid]["toks"], new["atoms"])[0] for uid in self.order}
        self.same, self.near, self.at = {}, {}, {}
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
            for i in range(i1, i2):
                self.at[a[i]] = j1 + (i - i1 if op == "equal" else 0)
                if op == "equal":
                    self.same[a[i]] = self.order[j1 + i - i1]
            if op != "replace":
                continue
            free = set(range(j1, j2))
            for i in range(i1, i2):
                best, score = None, 0.5
                for j in sorted(free, key=lambda j: abs(j - j1 - (i - i1)))[:12]:   # (the nearest: a long rewrite stays quick)
                    m = difflib.SequenceMatcher(None, ta[i], tb[j], autojunk=False)
                    if m.real_quick_ratio() > score and m.quick_ratio() > score and m.ratio() > score:
                        best, score = j, m.ratio()
                if best is not None:
                    self.near[a[i]] = self.order[best]
                    free.discard(best)

    def chunk(self, uid):
        return self.new["units"][uid].get("chunk")

    def note(self, n):
        a = dict(n.get("anchor") or {})
        n = {**n, "anchor": a}
        self.recite(n)
        if a.get("on") == "paper":
            return n
        lost = a.get("lost")
        was = lost or a   # where its passage was: the note's anchor, or (lost before) where it was when it was lost
        if not was.get("unit"):   # a section's summary or title
            olds = next((c["units"] for c in self.old["chunks"] if c["id"] == a.get("section")), [])
            a["section"] = self.section(a.get("section"), olds)
            return n
        uid = was["unit"]
        if not lost and uid in self.same:
            a.update(unit=self.same[uid], section=self.chunk(self.same[uid]))
            return n
        got = self.passage(a, lost)
        if got:
            a.pop("lost", None)
            a.pop("on", None)
            a.update(got)
            return n
        if not lost:
            lost = {"unit": uid, "section": a.get("section"), "tokens": a.get("tokens"), "sents": a.get("sents"), "since": now()}
            if a.get("lang", self.base) != self.base:   # (its quote is the translation's: the text's own words, to look for next time)
                lost["quote"] = _sentences(self.old, uid, a.get("sents"))
        here = a.get("unit") and (self.same.get(a["unit"]) or self.near.get(a["unit"]))   # its paragraph, edited, still there
        if here:
            a.pop("on", None)
            a.update(unit=here, section=self.chunk(here), tokens=None, sents=None, lost=lost)
        else:
            a.update(unit=None, section=self.section(a.get("section"), [uid]), on="title", tokens=None, sents=None, lost=lost)
        return n

    def passage(self, a, lost=None):
        """A note's passage in the new text, as anchor fields, or None (lost: where it was when it was lost before).
        Words the model wrote (no tokens) are not in the text: such a note goes with its paragraph, edited."""
        was = lost or a
        near, at = self.near.get(was["unit"]), self.at.get(was["unit"])
        if was.get("tokens") is None:
            return {"unit": near, "section": self.chunk(near), "tokens": None, "sents": None} if near else None
        en = a.get("lang", self.base) == self.base   # (on the text's own words)
        q = (a.get("quote") or {}) if en else ((lost or {}).get("quote") or _sentences(self.old, was["unit"], was.get("sents")))
        hit = q and self.found(q, near, at)
        got = hit and _at(self.new, *hit)
        if not got or en:
            return got
        return {"unit": got["unit"], "section": got["section"], "tokens": None, "sents": got["sents"]}

    def found(self, quote, near=None, at=None):
        """Where a quoted passage is in the new text: (unit, start, end) of its words, or None. Each place its exact words
        are is scored by how much of the words before and after it fits (the paragraph it was on, edited, wins a tie,
        then the place nearest its old one); one place alone is taken, but of several, one whose surroundings do not
        fit is not guessed at. With the words themselves edited: what stands between the old words before and after
        them, where those fit in one place only (or in the paragraph it was on)."""
        exact, pre, suf = quote.get("exact") or "", quote.get("prefix") or "", quote.get("suffix") or ""
        if not exact.strip():
            return None
        hits = []
        for k, uid in enumerate(self.order):
            text = self.texts[uid]
            i = text.find(exact)
            while i >= 0:
                j = i + len(exact)
                fit = ((_common(text[:i][::-1], pre[::-1]) if pre else EDGE * (i == 0))
                       + (_common(text[j:], suf) if suf else EDGE * (j == len(text))))
                hits.append((fit, uid == near, -abs(k - at) if at is not None else 0, uid, i, j))
                i = text.find(exact, i + 1)
        if hits:
            top = max(hits, key=lambda h: h[:3])
            return top[3:] if len(hits) == 1 or top[0] >= FIT or top[1] else None
        if len(pre) + len(suf) < 12:   # too little around it to tell where it was
            return None
        gaps = []
        for uid in self.order:
            text = self.texts[uid]
            for s in ([m.end() for m in re.finditer(re.escape(pre), text)] if pre else [0]):
                e = text.find(suf, s) if suf else len(text)
                gap = text[s:e] if e >= 0 else ""
                if gap.strip() and len(gap) <= 2 * len(exact) + 40:
                    gaps.append((uid, s + len(gap) - len(gap.lstrip()), e - len(gap) + len(gap.rstrip())))
        mine = [g for g in gaps if g[0] == near]
        return mine[0] if mine else gaps[0] if len(gaps) == 1 else None

    def section(self, sid, units):
        """Where a note goes in the new text when it has no paragraph: its section, if that is still there; else the one
        most of the given paragraphs are in now; else the one before the place they were; else the first."""
        new = self.new
        if any(c["id"] == sid for c in new["chunks"]):
            return sid
        now_in = [self.chunk(m) for u in units if (m := self.same.get(u) or self.near.get(u)) and self.chunk(m)]
        if now_in:
            return Counter(now_in).most_common(1)[0][0]
        places = [self.at[u] for u in units if u in self.at]
        if self.order and places:
            return self.chunk(self.order[max(0, min(min(places), len(self.order)) - 1)])
        return next((c["id"] for c in new["chunks"] if c["units"]), new["chunks"][0]["id"] if new["chunks"] else None)

    def recite(self, n):
        """A conversation's citations, following the paragraphs they name."""
        moved = {**self.near, **self.same}
        for t in turns(n):
            if t.get("cites"):
                t["cites"] = list(dict.fromkeys(moved.get(c, c) for c in t["cites"]))
            if t.get("a"):
                t["a"] = CITE.sub(lambda m: f"[[{moved.get(m.group(1), m.group(1))}]]", t["a"])
