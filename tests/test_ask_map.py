"""A question about a text too long to give in full (notes.FULL_TOKENS), or asked with the fewest tokens (the settings'
"lean"), is asked from the text's map: every section and every paragraph's point, numbered in reading order, the same
at the start of every question about it, and in the authors' words only the paragraphs it is about (the selected one
and those either side, the passages that share its words). The model may ask for more (need), or cite a paragraph it
had only as its point: a second call gives it their words, and one at most. The settings say how much of the text a
question is asked with (models.ask_context). Nothing calls a model.

Run from the repo root:
    python3 -m unittest discover tests
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textfold import kinds, local, models, notes, store

TEXT = """# Pruning

## Method

We remove the weights whose magnitude is smallest after every epoch, and keep the rest as they were.

The schedule removes ten percent each time, until half of the network is gone.

## Results

On the held-out set the pruned network loses less than one point of accuracy.

## Limits

Our hardware ran out of memory on the largest model, so it was never tested.

A second run on another dataset was planned but not carried out.
"""
REPLY = {"answer": "It was not [[4]].", "takeaway": "Not tested.", "next": []}


class Map(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.object(store, "DATA", Path(tmp.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.pid = local.import_text(TEXT, "pruning.md")
        self.doc = store.assemble(self.pid)
        self.order = list(notes._numbered(self.doc))
        text = lambda u: notes.plain(self.doc["units"][u]["toks"], self.doc["atoms"])  # noqa: E731
        self.uid = {k: next(u for u in self.order if k in text(u)) for k in ("smallest", "ten percent", "held-out", "largest", "second run")}
        self.map_head = kinds.adapt(notes.MAP_HEAD, self.doc["meta"])
        self.full_head = kinds.adapt(notes.FULL_HEAD, self.doc["meta"])

    def note(self, nid="n-1", key="smallest"):
        n = {"id": nid, "kind": "ask", "thread": [], "anchor": {"unit": self.uid[key], "level": 4, "tokens": None, "sents": None,
                                                                "quote": {"exact": "the weights whose magnitude is smallest"}}}
        notes.put(self.pid, n)
        return n

    def lean(self, note, question, **kw):
        info = {}
        text, nums = notes.prompt(self.doc, note, question, "en", context="lean", info=info, **kw)
        return text, nums, info

    def test_the_map_has_every_paragraph_and_the_selection_in_its_words(self):
        text, nums, info = self.lean(self.note(), "Was it tried on big models?")
        self.assertTrue(info["map"])
        self.assertIn(self.map_head, text)
        self.assertNotIn(self.full_head, text)
        far = self.order.index(self.uid["largest"]) + 1
        self.assertIn(f"[{far}] ", text)   # (the far-off paragraph, as its point, by its number)
        self.assertIn("We remove the weights whose magnitude is smallest after every epoch, and keep the rest as they were.", text)
        self.assertIn("The schedule removes ten percent each time", text)   # (a paragraph either side, in its words)
        self.assertIn(self.uid["smallest"], info["given"])
        self.assertNotIn(self.uid["largest"], info["given"])
        self.assertEqual(nums, {str(k + 1): u for k, u in enumerate(self.order)})   # (numbered in reading order)

    def test_every_question_begins_with_the_same_map(self):
        a, _, _ = self.lean(self.note(), "Why ten percent?")
        whole = {"id": "n-2", "kind": "ask", "thread": [], "anchor": {"on": "paper", "level": 1}}
        b, _, _ = self.lean(whole, "What is it about?")
        c, _, _ = self.lean(self.note("n-3", "held-out"), "How much accuracy?")
        cut = lambda t: t[:t.index("A reader of this")]  # noqa: E731
        self.assertEqual(cut(a), cut(b))
        self.assertEqual(cut(a), cut(c))
        self.assertNotIn("the reader is here", cut(a))

    def test_auto_gives_a_short_text_in_full_and_a_long_one_its_map(self):
        n = self.note()
        text, _ = notes.prompt(self.doc, n, "Why?", "en")
        self.assertIn(self.full_head, text)
        with mock.patch.object(notes, "FULL_TOKENS", 10):
            text, _ = notes.prompt(self.doc, n, "Why?", "en")
            self.assertIn(self.map_head, text)
            text, _ = notes.prompt(self.doc, n, "Why?", "en", context="full")   # (in full whatever its length)
            self.assertIn(self.full_head, text)
        text, _ = notes.prompt(self.doc, n, "Why?", "en", limit=10)   # (the reader's own number)
        self.assertIn(self.map_head, text)

    def asked(self, replies, context="lean", req=None):
        self.note()
        seen = []

        def reply(text, schema, *a, **k):
            seen.append((text, schema))
            return {"out": replies[len(seen) - 1]}, False
        with mock.patch("textfold.llm.call", reply):
            n = notes.ask(self.pid, "n-1", "Was it tried on big models?", {"kind": "agent", "id": "x/codex/m"}, context=context, req=req)
        return n, seen

    def test_enough_given_one_call(self):
        n, seen = self.asked([{**REPLY, "answer": "They remove the smallest weights [[1]].", "need": []}])
        self.assertEqual(len(seen), 1)
        self.assertIn("need", seen[0][1]["properties"])
        self.assertEqual(n["thread"][-1]["cites"], [self.uid["smallest"]])

    def test_a_paragraph_asked_for_is_given_in_a_second_call(self):
        far = str(self.order.index(self.uid["largest"]) + 1)
        n, seen = self.asked([{**REPLY, "answer": "Unclear.", "need": [far]}, {**REPLY, "answer": f"It was not [[{far}]]."}])
        self.assertEqual(len(seen), 2)
        first, second = seen[0][0], seen[1][0]
        self.assertTrue(second.startswith(first))   # (the first prompt, then the paragraphs: kept by a service's cache)
        self.assertIn("Our hardware ran out of memory on the largest model, so it was never tested.", second[len(first):])
        self.assertIn("A second run on another dataset", second[len(first):])   # (and the one beside it)
        self.assertNotIn("need", seen[1][1]["properties"])   # (once at most)
        self.assertEqual(n["thread"][-1]["cites"], [self.uid["largest"]])
        self.assertEqual(n["thread"][-1]["a"], f"It was not [[{self.uid['largest']}]].")

    def test_a_paragraph_cited_unread_is_given_in_a_second_call(self):
        far = str(self.order.index(self.uid["largest"]) + 1)
        _, seen = self.asked([{**REPLY, "answer": f"It was not [[{far}]].", "need": []}, REPLY])
        self.assertEqual(len(seen), 2)
        self.assertIn("ran out of memory on the largest model", seen[1][0][len(seen[0][0]):])

    def test_a_section_asked_for_is_given_whole(self):
        secs = [c["id"] if c else None for c, _ in notes._sections(self.doc)]
        k = secs.index(self.doc["units"][self.uid["largest"]]["chunk"]) + 1
        _, seen = self.asked([{**REPLY, "need": [f"§{k}"]}, REPLY])
        more = seen[1][0][len(seen[0][0]):]
        self.assertIn("ran out of memory", more)
        self.assertIn("A second run on another dataset", more)

    def test_what_was_given_already_is_not_asked_again(self):
        near = str(self.order.index(self.uid["ten percent"]) + 1)
        _, seen = self.asked([{**REPLY, "answer": f"Ten percent [[{near}]].", "need": ["1", near, "99", "§99"]}])
        self.assertEqual(len(seen), 1)

    def test_stopped_before_the_second_call(self):
        far = str(self.order.index(self.uid["largest"]) + 1)
        self.note()
        seen = []

        def reply(text, schema, *a, **k):
            seen.append(text)
            notes.stop("r-1")   # (the reader stops it while the first call is out)
            return {"out": {**REPLY, "need": [far]}}, False
        with mock.patch("textfold.llm.call", reply), self.assertRaises(notes.Stopped):
            notes.ask(self.pid, "n-1", "Was it tried?", {"kind": "agent", "id": "x/codex/m"}, context="lean", req="r-1")
        self.assertEqual(len(seen), 1)

    def test_full_is_not_asked_twice(self):
        _, seen = self.asked([{**REPLY, "need": ["4"]}], context="full")
        self.assertEqual(len(seen), 1)
        self.assertNotIn("need", seen[0][1]["properties"])

    def test_a_long_text_keeps_every_section_in_its_map(self):
        out = notes._map(self.doc, lambda u: notes._numbered(self.doc)[u], budget=30)
        for c, us in notes._sections(self.doc):
            if c and us:
                self.assertIn(c["title"], out)
        self.assertIn("ask for §", out)


class Written(unittest.TestCase):
    """A text with its levels written by a model (a section's summary), and an opening paragraph (the abstract)."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.object(store, "DATA", Path(tmp.name))
        patch.start()
        self.addCleanup(patch.stop)
        pid = local.import_text("# Pruning\n\nWe study the pruning of big networks.\n\n" + TEXT.split("\n", 1)[1], "pruning.md")
        self.doc = store.assemble(pid)
        sec = next(c for c in self.doc["chunks"] if c["id"] != "abstract")
        sec["lad"] = {"take": [{"t": "Magnitude", "s": 1}, {"t": "pruning", "s": 1}, {"t": "each", "s": 1}, {"t": "epoch."}]}
        self.opening = next(c for c in self.doc["chunks"] if c["id"] == "abstract")["units"][0]

    def test_a_sections_summary_is_in_the_map(self):
        out = notes._map(self.doc, lambda u: notes._numbered(self.doc)[u])
        self.assertIn(": Magnitude pruning each epoch.", out)

    def test_the_opening_is_given_in_its_words(self):
        whole = {"id": "n-1", "kind": "ask", "thread": [], "anchor": {"on": "paper", "level": 1}}
        info = {}
        text, nums = notes.prompt(self.doc, whole, "What do they study?", "en", context="lean", info=info)
        self.assertIn("We study the pruning of big networks.", text)
        self.assertIn(self.opening, info["given"])   # (cited, it is not asked for again)
        n = next(k for k, u in nums.items() if u == self.opening)
        self.assertEqual(notes.wanted({"answer": f"Pruning [[{n}]].", "need": []}, nums, self.doc, info["given"], info["secs"]), ([], []))
        passages = text[text.index("Passages from elsewhere"):text.index("The question:")]
        self.assertNotIn("We study the pruning", passages)   # (nor found again among the passages)

    def test_full_has_a_ceiling(self):
        n = {"id": "n-1", "kind": "ask", "thread": [], "anchor": {"on": "paper", "level": 1}}
        with mock.patch.object(notes, "FULL_MOST", 10):
            info = {}
            notes.prompt(self.doc, n, "Why?", "en", context="full", info=info)
            self.assertTrue(info["map"])
            notes.prompt(self.doc, n, "Why?", "en", context="full", limit=10 ** 6, info=info)   # (the reader's own, more)
            self.assertFalse(info["map"])


class Setting(unittest.TestCase):
    def test_the_settings_choice(self):
        self.assertEqual(models.ask_context({}), ("auto", None))
        self.assertEqual(models.ask_context({"ask_context": "lean"}), ("lean", None))
        self.assertEqual(models.ask_context({"ask_context": "full", "ask_full_tokens": 40000}), ("full", 40000))
        self.assertEqual(models.ask_context({"ask_context": "nonsense", "ask_full_tokens": "x"}), ("auto", None))


if __name__ == "__main__":
    unittest.main()
