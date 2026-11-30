"""The library on disk as the server reads and writes it: a layer's name never a path, a translation's language one of
langs.py's; library.json that does not read set aside rather than saved over; a paper deleted keeps its place in the
library when it could not be moved; the list without the one paper whose folder does not read, and without reading
again the papers that have not changed; a page's data that nothing in it can end; the reader's page drawn again when
its meta.json changes, and only the last few kept. In a data folder of its own; no model is called.

Run from the repo root:
    python3 -m unittest discover tests
"""
import json
import os
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from textfold import build, library, local, server, store

TEXT = "# A diary\n\nWhat the house did in the cold week.\n\n## Monday\n\nThe heat pump ran all night.\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        for p in (mock.patch.object(store, "DATA", Path(self.tmp.name)), mock.patch.object(server.models, "load_settings", return_value={})):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def paper(self, title="A diary"):
        return local.import_text(TEXT.replace("A diary", title), "diary.md")


class Layers(Base):
    def test_a_layer_is_a_file_name(self):
        pid = self.paper()
        for name in ("../meta", "tr-../../x", "tr-de/x", "tr-de\\x", "", "tr-de.json", "a" * 41):
            with self.assertRaises(ValueError, msg=name):
                store.read(pid, name)
            with self.assertRaises(ValueError, msg=name):
                store.write(pid, name, {})
        store.write(pid, "tr-zh-Hant", {"x": 1})
        self.assertEqual(store.read(pid, "tr-zh-Hant"), {"x": 1})

    def test_written_whole_by_writers_at_once(self):
        pid, errors = self.paper(), []

        def one(i):
            try:
                for k in range(30):
                    store.write(pid, "tr-de", {"i": i, "k": k, "pad": "x" * 2000})
            except Exception as e:
                errors.append(e)
        threads = [threading.Thread(target=one, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(store.read(pid, "tr-de")["k"], 29)
        self.assertEqual([f.name for f in (store.pdir(pid) / "layers").iterdir() if f.suffix != ".json"], [])

    def test_a_translation_gone_while_it_is_assembled(self):
        pid = self.paper()
        with mock.patch.object(store, "languages", return_value=["fr"]):   # (listed, then deleted before it was read)
            doc = store.assemble(pid)
        self.assertEqual(doc["meta"]["translated"], [])


class Library(Base):
    def test_a_file_that_does_not_read_is_set_aside(self):
        f = library.path()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text('{"folders": [{"id": "f-1", "name": "Thesis"}], "of": {"2401.00001": "f-1"', encoding="utf-8")
        self.assertEqual(library.load()["folders"], [])
        bad = [g for g in f.parent.iterdir() if g.name.startswith("library.json.bad-")]
        self.assertEqual(len(bad), 1)
        self.assertIn('"Thesis"', bad[0].read_text(encoding="utf-8"))   # (kept, to be put right)
        library.opened("2401.00001")
        self.assertIn("2401.00001", json.loads(f.read_text(encoding="utf-8"))["opened"])
        f.write_text("[]", encoding="utf-8")   # (JSON, but not a library)
        self.assertEqual(library.load()["folders"], [])
        self.assertEqual(len([g for g in f.parent.iterdir() if g.name.startswith("library.json.bad-")]), 2)

    def test_a_file_that_cannot_be_read_now_is_not_saved_over(self):
        f = library.path()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text('{"folders": [{"id": "f-1", "name": "Thesis"}]}', encoding="utf-8")
        with mock.patch.object(store, "read_text", side_effect=PermissionError(13, "in use")):
            with self.assertRaises(PermissionError):
                library.opened("2401.00001")
        self.assertEqual(json.loads(f.read_text(encoding="utf-8")), {"folders": [{"id": "f-1", "name": "Thesis"}]})
        self.assertEqual([g.name for g in f.parent.iterdir() if g.name.startswith("library.json")], ["library.json"])


class FakeJobs:
    items = {}

    def list(self):
        return []


class Server(Base):
    def setUp(self):
        super().setUp()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(FakeJobs()))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def call(self, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.httpd.server_port}{path}", data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_a_language_that_is_not_one(self):
        pid = self.paper()
        bad = "../../../evil"
        self.assertEqual(self.call(f"/api/translation/{pid}?lang={bad}")[0], 400)
        self.assertEqual(self.call("/api/translation", {"id": pid, "lang": bad, "text": "x"})[0], 400)
        with mock.patch.object(server.pdfdoc, "source_of", return_value=Path("x.pdf")), \
                mock.patch.object(server.engine, "tier_for", side_effect=lambda f, t: t), mock.patch.object(server.engine, "where", return_value="e"):
            self.assertEqual(self.call("/api/convert", {"paper": "pdf-0123456789abcdef", "lang": bad})[0], 400)
        self.assertFalse((store.pdir(pid).parent.parent / "evil.json").exists())

    def test_a_paper_that_could_not_be_moved_keeps_its_place(self):
        pid = self.paper()
        folder = library.change({"op": "new", "name": "Thesis", "papers": [pid]})["folders"][0]["id"]
        library.name(pid, "Smith 2024")
        with mock.patch.object(store, "trash", side_effect=OSError("in use")):
            self.assertEqual(self.call("/api/papers/delete", {"paper": pid})[0], 500)
        self.assertEqual((library.load()["of"].get(pid), library.name_of(pid)), (folder, "Smith 2024"))
        self.assertEqual(self.call("/api/papers/delete", {"paper": pid})[0], 200)
        self.assertNotIn(pid, library.load()["of"])
        code, got = self.call("/api/papers/restore", {"papers": [pid]})
        self.assertEqual((code, got["restored"], library.load()["of"].get(pid), library.name_of(pid)), (200, [pid], folder, "Smith 2024"))


class Papers(Base):
    def test_one_folder_that_does_not_read_is_left_out(self):
        good, bad = self.paper("Good"), self.paper("Bad")
        (store.pdir(bad) / "meta.json").write_text('{"title": "Ba', encoding="utf-8")
        self.assertEqual([p["id"] for p in store.papers()], [good])

    def test_a_paper_not_changed_is_not_read_again(self):
        a, b = self.paper("One"), self.paper("Two")
        store.write(a, "tr-de", {"version": "v", "base": "", "units": {}, "chunks": {}, "title": "Eins"})
        first = store.papers()
        store._ROWS.clear()
        self.assertEqual(store.papers(), first)   # (the rows as read anew)
        with mock.patch.object(store, "read", wraps=store.read) as read:
            self.assertEqual(store.papers(), first)
            self.assertFalse(read.called)
            store.write(a, "tr-de", {"version": "w", "base": "", "units": {}, "chunks": {}, "title": "Erstens"})
            rows = {p["id"]: p for p in store.papers()}
        self.assertEqual(rows[a]["titles"], {"de": "Erstens"})
        self.assertEqual({c.args[0] for c in read.call_args_list}, {a})   # (only the paper that changed)
        notes = store.pdir(b) / "notes.json"
        notes.write_text(json.dumps({"notes": [{"id": "n1"}]}), encoding="utf-8")
        self.assertEqual({p["id"]: p["notes"] for p in store.papers()}[b], 1)
        meta = json.loads((store.pdir(b) / "meta.json").read_text(encoding="utf-8"))
        meta["title"] = "Two, retitled"
        (store.pdir(b) / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        self.assertEqual({p["id"]: p["title"] for p in store.papers()}[b], "Two, retitled")


class Pages(Base):
    def test_nothing_in_the_data_ends_its_block(self):
        title = "<!--<script>a</script>&  "
        doc = {"meta": {"title": title}, "atoms": {}, "units": {}, "chunks": [], "blocks": [], "bib": [], "edges": [], "alias": {}}
        out = build.payload(doc, True)
        for c in "<>&  ":
            self.assertNotIn(c, out)
        self.assertEqual(json.loads(out)["meta"]["title"], title)
        with mock.patch.object(server, "app_boot", return_value={"papers": [{"title": title}]}):
            page = server.landing_page(None)
        boot = re.search(r'<script id="boot"[^>]*>(.*?)</script>', page, re.S).group(1)
        self.assertEqual(json.loads(boot)["papers"][0]["title"], title)

    def test_drawn_again_when_its_meta_changes(self):
        pid = self.paper("First title")
        server.PAGES.clear()
        self.assertIn("<title>First title</title>", server.reader_page(pid))
        mf = store.pdir(pid) / "meta.json"
        meta = json.loads(mf.read_text(encoding="utf-8"))
        meta["title"] = "The title from Zotero"   # (as zotero.apply writes it, nothing else told)
        mf.write_text(json.dumps(meta), encoding="utf-8")
        st = mf.stat()
        os.utime(mf, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        self.assertIn("<title>The title from Zotero</title>", server.reader_page(pid))

    def test_only_the_last_few_kept(self):
        server.PAGES.clear()
        with mock.patch.object(server, "assembled", return_value={}), mock.patch.object(server.build, "page", side_effect=lambda d, app: "page"):
            pids = [f"2401.{i:05d}" for i in range(server.PAGES_KEPT + 4)]
            for pid in pids:
                server.reader_page(pid)
            server.reader_page(pids[5])   # (opened again: the newest)
        self.assertEqual(len(server.PAGES), server.PAGES_KEPT)
        self.assertEqual(list(server.PAGES)[-1], pids[5])
        self.assertNotIn(pids[0], server.PAGES)
        server.PAGES.clear()


if __name__ == "__main__":
    unittest.main()
