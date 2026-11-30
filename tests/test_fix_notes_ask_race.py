"""notes.ask while the note changes under it: the answer goes into the note as it is when the answer comes back, not
into the copy read when the question was asked. A note deleted meanwhile stays deleted, an edit stays, and two
questions answered at once both stay. The model and the paper are stand-ins here: nothing calls a model.

Run from the repo root:
    python3 -m pytest tests/test_fix_notes_ask_race.py
"""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from textfold import kinds, llm, notes, store

PID = "2512.24601"
NOTE = {"id": "n-race0001", "kind": "ask", "text": "",
        "anchor": {"unit": None, "section": None, "on": "paper", "lang": "en", "quote": {"exact": ""}},
        "thread": [{"q": "First?", "a": "The first answer.", "lang": "en"}]}


def reply(answer):
    return {"out": {"answer": answer, "takeaway": "", "next": []}}, None


class AskRace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(store, "DATA", Path(tmp.name)),
                  mock.patch.object(store, "assemble", return_value={"meta": {}, "units": {}, "chunks": []}),
                  mock.patch.object(notes, "prompt", return_value=("the prompt", {})),
                  mock.patch.object(kinds, "adapt", side_effect=lambda system, meta: system)):
            p.start()
            self.addCleanup(p.stop)
        store.pdir(PID).mkdir(parents=True)
        (store.pdir(PID) / "meta.json").write_text(json.dumps({"title": "A paper"}), encoding="utf-8")
        notes.put(PID, json.loads(json.dumps(NOTE)))

    def note(self):
        return next((n for n in notes.read(PID)["notes"] if n["id"] == NOTE["id"]), None)

    def ask(self, q, req):
        return notes.ask(PID, NOTE["id"], q, {"id": "m"}, req=req)

    def test_a_note_deleted_while_answered_is_not_made_again(self):
        def answering(*a, **k):
            notes.delete(PID, NOTE["id"])
            return reply("Late.")
        with mock.patch.object(llm, "call", side_effect=answering), self.assertRaises(notes.Stopped):
            self.ask("Second?", "r-del")
        self.assertIsNone(self.note())

    def test_an_edit_made_while_answered_stays(self):
        def answering(*a, **k):
            n = self.note()
            n["text"] = "written meanwhile"
            notes.put(PID, n)
            return reply("The second answer.")
        with mock.patch.object(llm, "call", side_effect=answering):
            got = self.ask("Second?", "r-edit")
        self.assertEqual(self.note()["text"], "written meanwhile")
        self.assertEqual(got["text"], "written meanwhile")
        self.assertEqual([t["a"] for t in self.note()["thread"]], ["The first answer.", "The second answer."])

    def test_two_questions_answered_at_once_both_stay(self):
        inside, release = threading.Event(), threading.Event()

        def slow(*a, **k):   # the first question's model call, still at work while the second is answered
            inside.set()
            release.wait(5)
            return reply("Answer A.")
        errors = []

        def first():
            try:
                self.ask("A?", "r-a")
            except Exception as e:   # (reported below)
                errors.append(e)
        with mock.patch.object(llm, "call", side_effect=slow):
            t = threading.Thread(target=first)
            t.start()
            self.assertTrue(inside.wait(5))
        with mock.patch.object(llm, "call", return_value=reply("Answer B.")):
            self.ask("B?", "r-b")
        release.set()
        t.join(5)
        self.assertEqual(errors, [])
        self.assertEqual([t["a"] for t in self.note()["thread"]], ["The first answer.", "Answer B.", "Answer A."])

    def test_a_stop_is_forgotten_when_its_call_fails(self):
        def failing(*a, **k):
            notes.stop("r-fail")
            raise RuntimeError("the model failed")
        with mock.patch.object(llm, "call", side_effect=failing), self.assertRaises(RuntimeError):
            self.ask("Second?", "r-fail")
        self.assertNotIn("r-fail", notes._STOPPED)


if __name__ == "__main__":
    unittest.main()
