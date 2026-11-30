"""An Ask eval set: documents (Markdown) and questions about them, each with its gold answer and the passages that
bear it out (evidence). The format (evals/README.md):

  {"name": ..., "docs": [{"id": "d1", "name": "x.md", "markdown": "..."}],
   "items": [{"id": "q1", "doc": "d1", "mode": "paper" | "passage" | "section", "question": "...",
              "selection": "words of the passage the reader selected (passage mode)",
              "section": "the title of the section asked about (section mode)", "level": 4,
              "gold": {"answers": ["..."], "unanswerable": false, "evidence": ["words of a paragraph that bears it out"]},
              "tags": ["far", "numeric", ...]}]}

The documents are imported as the reader imports a Markdown file (local.import_text), into the eval's own library,
and folded by a model when --fold names one. Unfolded, they read as written, and each section's own line is its first
paragraph's first sentence (what a generation that failed leaves): enough for the prompt's outline, but a model's
lines are what a reader has, so a result on the long-paper path is truer folded.
"""
import difflib
import json
import re
from pathlib import Path

from textfold import ladder, local, pipeline, store
from textfold.tokens import plain


def load(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    docs = {d["id"]: d for d in data["docs"]}
    for it in data["items"]:
        if it["doc"] not in docs:
            raise ValueError(f"{it['id']}: no document {it['doc']}")
        it.setdefault("mode", "paper")
        it.setdefault("level", 4)
        it.setdefault("tags", [])
        it.setdefault("gold", {})
        it["gold"].setdefault("answers", [])
        it["gold"].setdefault("evidence", [])
        it["gold"].setdefault("unanswerable", False)
    return data


def import_docs(data, fold=None, log=print, jobs=4):
    """Each document of the set in the eval's library: {doc id: paper id}. fold: a model spec the levels are written
    with (pipeline.generate, as the reader's app does); its replies are kept in the paper's llm-cache."""
    out = {}
    for d in data["docs"]:
        pid = local.import_text(d["markdown"], d.get("name") or f"{d['id']}.md")
        if fold is not None and store.read(pid, "en") is None:
            log(f"  folding {d['id']} ({pid}) with {fold['id'] if isinstance(fold, dict) else fold} …")
            pipeline.generate(pid, None, fold, jobs=jobs, log=lambda *a: None)
        out[d["id"]] = pid
    return out


def doc_of(pid):
    """The document as a question is asked of it: assembled from what is stored; a section with no line of its own
    (not folded) given its first paragraph's first sentence, so that the prompt's outline has a line for it."""
    doc = store.assemble(pid)
    for c in doc["chunks"]:
        if not c.get("lad") and c["units"]:
            u = doc["units"].get(c["units"][0])
            if u and u.get("lad"):
                c["lad"] = ladder.section_ladder({"takeaway": plain(u["lad"]["brief"][:u["lad"]["tn"]] or u["toks"], doc["atoms"])}, 3, doc, c)
    return doc


def _norm(s):
    return re.sub(r"[\W_]+", " ", (s or "").lower()).strip()


def texts(doc):
    return {uid: plain(u["toks"], doc["atoms"]) for uid, u in doc["units"].items()}


def find_unit(doc, words, alltexts=None):
    """The paragraph the words are in (or that they are: a whole paragraph given as evidence), best first; None."""
    want = _norm(words)
    if not want:
        return None
    alltexts = alltexts or texts(doc)
    normed = {uid: _norm(t) for uid, t in alltexts.items()}
    for uid, t in normed.items():   # the words inside a paragraph
        if want in t:
            return uid
    for uid, t in normed.items():   # a paragraph inside the words (a gold paragraph the parser split in two)
        if len(t) > 40 and t in want:
            return uid
    best, score = None, 0.8
    for uid, t in normed.items():   # nearly the paragraph: its markup read otherwise
        r = difflib.SequenceMatcher(None, want[:600], t[:600], autojunk=False).ratio()
        if r > score:
            best, score = uid, r
    return best


def evidence_units(doc, item, alltexts=None):
    alltexts = alltexts or texts(doc)
    got = []
    for ev in item["gold"]["evidence"]:
        uid = find_unit(doc, ev, alltexts)
        if uid and uid not in got:
            got.append(uid)
    return got


def anchor(doc, item):
    """The note a question is asked in, as the reader's page makes one: on the paper, on a passage, or on a section."""
    level = item.get("level", 4)
    if item["mode"] == "paper":
        return {"on": "paper", "level": level}
    if item["mode"] == "section":
        want = _norm(item["section"])
        c = next((c for c in doc["chunks"] if _norm(c["title"]) == want), None) or \
            next((c for c in doc["chunks"] if want in _norm(c["title"])), None)
        if not c:
            raise ValueError(f"{item['id']}: no section titled {item['section']!r}")
        return {"on": "title", "section": c["id"], "level": level, "quote": {"exact": c["title"]}}
    uid = find_unit(doc, item["selection"])
    if not uid:
        raise ValueError(f"{item['id']}: the selection is in no paragraph: {item['selection'][:80]!r}")
    return {"unit": uid, "section": doc["units"][uid].get("chunk"), "level": level, "tokens": None, "sents": None,
            "quote": {"exact": item["selection"]}}
