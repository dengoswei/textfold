"""Where an eval keeps what it makes: a library of its own (never the reader's), its judges' replies, its runs."""
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def workspace(path=None):
    """The eval's folder (out/evals unless given), with TextFold's library pointed inside it. Call before anything
    stores a document: textfold.store reads its folder from TEXTFOLD_DATA when imported, and from store.DATA after."""
    w = Path(path or os.environ.get("TEXTFOLD_EVALS") or ROOT / "out" / "evals").resolve()
    (w / "library").mkdir(parents=True, exist_ok=True)
    os.environ["TEXTFOLD_DATA"] = str(w / "library")
    if "textfold.store" in sys.modules:
        sys.modules["textfold.store"].DATA = w / "library"
    return w


def stamp():
    return time.strftime("%Y%m%d-%H%M%S")


def slug(s):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-")[:60] or "run"


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def pct(xs, q):
    """The q-th percentile (0..100) of xs, or None."""
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    k = (len(xs) - 1) * q / 100
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def table(rows, cols):
    """A Markdown table of rows (dicts) in the columns given as (key, heading, format)."""
    def cell(v, f):
        if v is None:
            return "–"
        if f and isinstance(v, (int, float)) and not isinstance(v, bool):
            return format(v, f)
        return str(v)
    out = ["| " + " | ".join(h for _, h, _ in cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    out += ["| " + " | ".join(cell(r.get(k), f) for k, _, f in cols) + " |" for r in rows]
    return "\n".join(out)
