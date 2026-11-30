"""What TextFold's model calls cost, measured or planned.

    TEXTFOLD_PROFILE=out/profile.jsonl python3 -m textfold serve     # every model call made, one line each (llm.py)
    python3 -m evals profile summary out/profile.jsonl                # by task: calls, cache hits, time, tokens, cost

    python3 -m evals profile plan paper.md [--lang zh] [--price-in 3 --price-out 15]
        # every prompt a generation of that document would send, built and measured, no model asked: how many calls
        # each task makes, how long their prompts are, and what they would cost at the prices given (per million tokens)

Tokens are counted roughly, as notes._rough_tokens does (a CJK character one, four other characters one): good for
comparing prompts and budgeting, not for billing.
"""
import json
import sys
from collections import OrderedDict
from pathlib import Path

from .common import mean, pct, read_jsonl, table, workspace

SUMMARY_COLS = [("task", "task", ""), ("model", "model", ""), ("calls", "calls", ""), ("cached", "cached", ".0%"),
                ("errors", "errors", ""), ("secs_p50", "s p50", ".1f"), ("secs_p95", "s p95", ".1f"), ("secs_sum", "s total", ".0f"),
                ("prompt_mean", "prompt tok", ".0f"), ("prompt_max", "max", ".0f"), ("reply_mean", "reply tok", ".0f"),
                ("cost", "$", ".3f"), ("notes", "effort dropped", "")]


def summary(a):
    rows = read_jsonl(a.log)
    groups = OrderedDict()
    for r in rows:
        groups.setdefault((r["task"], r["model"] if a.by_model else "*"), []).append(r)
    out = []
    for (task, model), rs in sorted(groups.items()):
        live = [r for r in rs if not r["cached"] and not r["error"]]
        out.append({"task": task, "model": model, "calls": len(rs), "cached": mean([float(r["cached"]) for r in rs]),
                    "errors": sum(1 for r in rs if r["error"]), "secs_p50": pct([r["secs"] for r in live], 50),
                    "secs_p95": pct([r["secs"] for r in live], 95), "secs_sum": sum(r["secs"] for r in live),
                    "prompt_mean": mean([r["prompt_tokens"] for r in rs]), "prompt_max": max(r["prompt_tokens"] for r in rs),
                    "reply_mean": mean([r["reply_tokens"] for r in rs if r["reply_tokens"]]),
                    "cost": sum(r["cost"] or 0 for r in live) or None, "notes": sum(1 for r in rs if r.get("note")) or None})
    print(table(out, SUMMARY_COLS))
    errs = [r for r in rows if r["error"]]
    if errs:
        print(f"\n{len(errs)} failed calls; the last ones:")
        for r in errs[-5:]:
            print(f"  {r['at']} {r['task']} {r['model']}: {r['error'][:160]}")


# ── a generation planned ───────────────────────────────────────────

def _doc(ref):
    from textfold import local, store
    p = Path(ref)
    if p.is_file():
        pid = local.import_text(p.read_text(encoding="utf-8"), p.name) if p.suffix.lower() in (".md", ".markdown", ".txt") \
            else local.import_file(str(p))
    else:
        pid = ref
    from .dataset import doc_of
    return pid, doc_of(pid), store


def plan(a):
    workspace(a.work)
    from textfold import kinds, ladder, links, llm, notes, translate
    from textfold.tokens import plain
    tok = notes._rough_tokens
    pid, doc, store = _doc(a.ref)
    meta = doc["meta"]
    system = llm.system_for(meta)
    rows = []

    def add(task, prompts, reply_tokens, note=""):
        if not prompts:
            return
        sizes = [tok(p) + tok(system) for p in prompts]
        rows.append({"task": task, "calls": len(prompts), "prompt_sum": sum(sizes), "prompt_max": max(sizes),
                     "reply_sum": reply_tokens, "note": note})

    chunks = [c for c in doc["chunks"] if c["units"]]
    units = sum(len(c["units"]) for c in chunks)
    lad = [ladder.prompt_for(doc, {**c, "units": us}) for c in chunks for us in ladder.parts(c)]
    # (a reply writes, for each unit, a role, a takeaway, a topic, a reason and its evidence: about 60 tokens)
    add("ladder", lad, 60 * units + 30 * len(lad), f"{len(chunks)} sections, {units} units, parts of {ladder.PART_UNITS}")
    split = [c for c in chunks if len(ladder.parts(c)) > 1]
    add("ladder-section", [ladder.section_prompt(doc, c) for c in split], 40 * len(split), "a section asked in parts: its own line")

    order = [uid for c in doc["chunks"] for uid in c["units"]]
    chunk_of = {uid: c for c in doc["chunks"] for uid in c["units"]}
    fig = {b["cap"]: b.get("label") for b in doc["blocks"] if b["k"] == "fig" and b.get("cap")}
    lines = [links._line(doc, uid, chunk_of[uid], n, fig) for n, uid in enumerate(order)]
    runs = links.parts(len(order))
    target = max(20, len(order) // 2)
    lk = [links.prompt_for(doc, lines, None if len(runs) == 1 else r, [], len(order), target) for r in runs]
    add("links", lk, 15 * target, f"about {target} links asked for")

    for lang in a.lang:
        tr = [translate.prompt_for(doc, {**c, "units": us}, lang) for c in chunks for us in translate.parts(doc, c)]
        src = sum(translate.size(doc, uid) for c in chunks for uid in c["units"])
        add(f"translate {lang}", tr, int(src / 4 * (1.6 if lang in ("zh", "ja", "ko") else 1.3)), f"parts of {translate.PART_CHARS} characters")

    # a question: on a paragraph in the middle of the text, and about the whole text, as shipped and on the long path
    mid = order[len(order) // 2] if order else None
    asks = []
    if mid:
        q = plain(doc["units"][mid]["toks"], doc["atoms"])[:60]
        passage = {"id": "n-plan", "anchor": {"unit": mid, "level": 4, "quote": {"exact": q}}}
        asks += [("ask passage", notes.prompt(doc, passage, "What does this mean?", "en")[0])]
        asks += [("ask passage (map, first call)", notes.prompt(doc, passage, "What does this mean?", "en", full=False)[0])]
    whole = {"id": "n-plan", "anchor": {"on": "paper", "level": 4}}
    asks += [("ask whole text", notes.prompt(doc, whole, "What is the main finding?", "en")[0]),
             ("ask whole text (map, first call)", notes.prompt(doc, whole, "What is the main finding?", "en", full=False)[0])]
    full_head = kinds.adapt(notes.FULL_HEAD, meta)
    for name, p in asks:
        rows.append({"task": name, "calls": 1, "prompt_sum": tok(p) + tok(notes.SYSTEM_ASK), "prompt_max": tok(p) + tok(notes.SYSTEM_ASK),
                     "reply_sum": 250, "note": "the text in full" if full_head in p else "the map, the paragraphs around, passages; a second call for more"})

    text_tokens = tok("\n".join(plain(u["toks"], doc["atoms"]) for u in doc["units"].values()))
    for r in rows:
        r["cost"] = (r["prompt_sum"] * a.price_in + r["reply_sum"] * a.price_out) / 1e6 if a.price_in or a.price_out else None
    gen = [r for r in rows if not r["task"].startswith("ask")]
    print(f"{meta.get('title')} ({pid}): {units} units, about {text_tokens} tokens of text; "
          f"the text in full for a question when it is under {notes.FULL_TOKENS} tokens\n")
    print(table(rows, [("task", "task", ""), ("calls", "calls", ""), ("prompt_sum", "prompt tok", ".0f"),
                       ("prompt_max", "largest", ".0f"), ("reply_sum", "reply tok (est.)", ".0f"), ("cost", "$ (est.)", ".3f"),
                       ("note", "", "")]))
    total_in, total_out = sum(r["prompt_sum"] for r in gen), sum(r["reply_sum"] for r in gen)
    print(f"\nA generation: {sum(r['calls'] for r in gen)} calls, about {total_in} tokens in and {total_out} out "
          f"({total_in / max(1, text_tokens):.1f}× the text in)." +
          (f" About ${(total_in * a.price_in + total_out * a.price_out) / 1e6:.3f} at the prices given." if a.price_in or a.price_out else ""))
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="python3 -m evals profile")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("summary", help="a TEXTFOLD_PROFILE log, by task")
    s.add_argument("log")
    s.add_argument("--by-model", action="store_true", help="a row per task and model")
    p = sub.add_parser("plan", help="the calls a generation of a document makes, built and measured without a model")
    p.add_argument("ref", help="a file (.md, .txt, or any the reader imports) or a paper id in the eval's library")
    p.add_argument("--lang", action="append", default=[], help="a translation too (zh, de, ...); repeatable")
    p.add_argument("--price-in", type=float, default=0, help="$ per million prompt tokens")
    p.add_argument("--price-out", type=float, default=0, help="$ per million reply tokens")
    p.add_argument("--json", action="store_true")
    p.add_argument("--work", help="the eval's folder (default out/evals)")
    a = ap.parse_args(argv)
    {"summary": summary, "plan": plan}[a.cmd](a)


if __name__ == "__main__":
    main(sys.argv[1:])
