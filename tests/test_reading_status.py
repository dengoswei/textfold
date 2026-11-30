"""Where the reader is with a document (library.py): how far they have read it, and done, which takes it out of the
library's list into the Archive; kept through a delete and its Undo, and over HTTP.

Run from the repo root:
    python3 -m unittest discover tests
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textfold import library, store


class Status(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patch = mock.patch.object(store, "DATA", Path(self.tmp.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)
        for pid in ("2512.24601", "wiki-en-13460"):
            d = store.pdir(pid)
            d.mkdir(parents=True)
            (d / "meta.json").write_text("{}", encoding="utf-8")

    def rows(self):
        return {p["id"]: p for p in library.stamp([{"id": "2512.24601"}, {"id": "wiki-en-13460"}])}

    def test_new_then_read_then_done_and_back(self):
        got = self.rows()["2512.24601"]
        self.assertEqual((got["opened"], got["done"], got["progress"]), (None, None, 0.0))   # new
        library.opened("2512.24601")
        self.assertEqual(library.progress("2512.24601", 0.4), 0.4)
        self.assertEqual(library.progress("2512.24601", 0.2), 0.4)   # (only ever further: scrolling back up keeps it)
        self.assertEqual(library.progress("2512.24601", 7), 1.0)
        library.done(["2512.24601"])
        got = self.rows()
        self.assertIsNotNone(got["2512.24601"]["done"])
        self.assertIsNone(got["wiki-en-13460"]["done"])
        first = got["2512.24601"]["done"]
        library.done(["2512.24601"])   # (marked again: the day it was first done stays)
        self.assertEqual(self.rows()["2512.24601"]["done"], first)
        library.done(["2512.24601"], False)
        self.assertIsNone(self.rows()["2512.24601"]["done"])
        self.assertEqual(self.rows()["2512.24601"]["progress"], 1.0)

    def test_kept_through_a_delete_and_its_undo(self):
        library.done(["wiki-en-13460"])
        library.progress("wiki-en-13460", 0.5)
        kept = library.placement("wiki-en-13460")
        library.forget("wiki-en-13460")
        self.assertIsNone(self.rows()["wiki-en-13460"]["done"])
        library.remember("wiki-en-13460", kept)
        got = self.rows()["wiki-en-13460"]
        self.assertEqual((got["done"], got["progress"]), (kept["done"], 0.5))

    def test_a_hand_edited_file_is_read_safely(self):
        library.path().write_text(json.dumps({"done": {"2512.24601": "yesterday", "../x": 1}, "progress": {"2512.24601": 3}}), encoding="utf-8")
        got = self.rows()["2512.24601"]
        self.assertEqual((got["done"], got["progress"]), (None, 1.0))

    def test_bad_ids(self):
        with self.assertRaises(ValueError):
            library.done(["../etc"])
        with self.assertRaises(ValueError):
            library.progress("../etc", 0.5)


if __name__ == "__main__":
    unittest.main()
