"""The ways a question can be put to the model: what context it is given, and how it is asked. Each variant is a
function (doc, note, question, lang) -> (prompt, nums, system), nums mapping the prompt's paragraph numbers back to
paragraph ids as notes.prompt does, so that one scorer reads every variant's citations.

`current` is what TextFold ships (notes.prompt). The others change one thing each, so a difference in score has one
cause. To try an idea, add a function here with @variant and run it beside `current`:

    python3 -m evals ask run --variants current,my-idea --model claude/claude-code/haiku

A variant name may carry a reasoning level after @ (current@off, current@high): the same prompt, asked at that
level (models.for_task's levels), which is how thinking is benched.
"""
import contextlib
import re
from unittest import mock

from textfold import kinds, notes

VARIANTS = {}


def variant(name, about):
    def reg(fn):
        fn.about = about
        VARIANTS[name] = fn
        return fn
    return reg


def system(doc):
    return kinds.adapt(notes.SYSTEM_ASK, doc["meta"])


@contextlib.contextmanager
def _passages(k=None, none=False):
    """notes.retrieve, asked for k passages (or none) whatever the prompt would ask for. (It patches the module: the
    runner builds every prompt on one thread before any model is asked.)"""
    real, want = notes.retrieve, k

    def retrieve(doc, query, lang, skip=(), k=5):
        return [] if none else real(doc, query, lang, skip=skip, k=want or k)
    with mock.patch.object(notes, "retrieve", retrieve):
        yield


@variant("current", "as shipped: the whole text first when it fits FULL_TOKENS, else the long-text path")
def current(doc, note, question, lang):
    text, nums = notes.prompt(doc, note, question, lang)
    return text, nums, system(doc)


@variant("retrieval", "the long-text path for every text: opening, a line per section, the selection's paragraph, "
                      "and 5 (8 for the whole text) passages found by the question's words (IDF)")
def retrieval(doc, note, question, lang):
    text, nums = notes.prompt(doc, note, question, lang, full=False)
    return text, nums, system(doc)


@variant("retrieval-k16", "the long-text path with 16 passages found, not 5 or 8")
def retrieval_k16(doc, note, question, lang):
    with _passages(k=16):
        text, nums = notes.prompt(doc, note, question, lang, full=False)
    return text, nums, system(doc)


@variant("retrieval-dedup", "the long-text path, its passages never the opening (abstract), which it shows already")
def retrieval_dedup(doc, note, question, lang):
    opening = {uid for c in doc["chunks"] if c["id"] == "abstract" for uid in c["units"]}
    real = notes.retrieve

    def retrieve(doc, query, lang, skip=(), k=5):
        return real(doc, query, lang, skip=set(skip) | opening, k=k)
    with mock.patch.object(notes, "retrieve", retrieve):
        text, nums = notes.prompt(doc, note, question, lang, full=False)
    return text, nums, system(doc)


@variant("retrieval-numbered-opening", "the long-text path with the opening's paragraphs numbered, so that a claim "
                                       "found only there can be cited, and its passages never the opening again")
def retrieval_numbered_opening(doc, note, question, lang):
    from textfold.tokens import plain
    opening = [uid for c in doc["chunks"] if c["id"] == "abstract" for uid in c["units"] if uid in doc["units"]]
    real = notes.retrieve

    def retrieve(doc, query, lang, skip=(), k=5):
        return real(doc, query, lang, skip=set(skip) | set(opening), k=k)
    with mock.patch.object(notes, "retrieve", retrieve):
        text, nums = notes.prompt(doc, note, question, lang, full=False)
    if not opening:
        return text, nums, system(doc)
    back = {uid: n for n, uid in nums.items()}
    for uid in opening:
        back.setdefault(uid, str(len(back) + 1))
    numbered = " ".join(f"[{back[uid]}] {plain(doc['units'][uid]['toks'], doc['atoms'])}" for uid in opening)
    text = re.sub(r"^((?:Abstract|Opening): ).*$", lambda m: m.group(1) + numbered.replace("\\", "\\\\"), text, count=1, flags=re.M)
    return text, {n: uid for uid, n in back.items()}, system(doc)


SCRIPTS = (("ja", re.compile(r"[぀-ヿ]")), ("ko", re.compile(r"[가-힯]")), ("zh", re.compile(r"[㐀-鿿]")))


@variant("lang-explicit", "as shipped, with the question's language named outright when its script says it "
                          "(a CJK question, or a Latin-script one about a CJK text): an answer in the text's language "
                          "to a question in another one is the failure it is for")
def lang_explicit(doc, note, question, lang):
    from textfold import langs
    text, nums = notes.prompt(doc, note, question, lang)
    said = next((code for code, rx in SCRIPTS if rx.search(question)), None)
    own = doc["meta"].get("lang") or lang
    if said:
        rule = f"The question is written in {langs.name(said)}: answer in {langs.name(said)}."
    elif own in ("zh", "ja", "ko"):
        rule = (f"The question is not written in {langs.name(own)}, the text's language: answer in the question's own "
                f"language (English when it is English), not in {langs.name(own)}.")
    else:
        return text, nums, system(doc)
    at = text.index("\nAnswer in the language the question is written in")
    return text[:at] + "\n" + rule + text[at:], nums, system(doc)


@variant("local", "no text in full and no passages found: the selection's paragraph (or the sections' points) and "
                  "the outline alone, as before the whole text was given")
def local_only(doc, note, question, lang):
    with _passages(none=True):
        text, nums = notes.prompt(doc, note, question, lang, full=False)
    return text, nums, system(doc)


OUTLINE = re.compile(r"\n[^\n]*, one line per section:\n.*?\n\n", re.S)


@variant("full-no-outline", "the whole text, without the line per section (each section's model-written summary)")
def full_no_outline(doc, note, question, lang):
    text, nums = notes.prompt(doc, note, question, lang)
    return OUTLINE.sub("\n", text, count=1), nums, system(doc)


@variant("full-question-first", "the whole text after the question rather than before it (loses the shared prefix "
                                "a provider's prompt cache reads once)")
def full_question_first(doc, note, question, lang):
    text, nums = notes.prompt(doc, note, question, lang)
    head = kinds.adapt(notes.FULL_HEAD, doc["meta"])
    if head not in text:
        return text, nums, system(doc)
    at = text.index(head)
    paper_end = text.index("\n\nA reader of this", at)
    title, paper, rest = text[:at], text[at:paper_end], text[paper_end + 2:]
    rest = rest.replace("given in full above", "given in full below").replace(" in the text above", " in the text below") \
               .replace(" in the paper above", " in the paper below")
    return title + rest + "\n" + paper + "\n", nums, system(doc)


def parse(names):
    """'current,retrieval@off' -> [(label, fn, effort or None)]."""
    out = []
    for raw in [n.strip() for n in names.split(",") if n.strip()]:
        name, _, effort = raw.partition("@")
        if name not in VARIANTS:
            raise SystemExit(f"no variant {name!r}: {', '.join(VARIANTS)}")
        out.append((raw, VARIANTS[name], effort or None))
    return out
