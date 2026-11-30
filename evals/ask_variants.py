"""The ways a question can be put to the model: what context it is given, and how it is asked. Each variant is a
function (doc, note, question, lang) -> Asked: the prompt, its paragraph numbers (as notes.prompt maps them back to
paragraph ids, so one scorer reads every variant's citations), the system prompt, and what the prompt was (notes'
plan: whether it is the map's, the paragraphs it gives in the authors' words, the sections by their § numbers). A
prompt from the map is answered in two calls, as notes.ask does: the first may ask for paragraphs (need), the second
gives them; `second=False` stops after the first.

`current` is what TextFold ships with the default settings (context "auto"). The others change one thing each, so a
difference in score has one cause. To try an idea, add a function here with @variant and run it beside `current`:

    python3 -m evals ask run --variants current,my-idea --model claude/claude-code/haiku

A variant name may carry a reasoning level after @ (current@off, current@high): the same prompt, asked at that
level (models.for_task's levels), which is how thinking is benched.
"""
import contextlib
import re
from dataclasses import dataclass, field
from unittest import mock

from textfold import kinds, notes

VARIANTS = {}


@dataclass
class Asked:
    text: str
    nums: dict
    system: str
    plan: dict = field(default_factory=lambda: {"map": False})
    second: bool = True   # a prompt from the map: the second call for the paragraphs the first asked for


def variant(name, about):
    def reg(fn):
        fn.about = about
        VARIANTS[name] = fn
        return fn
    return reg


def system(doc):
    return kinds.adapt(notes.SYSTEM_ASK, doc["meta"])


def _asked(doc, note, question, lang, **kw):
    plan = {"map": False}
    text, nums = notes.prompt(doc, note, question, lang, info=plan, **kw)
    return Asked(text, nums, system(doc), plan)


@contextlib.contextmanager
def _passages(k=None, none=False):
    """notes.retrieve, asked for k passages (or none) whatever the prompt would ask for. (It patches the module: the
    runner builds every prompt on one thread before any model is asked.)"""
    real, want = notes.retrieve, k

    def retrieve(doc, query, lang, skip=(), k=5):
        return [] if none else real(doc, query, lang, skip=skip, k=want or k)
    with mock.patch.object(notes, "retrieve", retrieve):
        yield


# ── how much of the text: the settings' three contexts ──────────────

@variant("current", "as shipped (context auto): the whole text first when it fits FULL_TOKENS, else its map and "
                    "the paragraphs the question needs, with a second call for any it asks for")
def current(doc, note, question, lang):
    return _asked(doc, note, question, lang)


@variant("lean", "the map for every text (context lean): every section's summary and paragraph's point, the "
                 "selection and the paragraphs around it, passages by the question's words, a second call for more")
def lean(doc, note, question, lang):
    return _asked(doc, note, question, lang, context="lean")


@variant("full", "the whole text whenever it fits FULL_MOST (context full)")
def full(doc, note, question, lang):
    return _asked(doc, note, question, lang, context="full")


# ── the map's parts, one at a time ────────────────────────────────

@variant("lean-one-call", "the map, answered in one call: what the second call (need) adds")
def lean_one_call(doc, note, question, lang):
    a = _asked(doc, note, question, lang, context="lean")
    a.second = False
    return a


@variant("lean-k16", "the map with 16 passages found by the question's words, not 5 (8 for the whole text)")
def lean_k16(doc, note, question, lang):
    with _passages(k=16):
        return _asked(doc, note, question, lang, context="lean")


@variant("lean-no-passages", "the map with no passages found by the question's words: what lexical retrieval adds "
                             "when the model can ask for paragraphs itself")
def lean_no_passages(doc, note, question, lang):
    with _passages(none=True):
        return _asked(doc, note, question, lang, context="lean")


# ── the text in full, its parts ───────────────────────────────────

OUTLINE = re.compile(r"\n[^\n]*, one line per section:\n.*?\n\n", re.S)


@variant("full-no-outline", "the whole text, without the line per section (each section's model-written summary)")
def full_no_outline(doc, note, question, lang):
    a = _asked(doc, note, question, lang, context="full")
    if not a.plan.get("map"):
        a.text = OUTLINE.sub("\n", a.text, count=1)
    return a


@variant("full-question-first", "the whole text after the question rather than before it (loses the shared prefix "
                                "a provider's prompt cache reads once)")
def full_question_first(doc, note, question, lang):
    a = _asked(doc, note, question, lang, context="full")
    head = kinds.adapt(notes.FULL_HEAD, doc["meta"])
    if a.plan.get("map") or head not in a.text:
        return a
    at = a.text.index(head)
    paper_end = a.text.index("\n\nA reader of this", at)
    title, paper, rest = a.text[:at], a.text[at:paper_end], a.text[paper_end + 2:]
    rest = rest.replace("given in full above", "given in full below").replace(" in the text above", " in the text below") \
               .replace(" in the paper above", " in the paper below")
    a.text = title + rest + "\n" + paper + "\n"
    return a


# ── how it is asked ───────────────────────────────────────────────

SCRIPTS = (("ja", re.compile(r"[぀-ヿ]")), ("ko", re.compile(r"[가-힯]")), ("zh", re.compile(r"[㐀-鿿]")))


@variant("lang-explicit", "as shipped, with the question's language named outright when its script says it "
                          "(a CJK question, or a Latin-script one about a CJK text): an answer in the text's language "
                          "to a question in another one is the failure it is for")
def lang_explicit(doc, note, question, lang):
    from textfold import langs
    a = _asked(doc, note, question, lang)
    said = next((code for code, rx in SCRIPTS if rx.search(question)), None)
    own = doc["meta"].get("lang") or lang
    if said:
        rule = f"The question is written in {langs.name(said)}: answer in {langs.name(said)}."
    elif own in ("zh", "ja", "ko"):
        rule = (f"The question is not written in {langs.name(own)}, the text's language: answer in the question's own "
                f"language (English when it is English), not in {langs.name(own)}.")
    else:
        return a
    at = a.text.index("\nAnswer in the language the question is written in")
    a.text = a.text[:at] + "\n" + rule + a.text[at:]
    return a


def parse(names):
    """'current,lean@off' -> [(label, fn, effort or None)]."""
    out = []
    for raw in [n.strip() for n in names.split(",") if n.strip()]:
        name, _, effort = raw.partition("@")
        if name not in VARIANTS:
            raise SystemExit(f"no variant {name!r}: {', '.join(VARIANTS)}")
        out.append((raw, VARIANTS[name], effort or None))
    return out
