"""An Ask eval set made from QASPER (Dasigi et al., 2021, "A Dataset of Information-Seeking Questions and Answers
Anchored in Research Papers", CC BY 4.0): questions people asked of NLP papers having read only the title and
abstract, answered by others who read the whole paper, with the paragraphs that bear each answer out, and a flag where
the paper does not answer it. It is the closest public set to Ask about the whole text: a reader's question, a paper's
full text, an answer to ground in its paragraphs, and questions the paper leaves open.

    python3 -m evals qasper --download                         # the train and dev sets, into out/evals/qasper/
    python3 -m evals qasper out/evals/qasper/qasper-dev-v0.3.json --papers 10 --per-paper 3 \
        --out out/evals/data/qasper-dev-10.json
    python3 -m evals ask run --data out/evals/data/qasper-dev-10.json --variants current,retrieval --model ... --judge ...

Each paper becomes a Markdown document (its sections' names as headings, ":::" a level deeper; its figures' and
tables' captions in a last section, as the reader shows them under their figures), each question an item about the
whole text (mode "paper"). A question whose evidence is a table or figure alone (QASPER's "FLOAT SELECTED") is left
out unless --floats: the tables' cells are not in QASPER's text, where a reader's PDF or page has them.
"""
import json
import random
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

from .common import ROOT, write_json

URL = "https://qasper-dataset.s3.us-west-2.amazonaws.com/qasper-train-dev-v0.3.tgz"
FLOAT = "FLOAT SELECTED: "


def download(to):
    to = Path(to)
    to.mkdir(parents=True, exist_ok=True)
    tgz = to / "qasper-train-dev-v0.3.tgz"
    if not tgz.exists():
        print(f"downloading {URL} …", file=sys.stderr)
        urllib.request.urlretrieve(URL, tgz)
    with tarfile.open(tgz) as t:
        for m in t.getmembers():
            if m.isfile() and m.name.endswith((".json", ".md")) and "/" not in m.name.strip("./"):
                t.extract(m, to, filter="data") if sys.version_info >= (3, 12) else t.extract(m, to)
    print(f"→ {to}", file=sys.stderr)


def _esc(text):
    """A paragraph of plain text kept plain in Markdown: no heading, list, quote or markup of its own. Its formulas
    (S2ORC's $...$ LaTeX) stay formulas, as a paper's are in the reader: $ and \\ are not escaped."""
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"([`*_\[\]<>|~])", r"\\\1", text)
    return re.sub(r"^([#>+\-]|\d+[.)])", r"\\\1", text)


def markdown(p):
    out = [f"# {_esc(p['title'])}", "", "## Abstract", "", _esc(p["abstract"]), ""]
    for s in p["full_text"]:
        parts = [x.strip() for x in (s.get("section_name") or "").split(":::")]
        name = parts[-1] if parts and parts[-1] else "Untitled"
        out += [f"{'#' * min(6, 1 + len(parts))} {_esc(name)}", ""]
        out += [x for para in s["paragraphs"] if para.strip() for x in (_esc(para), "")]
    caps = [f["caption"] for f in p.get("figures_and_tables") or [] if f.get("caption")]
    if caps:
        out += ["## Figures and tables", ""] + [x for c in caps for x in (_esc(c), "")]
    return "\n".join(out)


def _answer(a):
    a = a["answer"]
    if a.get("unanswerable"):
        return None
    if a.get("yes_no") is not None:
        return "Yes" if a["yes_no"] else "No"
    if a.get("free_form_answer"):
        return a["free_form_answer"]
    return ", ".join(a.get("extractive_spans") or []) or None


def _kind(a):
    a = a["answer"]
    return ("unanswerable" if a.get("unanswerable") else "yes_no" if a.get("yes_no") is not None
            else "extractive" if a.get("extractive_spans") else "abstractive")


def items_of(pid, p, floats=False):
    out = []
    for qa in p["qas"]:
        answers = [a for a in qa["answers"] if a.get("answer")]
        if not answers:
            continue
        kinds = [_kind(a) for a in answers]
        unans = kinds.count("unanswerable") > len(kinds) / 2
        evidence = list(dict.fromkeys(e for a in answers for e in a["answer"].get("evidence") or []))
        text_ev = [e for e in evidence if not e.startswith(FLOAT)]
        if not unans and not text_ev and not floats:
            continue   # (its evidence a table or a figure alone)
        ev = [e[len(FLOAT):] if e.startswith(FLOAT) else e for e in (evidence if floats else text_ev)]
        # (the kind most annotators gave, the first given on a tie; one that agrees with the majority on answerability)
        kind = "unanswerable" if unans else max((k for k in kinds if k != "unanswerable"), key=kinds.count)
        out.append({"id": f"{pid}-{qa['question_id'][:8]}", "doc": pid, "mode": "paper", "question": qa["question"].strip(),
                    "gold": {"answers": [x for x in map(_answer, answers) if x], "unanswerable": unans, "evidence": [] if unans else ev},
                    "tags": ["qasper", kind] + (["floats"] if any(e.startswith(FLOAT) for e in evidence) else [])})
    return out


def make(src, papers=10, per_paper=3, seed=0, floats=False, max_chars=None):
    data = json.loads(Path(src).read_text(encoding="utf-8"))
    rnd = random.Random(seed)
    ids = sorted(data)
    rnd.shuffle(ids)
    docs, items = [], []
    for pid in ids:
        if len(docs) >= papers:
            break
        p = data[pid]
        md = markdown(p)
        if max_chars and len(md) > max_chars:
            continue
        its = items_of(pid, p, floats)
        if not its:
            continue
        rnd.shuffle(its)
        # (each paper's unanswerable questions kept in their share, not crowded out)
        items += its[:per_paper]
        docs.append({"id": pid, "name": f"qasper-{pid}.md", "markdown": md, "license": "CC BY 4.0 (QASPER; the paper's own license)"})
    return {"name": f"qasper {Path(src).stem} ({papers} papers, seed {seed})",
            "source": "QASPER v0.3, https://allenai.org/data/qasper (CC BY 4.0)", "docs": docs, "items": items}


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="python3 -m evals qasper")
    ap.add_argument("src", nargs="?", help="qasper-dev-v0.3.json (or train)")
    ap.add_argument("--download", action="store_true", help="fetch QASPER's train and dev sets first")
    ap.add_argument("--to", default=str(ROOT / "out" / "evals" / "qasper"))
    ap.add_argument("--papers", type=int, default=10)
    ap.add_argument("--per-paper", type=int, default=3)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--max-chars", type=int, help="leave out papers longer than this (Markdown characters)")
    ap.add_argument("--floats", action="store_true", help="keep questions whose evidence is a table or figure alone")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    if a.download:
        download(a.to)
        if not a.src:
            return
    if not a.src:
        ap.error("the QASPER file to make the set from")
    data = make(a.src, a.papers, a.per_paper, a.seed, a.floats, a.max_chars)
    out = Path(a.out or ROOT / "out" / "evals" / "data" / f"qasper-{Path(a.src).stem}-{a.papers}.json")
    write_json(out, data)
    kinds = {}
    for it in data["items"]:
        kinds[it["tags"][1]] = kinds.get(it["tags"][1], 0) + 1
    print(f"{len(data['docs'])} papers, {len(data['items'])} questions {kinds} → {out}", file=sys.stderr)
