"""A PDF dropped on the pane (pdf.keep) and one being downloaded (pdf.path) for the same paper: one after the other,
under the same lock, each through a temporary file of its own, so neither writes into the other's half-written file.
No network: the download is a stand-in.

Run from the repo root:
    python3 -m pytest tests/test_fix_notes_pdf.py
"""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from textfold import atomic, pdf, store

PID = "2512.24601"


class KeepAndFetch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(store, "DATA", Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)
        self.d = store.pdir(PID)
        self.d.mkdir(parents=True)
        (self.d / "meta.json").write_text(json.dumps({"title": "A paper"}), encoding="utf-8")

    def test_a_pdf_dropped_while_one_downloads_is_the_one_kept(self):
        fetching, release = threading.Event(), threading.Event()

        def download(*a, **k):
            fetching.set()
            release.wait(5)
            return b"%PDF-downloaded", None
        with mock.patch.object(pdf, "urlread", side_effect=download):
            t = threading.Thread(target=pdf.path, args=(PID,))
            t.start()
            self.assertTrue(fetching.wait(5))
            dropped = threading.Thread(target=pdf.keep, args=(PID, b"%PDF-dropped"))
            dropped.start()
            dropped.join(0.2)
            self.assertTrue(dropped.is_alive())   # (waits for the download under way)
            release.set()
            t.join(5)
            dropped.join(5)
        self.assertEqual((self.d / "source.pdf").read_bytes(), b"%PDF-dropped")
        self.assertEqual(sorted(f.name for f in self.d.iterdir()), ["meta.json", "source.pdf"])

    def test_written_through_a_temporary_file_of_its_own(self):
        with mock.patch.object(atomic, "write_bytes", wraps=atomic.write_bytes) as w:
            self.assertTrue(pdf.keep(PID, b"%PDF-mine"))
        w.assert_called_once_with(self.d / "source.pdf", b"%PDF-mine")
        self.assertFalse(pdf.keep(PID, b"not a pdf"))
        self.assertEqual((self.d / "source.pdf").read_bytes(), b"%PDF-mine")


if __name__ == "__main__":
    unittest.main()
