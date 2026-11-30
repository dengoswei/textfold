"""notes.json written whole (a unique temporary file, flushed, moved over it), and one that does not read moved aside
(notes.json.bad-<time>, kept to be recovered) rather than every read and write of the notes failing on it.

Run from the repo root:
    python3 -m pytest tests/test_fix_notes_file.py
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textfold import atomic, notes, store

PID = "2512.24601"
NOTE = {"id": "n-file0001", "text": "a note", "anchor": {"unit": "u1", "lang": "en"}}


class NotesFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(store, "DATA", Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)
        self.d = store.pdir(PID)
        self.d.mkdir(parents=True)
        (self.d / "meta.json").write_text(json.dumps({"title": "A paper"}), encoding="utf-8")

    def test_written_through_atomic(self):
        with mock.patch.object(atomic, "write_json", wraps=atomic.write_json) as w:
            notes.put(PID, dict(NOTE))
        self.assertEqual(w.call_args[0][0], self.d / "notes.json")
        self.assertEqual(sorted(f.name for f in self.d.iterdir()), ["meta.json", "notes.json"])
        self.assertEqual(notes.read(PID)["notes"][0]["text"], "a note")

    def test_a_corrupt_file_is_moved_aside_and_kept(self):
        for broken in ('{"notes": [{"id": "n-', "", "[]"):
            with self.subTest(broken=broken):
                for f in self.d.glob("notes.json*"):
                    f.unlink()
                (self.d / "notes.json").write_text(broken, encoding="utf-8")
                self.assertEqual(notes.read(PID)["notes"], [])
                bad = list(self.d.glob("notes.json.bad-*"))
                self.assertEqual(len(bad), 1)
                self.assertEqual(bad[0].read_text(encoding="utf-8"), broken)
                notes.put(PID, dict(NOTE))   # (the notes go on, the broken file still aside)
                self.assertEqual([n["id"] for n in notes.read(PID)["notes"]], [NOTE["id"]])
                self.assertEqual(bad[0].read_text(encoding="utf-8"), broken)

    def test_a_second_corrupt_file_does_not_overwrite_the_first(self):
        for broken in ("one", "two"):
            (self.d / "notes.json").write_text(broken, encoding="utf-8")
            notes.read(PID)
        self.assertEqual(sorted(f.read_text(encoding="utf-8") for f in self.d.glob("notes.json.bad-*")), ["one", "two"])

    def test_settle_base_on_a_corrupt_file(self):
        (self.d / "notes.json").write_text("{", encoding="utf-8")
        notes.settle_base(PID, "zh")
        self.assertEqual(len(list(self.d.glob("notes.json.bad-*"))), 1)


if __name__ == "__main__":
    unittest.main()
