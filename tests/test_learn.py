"""Learning from a folded text (learn.py): the schedule (FSRS-4.5), cards made by a grade and found again by their
place, their faces from the text as it reads now, the cards due across the library, Anki's and Obsidian's files, an
explanation compared with its section by a model (mocked here), and a question asked with "Guide me" (notes.GUIDE).

Run from the repo root:
    python3 -m unittest discover tests
"""
import json
import os
import site
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path
from unittest import mock

from textfold import learn, local, notes, store

ROOT = Path(__file__).resolve().parent.parent

TEXT = """# Pruning

## Method

We remove the weights whose magnitude is smallest after every epoch, and keep the rest as they were.

The schedule removes ten percent each time, until half of the network is gone.

## Results

On the held-out set the pruned network loses less than one point of accuracy.
"""


class Schedule(unittest.TestCase):
    def test_a_first_grade_sets_stability_from_the_grade(self):
        at = learn.now()
        got = learn.schedule(None, 3, at)
        self.assertEqual(got["state"], "review")
        self.assertAlmostEqual(got["s"], learn.W[2], places=3)
        self.assertEqual(learn.parse(got["due"]) - at, timedelta(days=learn.interval(learn.W[2])))
        easy, hard = learn.schedule(None, 4, at), learn.schedule(None, 2, at)
        self.assertLess(learn.parse(hard["due"]), learn.parse(got["due"]))
        self.assertGreater(learn.parse(easy["due"]), learn.parse(got["due"]))

    def test_missed_comes_back_within_the_session(self):
        at = learn.now()
        got = learn.schedule(None, 1, at)
        self.assertEqual(got["state"], "learning")
        self.assertEqual(learn.parse(got["due"]) - at, learn.AGAIN)

    def test_recalled_on_time_the_interval_grows_and_a_lapse_shrinks_it(self):
        at = learn.now()
        first = learn.schedule(None, 3, at)
        later = learn.parse(first["due"])
        second = learn.schedule(first, 3, later)
        self.assertGreater(second["s"], first["s"])
        lapse = learn.schedule(first, 1, later)
        self.assertLess(lapse["s"], first["s"])
        self.assertEqual((lapse["state"], lapse["lapses"]), ("relearning", 1))
        self.assertGreater(lapse["d"], first["d"])   # (missed: harder)

    def test_recall_is_nine_in_ten_after_its_stability(self):
        self.assertAlmostEqual(learn.recall_after(7.0, 7.0), 0.9, places=6)
        self.assertEqual(learn.interval(7.0), 7)

    def test_a_grade_is_one_to_four(self):
        with self.assertRaises(ValueError):
            learn.schedule(None, 5)


class Cards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.object(store, "DATA", Path(tmp.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.pid = local.import_text(TEXT, "pruning.md")
        self.doc = store.assemble(self.pid)
        self.sec = next(c for c in self.doc["chunks"] if "Method" in (c.get("title") or ""))
        self.uid = self.sec["units"][0]

    def test_a_grade_makes_the_card_and_the_next_finds_it_again(self):
        target = {"unit": self.uid, "section": self.sec["id"]}
        a = learn.grade(self.pid, 3, kind="recall", target=target, lang="en")
        b = learn.grade(self.pid, 2, kind="recall", target=target, lang="en")
        self.assertEqual(a["id"], b["id"])
        self.assertEqual([x["g"] for x in b["log"]], [3, 2])
        self.assertEqual(len(learn.read(self.pid)["cards"]), 1)
        learn.grade(self.pid, 3, kind="predict", target={"section": self.sec["id"]}, lang="en")
        self.assertEqual(len(learn.read(self.pid)["cards"]), 2)
        self.assertFalse((store.pdir(self.pid) / "notes.json").exists())   # (the notes file is left alone)

    def test_a_recall_card_asks_the_topic_and_answers_with_the_takeaway(self):
        card = learn.grade(self.pid, 3, kind="recall", target={"unit": self.uid}, lang="en")
        from textfold import fold
        d = fold.document(self.pid)
        f = learn.face(d, card)
        u = next(x for s in d["sections"] for x in s["units"] if x["id"] == self.uid)
        self.assertEqual(f["back"], u["takeaway"])
        self.assertEqual(f["check"], u["brief"] or u["sentences"][:2])
        self.assertIn("Method", f["where"])
        section = learn.face(d, {"kind": "predict", "target": {"section": self.sec["id"]}})
        self.assertIn("Method", section["front"])
        gone = learn.face(d, {"kind": "recall", "target": {"unit": "nowhere"}, "front": "x", "back": "y"})
        self.assertTrue(gone["gone"])
        self.assertEqual((gone["front"], gone["back"]), ("x", "y"))

    def test_a_highlight_becomes_a_sentence_with_a_blank(self):
        notes.put(self.pid, {"id": "n-hl", "kind": "highlight", "text": "", "anchor": {
            "unit": self.uid, "section": self.sec["id"], "lang": "en", "level": 4,
            "quote": {"exact": "magnitude is smallest", "prefix": "the weights whose ", "suffix": " after every epoch"}}})
        card = learn.add(self.pid, "note", note="n-hl", lang="en")
        got = learn.due([{"id": self.pid, "title": "Pruning"}])
        self.assertEqual(got["due"], 1)
        f = got["cards"][0]["face"]
        self.assertEqual(f["back"], "magnitude is smallest")
        self.assertIn("____", f["front"])
        self.assertNotIn("magnitude", f["front"])
        self.assertEqual(learn.add(self.pid, "note", note="n-hl")["id"], card["id"])   # (one card a note)

    def test_due_lists_what_is_due_and_counts_the_rest(self):
        learn.grade(self.pid, 3, kind="recall", target={"unit": self.uid}, lang="en")      # due in days
        learn.grade(self.pid, 1, kind="recall", target={"unit": self.sec["units"][1]}, lang="en")   # in ten minutes
        papers = [{"id": self.pid, "title": "Pruning"}]
        self.assertEqual(learn.due(papers)["due"], 0)
        later = learn.due(papers, at=learn.now() + timedelta(minutes=11))
        self.assertEqual((later["due"], later["total"]), (1, 2))
        self.assertEqual(len(learn.due(papers, ahead=True)["cards"]), 2)

    def test_anki_and_obsidian_files(self):
        learn.grade(self.pid, 3, kind="recall", target={"unit": self.uid}, lang="en")
        name, text = learn.anki([{"id": self.pid, "title": "Pruning"}])
        lines = text.splitlines()
        self.assertEqual(name, "TextFold cards.txt")
        self.assertIn("#separator:tab", lines)
        row = lines[-1].split("\t")
        self.assertEqual(len(row), 3)
        self.assertIn(f"textfold://open/{self.pid}", row[1])
        self.assertTrue(row[2].startswith("textfold "))
        name, md = learn.obsidian([{"id": self.pid, "title": "Pruning"}])
        self.assertIn("\n?\n", md)
        self.assertTrue(md.startswith("#flashcards/textfold"))

    def test_an_explanation_is_compared_with_its_section_and_its_gaps_become_cards(self):
        seen = {}

        def call(prompt, schema, spec, cache, timeout=0, system=""):
            seen["prompt"] = prompt
            return {"out": {"verdict": "Mostly there.", "got": [{"point": "Small weights go.", "cites": [1]}],
                            "missed": [{"point": "Ten percent a time.", "question": "How much is pruned each time?", "cites": [2, 9]}],
                            "wrong": []}}, False
        with mock.patch.object(learn.llm, "call", call):
            out = learn.explain(self.pid, self.sec["id"], "It removes the small weights.", {"id": "test/model"}, lang="en")
        self.assertIn("It removes the small weights.", seen["prompt"])
        self.assertIn("[2] Point:", seen["prompt"])
        self.assertNotIn("held-out", seen["prompt"])   # (only the section's own lines)
        ex = out["explain"]
        self.assertEqual(ex["missed"][0]["cites"], [{"unit": self.sec["units"][1], "section": self.sec["id"]}])   # (9 is no paragraph)
        self.assertEqual(len(out["cards"]), 1)
        card = out["cards"][0]
        self.assertEqual((card["kind"], card["front"], card["back"]), ("gap", "How much is pruned each time?", "Ten percent a time."))
        self.assertEqual(learn.due([{"id": self.pid}])["due"], 1)
        learn.forget_explain(self.pid, ex["id"])
        self.assertEqual(learn.read(self.pid)["cards"], [])

    def test_nothing_to_compare(self):
        with self.assertRaises(ValueError):
            learn.explain(self.pid, self.sec["id"], "  ", {"id": "x"})


class Guide(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.object(store, "DATA", Path(tmp.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.pid = local.import_text(TEXT, "pruning.md")
        doc = store.assemble(self.pid)
        self.uid = next(iter(doc["units"]))
        notes.put(self.pid, {"id": "n-q", "kind": "ask", "thread": [], "anchor": {"unit": self.uid, "level": 4, "quote": {"exact": "weights"}}})

    def test_guide_me_asks_for_a_step_and_the_turn_says_so(self):
        seen = {}

        def call(prompt, schema, spec, cache, timeout=0, system=""):
            seen["prompt"] = prompt
            return {"out": {"answer": "What does the paragraph remove? [[1]]", "takeaway": "Find what is removed.", "next": ["The small ones?"]}}, False
        with mock.patch.object(notes.llm, "call", call):
            note = notes.ask(self.pid, "n-q", "Why prune?", {"id": "test/model"}, guide=True)
        self.assertIn("Guide the reader to the answer rather than giving it", seen["prompt"])
        self.assertNotIn("Conclusion first", seen["prompt"])
        self.assertTrue(note["thread"][-1]["guide"])
        with mock.patch.object(notes.llm, "call", call):
            note = notes.ask(self.pid, "n-q", "Just tell me.", {"id": "test/model"})
        self.assertIn("Conclusion first", seen["prompt"])
        self.assertNotIn("guide", note["thread"][-1])
        self.assertEqual(json.loads(store.read_text(store.pdir(self.pid) / "notes.json"))["format"], "textfold/notes")


class Routes(unittest.TestCase):
    """The routes, on a server of its own (its own HOME and data folder, no model)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        home, data = Path(cls.tmp.name) / "home", Path(cls.tmp.name) / "data"
        home.mkdir()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "LOCALAPPDATA": str(home / "AppData" / "Local"),
               "TEXTFOLD_DATA": str(data), "TEXTFOLD_NO_MODELS": "1", "PYTHONUSERBASE": site.getuserbase()}
        cls.proc = subprocess.Popen([sys.executable, "-m", "textfold", "serve", "--port", str(cls.port)], cwd=ROOT, env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/api/papers", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        cls.pid = cls.call("/api/import", {"name": "pruning.md", "text": TEXT})[1]["paper"]

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.tmp.cleanup()

    @classmethod
    def call(cls, path, body=None):
        url = f"http://127.0.0.1:{cls.port}{path}"
        req = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None,
                                     {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{cls.port}"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_grade_review_and_export(self):
        doc = self.call(f"/api/doc/{self.pid}")[1]
        uid = doc["sections"][1]["units"][0]["id"]
        code, card = self.call(f"/api/learn/{self.pid}", {"op": "grade", "g": 1, "kind": "recall", "target": {"unit": uid}, "lang": "en"})
        self.assertEqual((code, card["srs"]["state"]), (200, "learning"))
        self.assertEqual(self.call(f"/api/learn/{self.pid}")[1]["cards"][0]["id"], card["id"])
        got = self.call("/api/review?ahead=1")[1]
        self.assertEqual(got["total"], 1)
        self.assertEqual(got["cards"][0]["face"]["unit"], uid)
        self.assertIn("#separator:tab", self.call("/api/review/export?fmt=anki")[1]["text"])
        self.assertEqual(self.call(f"/api/learn/{self.pid}", {"op": "grade", "g": 7, "id": card["id"]})[0], 400)
        self.assertEqual(self.call("/api/learn/explain", {"paper": self.pid, "text": "x"})[0], 503)   # (no model)
        self.call(f"/api/learn/{self.pid}", {"op": "delete", "id": card["id"]})
        self.assertEqual(self.call("/api/review")[1]["total"], 0)


if __name__ == "__main__":
    unittest.main()
