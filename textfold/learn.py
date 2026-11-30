"""Learning from a folded text, not only reading it: recall, explaining back, and review spaced over days.

The fold is already a set of questions and their answers. A section's title is the cue for its takeaway; a paragraph's
topic is the cue for its takeaway, the takeaway for its reason (Key), and every written line rests on the author's
sentences (Brief), which check it. So the reader can be asked before a model is: what will this section argue
(predict, before it is read), what did this paragraph establish (recall, after). They grade themselves, and the grade
schedules the next time they are asked (FSRS-4.5, below).

Explaining back is the one step that needs a model, and a small one: the reader writes (or says) what a section argues,
and the model compares it with that section's own lines, paragraph by paragraph, never with the whole text: what they
got, what they missed, what they got wrong, each with the paragraphs it rests on. What they missed or got wrong comes
back as cards, asked again on a schedule like the rest.

Kept apart from the notes (papers/<id>/learn.json, format "textfold/learn", version 1), which other programs read
(docs/notes-format.md: Obsidian's TextFold Bridge, TextFold to Zotero): the notes file stays as it was.

  {"format": "textfold/learn", "version": 1, "paper": {"id", "title"},
   "cards": [{"id": "c-…", "kind": "recall" | "predict" | "gap" | "note",
              "target": {"unit": <paragraph id> | null, "section": <section id> | null}, "note": <note id> (kind note),
              "lang", "front", "back",            (as the card read when it was made: shown when its place is gone)
              "created", "updated",
              "srs": {"state": "new" | "learning" | "review" | "relearning", "due", "s", "d", "reps", "lapses", "last"},
              "log": [{"at", "g"}]}],          (g: 1 missed it, 2 partly, 3 got it, 4 easy; the last 50)
   "explains": [{"id": "x-…", "section": <section id> | null (the whole text), "lang", "text", "at", "model",
                 "verdict", "got": [{"point", "cites"}], "missed": [{"point", "question", "cites"}],
                 "wrong": [{"said", "correct", "question", "cites"}], "cards": [<card ids>]}]}
"""
import json
import math
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone

from . import fold, kinds, langs, llm, notes, store

FORMAT, VERSION = "textfold/learn", 1
KINDS = ("recall", "predict", "gap", "note")
_LOCK = threading.Lock()
LOG = 50   # grades kept per card


def _file(pid):
    return store.pdir(pid) / "learn.json"


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s):
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def read(pid):
    f = _file(pid)
    if f.exists():
        data = json.loads(store.read_text(f))
        data.setdefault("cards", [])
        data.setdefault("explains", [])
        return data
    meta = json.loads(store.read_text(store.pdir(pid) / "meta.json"))
    return {"format": FORMAT, "version": VERSION, "paper": {"id": pid, "title": meta.get("title", "")}, "cards": [], "explains": []}


def _write(pid, data):
    f = _file(pid)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


# ── the schedule: FSRS-4.5 with its default parameters ───────────────────────────────────────────────────
# (Jarrett Ye's Free Spaced Repetition Scheduler, as Anki has it since 23.10: a card's stability S is the days after
# which it is recalled nine times in ten, its difficulty D from 1 to 10. Each grade moves both; the next review is when
# recall is expected to have fallen to RETAIN. A card missed is asked again within the session, ten minutes on.)

W = (0.4872, 1.4003, 3.7145, 13.8206, 5.1618, 1.2298, 0.8975, 0.031, 1.6474, 0.1367, 1.0461, 2.1072, 0.0793, 0.3246,
     1.587, 0.2272, 2.8755)
DECAY = -0.5
FACTOR = 0.9 ** (1 / DECAY) - 1   # 19/81: so that recall after S days is 0.9
RETAIN = 0.9
AGAIN = timedelta(minutes=10)
MAX_DAYS = 36500


def _clamp_d(d):
    return min(10.0, max(1.0, d))


def recall_after(days, s):
    """The chance of recall `days` after the last review of a card of stability s."""
    return (1 + FACTOR * max(0.0, days) / s) ** DECAY


def interval(s, retain=RETAIN):
    """The days until recall is expected to fall to `retain`: at 0.9, the stability itself."""
    return min(MAX_DAYS, max(1, round(s / FACTOR * (retain ** (1 / DECAY) - 1))))


def _init_d(g):
    return _clamp_d(W[4] - (g - 3) * W[5])


def schedule(srs, g, at=None):
    """The card's schedule after grade g (1 missed it, 2 partly, 3 got it, 4 easy), given at `at` (now)."""
    if g not in (1, 2, 3, 4):
        raise ValueError("a grade is 1, 2, 3 or 4")
    at = at or now()
    srs = dict(srs or {})
    state, last = srs.get("state") or "new", parse(srs.get("last"))
    if state == "new" or not srs.get("s"):
        s, d = W[g - 1], _init_d(g)
    else:
        s, d = float(srs["s"]), float(srs.get("d") or _init_d(3))
        days = (at - last).total_seconds() / 86400 if last else 0.0
        if days >= 1 or state == "review":   # (a second look the same day, while learning, does not move stability)
            r = recall_after(days, s)
            if g == 1:
                s = min(s, W[11] * d ** -W[12] * ((s + 1) ** W[13] - 1) * math.exp(W[14] * (1 - r)))
            else:
                s = s * (1 + math.exp(W[8]) * (11 - d) * s ** -W[9] * (math.exp(W[10] * (1 - r)) - 1)
                         * (W[15] if g == 2 else 1) * (W[16] if g == 4 else 1))
        d = _clamp_d(W[7] * _init_d(4) + (1 - W[7]) * (d - W[6] * (g - 3)))
    reps, lapses = int(srs.get("reps") or 0) + 1, int(srs.get("lapses") or 0) + (g == 1 and state == "review")
    if g == 1:
        nxt, state = at + AGAIN, ("relearning" if state in ("review", "relearning") else "learning")
    else:
        nxt, state = at + timedelta(days=interval(s)), "review"
    return {"state": state, "due": iso(nxt), "s": round(s, 4), "d": round(d, 4), "reps": reps, "lapses": lapses, "last": iso(at)}


def fresh():
    return {"state": "new", "due": iso(now()), "s": 0, "d": 0, "reps": 0, "lapses": 0, "last": None}


# ── cards ─────────────────────────────────────────────────────────────────────────────────────────────────

def _target(t):
    t = t if isinstance(t, dict) else {}
    unit, section = t.get("unit"), t.get("section")
    return {"unit": unit if isinstance(unit, str) and unit else None, "section": section if isinstance(section, str) and section else None}


def _same(c, kind, target, note, lang):
    if c["kind"] != kind:
        return False
    if kind == "note":
        return c.get("note") == note
    if kind == "gap":
        return False   # (each gap a card of its own)
    return c.get("target") == target and c.get("lang") == lang


def grade(pid, g, cid=None, kind=None, target=None, note=None, lang=None, front="", back=""):
    """A card graded: the one with id cid, else the card of that kind on that target (or note) in that language, made
    now if there is none. Returns the card."""
    g = int(g)
    with _LOCK:
        data = read(pid)
        card = next((c for c in data["cards"] if c["id"] == cid), None) if cid else None
        if card is None:
            if kind not in KINDS:
                raise ValueError("no such card")
            target = _target(target)
            card = next((c for c in data["cards"] if _same(c, kind, target, note, lang)), None)
            if card is None:
                card = _new(kind, target, note, lang, front, back)
                data["cards"].append(card)
        card["srs"] = schedule(card.get("srs"), g)
        card["log"] = (card.get("log") or [])[-(LOG - 1):] + [{"at": card["srs"]["last"], "g": g}]
        card["updated"] = card["srs"]["last"]
        if front:
            card["front"] = str(front)[:2000]
        if back:
            card["back"] = str(back)[:4000]
        _write(pid, data)
    return card


def _new(kind, target, note=None, lang=None, front="", back=""):
    t = iso(now())
    card = {"id": "c-" + uuid.uuid4().hex[:8], "kind": kind, "target": _target(target), "lang": lang or None,
            "front": str(front or "")[:2000], "back": str(back or "")[:4000], "created": t, "updated": t, "srs": fresh(), "log": []}
    if kind == "note":
        card["note"] = str(note)
    return card


def add(pid, kind, target=None, note=None, lang=None, front="", back=""):
    """A card made without a grade yet (a note the reader wants to review): due at once. The one already there for it,
    if any."""
    if kind not in KINDS:
        raise ValueError("no such card")
    if kind == "note" and not str(note or "").startswith("n-"):
        raise ValueError("a note's card names its note")
    with _LOCK:
        data = read(pid)
        target = _target(target)
        card = next((c for c in data["cards"] if _same(c, kind, target, note, lang)), None)
        if card is None:
            card = _new(kind, target, note, lang, front, back)
            data["cards"].append(card)
            _write(pid, data)
    return card


def delete(pid, cid):
    with _LOCK:
        data = read(pid)
        data["cards"] = [c for c in data["cards"] if c["id"] != cid]
        for x in data["explains"]:
            x["cards"] = [k for k in x.get("cards") or [] if k != cid]
        _write(pid, data)
    return data


# ── a card's two faces, as the text reads now ─────────────────────────────────────────────────────────────

def _index(d):
    units, secs = {}, {}
    for s in d["sections"]:
        secs[s["id"]] = s
        for u in s["units"]:
            units[u["id"]] = (u, s)
    return units, secs


def _where(s):
    return f"§{s['num']} {s['title']}".strip() if s.get("num") else (s.get("title") or "")


def _reason(u):
    """Key without its takeaway: the reason the paragraph gives."""
    key, take = u.get("key") or "", u.get("takeaway") or ""
    return key[len(take):].strip() if take and key.startswith(take) else ("" if key == take else key)


def face(d, card, by_note=None):
    """What a card asks and answers, from the document as it reads now (d: fold.document): {front, back, more, check,
    where, unit, section, gone}. `check` is the author's words that bear the answer out; `more` what the model added (a
    reason, the section's paragraphs)."""
    units, secs = _index(d)
    t = card.get("target") or {}
    k = card["kind"]
    out = {"front": card.get("front") or "", "back": card.get("back") or "", "more": "", "check": [], "where": "",
           "unit": t.get("unit"), "section": t.get("section"), "gone": False, "kind": k}
    if k == "note":
        n = (by_note or {}).get(card.get("note"))
        if not n:
            out["gone"] = True
            return out
        a = n.get("anchor") or {}
        q = a.get("quote") or {}
        out["unit"], out["section"] = a.get("unit"), a.get("section")
        if a.get("unit") in units:
            out["where"] = _where(units[a["unit"]][1])
        elif a.get("section") in secs:
            out["where"] = _where(secs[a["section"]])
        said = [x for x in notes.turns(n) if x.get("a")]
        if n.get("kind") == "ask" and said:
            out["front"], out["back"] = said[0].get("q") or "", said[-1].get("takeaway") or ""
            out["check"] = [q.get("exact")] if q.get("exact") else []
        elif (n.get("text") or "").strip():
            out["front"], out["back"] = n["text"].strip(), (a.get("shown") or {}).get("exact") or q.get("exact") or ""
        else:   # a highlight: its words left out of the sentence around them
            exact = q.get("exact") or ""
            out["front"] = f"…{q.get('prefix') or ''} ____ {q.get('suffix') or ''}…".replace("  ", " ")
            out["back"] = exact
        return out
    if t.get("unit"):
        hit = units.get(t["unit"])
        if not hit:
            out["gone"] = True
            return out
        u, s = hit
        out["where"], out["section"] = _where(s), s["id"]
        if k == "gap":
            out["check"] = u["brief"] or u["sentences"][:2]
            return out
        out["front"] = u.get("topic") or out["front"] or _where(s)
        out["back"], out["more"], out["check"] = u.get("takeaway") or "", _reason(u), u["brief"] or u["sentences"][:2]
        return out
    s = secs.get(t.get("section"))
    if not s:
        if k == "gap" and card.get("front"):   # (on the whole text)
            return out
        out["gone"] = True
        return out
    out["where"] = _where(s)
    if k == "gap":
        out["check"] = [s["takeaway"]] if s.get("takeaway") else []
        return out
    out["front"] = _where(s) + (f" · {s['topic']}" if s.get("topic") else "")
    out["back"] = s.get("takeaway") or ""
    out["more"] = "\n".join(f"- {u['takeaway']}" for u in s["units"] if u.get("takeaway"))[:1500]
    return out


def _doc(pid, lang, cache):
    k = (pid, lang)
    if k not in cache:
        try:
            cache[k] = fold.document(pid, lang if lang in langs.LANGS else None)
        except (OSError, ValueError, KeyError):
            cache[k] = None
    return cache[k]


def due(papers, at=None, limit=200, ahead=False):
    """The cards of the documents listed that are due (at: now), the most overdue first, each with its faces; and how
    many cards there are, how many are due, and how many come due within a day. ahead: every card, the soonest first
    (to review before they are due)."""
    at = at or now()
    rows, total, soon, docs = [], 0, 0, {}
    for p in papers:
        pid = p["id"]
        if not _file(pid).exists():
            continue
        try:
            data = read(pid)
        except (OSError, ValueError):
            continue
        by_note = None
        for c in data["cards"]:
            total += 1
            when = parse((c.get("srs") or {}).get("due")) or at
            if when <= at + timedelta(days=1):
                soon += when > at
            if when > at and not ahead:
                continue
            if by_note is None:
                try:
                    by_note = {n["id"]: n for n in notes.read(pid).get("notes", []) if isinstance(n, dict) and n.get("id")}
                except (OSError, ValueError):
                    by_note = {}
            rows.append((when, pid, p, c, by_note))
    rows.sort(key=lambda r: r[0])
    out = []
    for when, pid, p, c, by_note in rows[:limit]:
        d = _doc(pid, c.get("lang"), docs)
        f = face(d, c, by_note) if d else {"front": c.get("front") or "", "back": c.get("back") or "", "gone": True}
        out.append({"paper": pid, "title": p.get("name") or p.get("title") or pid, "card": c, "face": f})
    return {"cards": out, "total": total, "due": sum(1 for r in rows if r[0] <= at), "soon": soon, "at": iso(at)}


# ── out to Anki or Obsidian ───────────────────────────────────────────────────────────────────────────────

def _html(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")


def _tex(s):
    """$…$ as Anki's MathJax writes it, \\(…\\)."""
    return re.sub(r"\$([^$]+)\$", r"\\(\1\\)", s or "")


def _rows(papers):
    docs = {}
    for p in papers:
        pid = p["id"]
        if not _file(pid).exists():
            continue
        data = read(pid)
        by_note = {n["id"]: n for n in notes.read(pid).get("notes", []) if isinstance(n, dict) and n.get("id")} if data["cards"] else {}
        for c in data["cards"]:
            d = _doc(pid, c.get("lang"), docs)
            f = face(d, c, by_note) if d else {"front": c.get("front") or "", "back": c.get("back") or "", "gone": True}
            if f.get("gone") and not (f.get("front") and f.get("back")):
                continue
            yield pid, p.get("name") or p.get("title") or pid, c, f


def link(pid, f, lang=None):
    """The textfold:// link that opens the card's place in TextFold (as Obsidian's TextFold Bridge opens them)."""
    q = f"?lang={lang}" if lang else ""
    frag = f"#u={f['unit']}" if f.get("unit") else f"#s={f['section']}" if f.get("section") else ""
    return f"textfold://open/{pid}{q}{frag}"


def anki(papers):
    """Every card as a text file Anki imports (File › Import): a note a line, front, back and tags, tab-separated, in
    HTML, formulas as MathJax, each back ending with the place it came from."""
    lines = ["#separator:tab", "#html:true", "#notetype:Basic", "#deck:TextFold", "#tags column:3"]
    for pid, title, c, f in _rows(papers):
        front = _html(_tex(f["front"])) + (f"<br><small>{_html(f['where'])} · {_html(title)}</small>" if f.get("where") else f"<br><small>{_html(title)}</small>")
        back = _html(_tex(f["back"]))
        if f.get("more"):
            back += "<br><br>" + _html(_tex(f["more"]))
        if f.get("check"):
            back += "<br><br><i>" + _html(_tex(" ".join(f["check"]))) + "</i>"
        back += f'<br><small><a href="{link(pid, f, c.get("lang"))}">TextFold</a></small>'
        tag = "textfold textfold::" + re.sub(r"[^\w.-]+", "_", pid)
        lines.append("\t".join(x.replace("\t", " ") for x in (front, back, tag)))
    return "TextFold cards.txt", "\n".join(lines) + "\n"


def obsidian(papers):
    """Every card as Markdown for Obsidian's Spaced Repetition plugin: a card a block, its question, a line of `?`,
    its answer; a text a heading, the deck tag on top."""
    out, last = ["#flashcards/textfold", ""], None
    for pid, title, c, f in _rows(papers):
        if pid != last:
            out += [f"## {title}", ""]
            last = pid
        back = [f["back"]] + ([f["more"]] if f.get("more") else []) + ([f"> {' '.join(f['check'])}"] if f.get("check") else [])
        where = f" ({f['where']})" if f.get("where") else ""
        out += [f["front"] + where, "?", *back, f"[TextFold]({link(pid, f, c.get('lang'))})", ""]
    return "TextFold cards.md", "\n".join(out)


# ── explaining back ───────────────────────────────────────────────────────────────────────────────────────

EXPLAIN_SCHEMA = {"type": "object", "properties": {
    "verdict": {"type": "string"},
    "got": {"type": "array", "items": {"type": "object", "properties": {
        "point": {"type": "string"}, "cites": {"type": "array", "items": {"type": "integer"}}}, "required": ["point", "cites"]}},
    "missed": {"type": "array", "items": {"type": "object", "properties": {
        "point": {"type": "string"}, "question": {"type": "string"}, "cites": {"type": "array", "items": {"type": "integer"}}},
        "required": ["point", "question", "cites"]}},
    "wrong": {"type": "array", "items": {"type": "object", "properties": {
        "said": {"type": "string"}, "correct": {"type": "string"}, "question": {"type": "string"},
        "cites": {"type": "array", "items": {"type": "integer"}}}, "required": ["said", "correct", "question", "cites"]}}},
    "required": ["verdict", "got", "missed", "wrong"]}

SYSTEM_EXPLAIN = ("You are a tutor who checks a reader's explanation of a research paper against the paper's own text. You "
                  "are fair and generous with paraphrase: what counts is whether the reader has the idea, not the words. "
                  "You judge only against the text you are given, never against your own knowledge, and answer with JSON only.")


def _material(d, section):
    """What the explanation is compared with, numbered: a section's paragraphs (each its takeaway, its reason and the
    author's key sentences), or for the whole text its sections (each its takeaway and its paragraphs' takeaways).
    Returns the text, the numbers (number -> (unit, section)) and the section's name."""
    nums, lines = {}, []
    if section:
        s = next((x for x in d["sections"] if x["id"] == section), None)
        if not s:
            raise ValueError("no such section")
        for u in s["units"]:
            if not (u.get("takeaway") or u.get("full")):
                continue
            n = len(nums) + 1
            nums[n] = (u["id"], s["id"])
            brief = " ".join(u["brief"] or u["sentences"][:2])
            lines.append(f"[{n}] Point: {u.get('takeaway') or ''}\n    Reason: {_reason(u)}\n    In the authors' words: {brief}")
        head = f"The section {_where(s)}. Its point: {s.get('takeaway') or ''}\n\nIts paragraphs:"
        return head + "\n" + "\n".join(lines), nums, _where(s)
    for s in d["sections"]:
        if not s.get("takeaway"):
            continue
        n = len(nums) + 1
        nums[n] = (None, s["id"])
        sub = "; ".join(u["takeaway"] for u in s["units"][:6] if u.get("takeaway"))
        lines.append(f"[{n}] {_where(s)}: {s['takeaway']}" + (f"\n    Its paragraphs: {sub}" if sub else ""))
    return "The whole text, section by section:\n" + "\n".join(lines), nums, ""


def explain_prompt(d, section, text, ui=None, meta=None):
    material, nums, name = _material(d, section)
    what = f"section {name}" if section else "the whole text"
    prompt = f"""Paper: {d['title']}

A reader has read {what} and explains it in their own words, to learn it (explaining back). Compare their explanation with
the text below, which is the paper's own account, numbered.

{material}

The reader's explanation:
\"\"\"{text}\"\"\"

Answer in the language the explanation is written in (when that is unclear, in {langs.name(ui or d['lang'])}).

- verdict: one encouraging, honest sentence on how well they have it.
- got: the points of the text the explanation gets right, at most 5, each as one short sentence, with the numbers it rests on.
- missed: the main points of the text it leaves out, at most 4, most important first; minor details do not count. Each: the
  point in one sentence, a short question whose answer is that point (to be asked again later, so it reads on its own,
  naming its subject), and the numbers it rests on.
- wrong: what the explanation says that the text contradicts or does not support, at most 3. Each: what they said, briefly;
  what the text says instead; a short question whose answer is the correct point; and the numbers it rests on.

Use only the numbers listed. An explanation that is empty or off the subject gets everything as missed. Plain text, math as $...$."""
    return kinds.adapt(prompt, meta or {"id": d.get("id")}), nums


def _cites(xs, nums):
    out = []
    for x in xs or []:
        try:
            x = int(x)
        except (TypeError, ValueError):
            continue
        if x in nums and nums[x] not in out:
            out.append(nums[x])
    return [{"unit": u, "section": s} for u, s in out]


def explain(pid, section, text, spec, lang=None, ui=None, timeout=300):
    """The reader's explanation of a section (None: the whole text) compared with it by the model; kept, with a card for
    each point missed or got wrong. Returns the explanation as kept, and its cards."""
    text = (text or "").strip()
    if not text:
        raise ValueError("nothing to compare")
    d = fold.document(pid, lang if lang in langs.LANGS else None)
    meta = json.loads(store.read_text(store.pdir(pid) / "meta.json"))
    prompt, nums = explain_prompt(d, section or None, text[:6000], ui if ui in langs.LANGS else None, meta)
    rec, _ = llm.call(prompt, EXPLAIN_SCHEMA, spec, store.pdir(pid) / "llm-cache", timeout=timeout,
                      system=kinds.adapt(SYSTEM_EXPLAIN, meta))
    out = rec["out"]
    clean = lambda s: re.sub(r"\s+", " ", str(s or "")).strip()[:600]  # noqa: E731
    got = [{"point": clean(x.get("point")), "cites": _cites(x.get("cites"), nums)} for x in out.get("got") or [] if isinstance(x, dict) and clean(x.get("point"))][:5]
    missed = [{"point": clean(x.get("point")), "question": clean(x.get("question")), "cites": _cites(x.get("cites"), nums)}
              for x in out.get("missed") or [] if isinstance(x, dict) and clean(x.get("point"))][:4]
    wrong = [{"said": clean(x.get("said")), "correct": clean(x.get("correct")), "question": clean(x.get("question")),
              "cites": _cites(x.get("cites"), nums)} for x in out.get("wrong") or [] if isinstance(x, dict) and clean(x.get("correct"))][:3]
    with _LOCK:
        data = read(pid)
        made = []
        for x in missed + wrong:
            where = (x["cites"] or [{"unit": None, "section": section or None}])[0]
            card = _new("gap", where, lang=d["lang"], front=x["question"] or x.get("point") or x.get("correct"),
                        back=x.get("point") or x.get("correct"))
            data["cards"].append(card)
            made.append(card)
        ex = {"id": "x-" + uuid.uuid4().hex[:8], "section": section or None, "lang": d["lang"], "text": text[:6000],
              "at": iso(now()), "model": spec.get("id") if isinstance(spec, dict) else str(spec),
              "verdict": clean(out.get("verdict")), "got": got, "missed": missed, "wrong": wrong, "cards": [c["id"] for c in made]}
        data["explains"] = (data["explains"] + [ex])[-200:]
        _write(pid, data)
    return {"explain": ex, "cards": made}


def forget_explain(pid, xid):
    """An explanation taken out, with the cards it made that have not been reviewed yet."""
    with _LOCK:
        data = read(pid)
        ex = next((x for x in data["explains"] if x["id"] == xid), None)
        if ex:
            drop = {c["id"] for c in data["cards"] if c["id"] in set(ex.get("cards") or []) and not c.get("log")}
            data["cards"] = [c for c in data["cards"] if c["id"] not in drop]
            data["explains"] = [x for x in data["explains"] if x["id"] != xid]
            _write(pid, data)
    return data


def summary(pid):
    """A document's cards in brief, for the reader's study panel: each card's kind, target, language, due and last grade."""
    data = read(pid) if _file(pid).exists() else {"cards": [], "explains": []}
    at = now()
    return {"cards": data["cards"], "explains": data["explains"][-30:],
            "due": sum(1 for c in data["cards"] if (parse((c.get("srs") or {}).get("due")) or at) <= at), "at": iso(at)}
