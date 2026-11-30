"""A translation reply of a shape not foreseen (a sentence null, a takeaway a list, titles not a list) stopped the whole
translation, and the reply stayed in the cache, so every rerun failed the same way. Now its fields are read as text
where they can be, a paragraph that still cannot be read is a gap (asked again), and the reply is forgotten. No network.

Run from the repo root:
    python3 -m unittest discover tests
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textfold import llm, local, store, translate
from tests.test_translation_gaps import CFG, TEXT, Model


class Odd(Model):
    """The model of test_translation_gaps, its first reply for the Method section odd: a sentence null and a
    takeaway a list (once), or (broken) a unit whose sentences cannot be read at all."""
    def __init__(self, broken=False, **kw):
        super().__init__(**kw)
        self.broken, self.done = broken, False

    def __call__(self, prompt, schema, model, cache_dir, force=False, timeout=900, system=None):
        rec, cached = super().__call__(prompt, schema, model, cache_dir, force, timeout, system)
        if "titles" in schema["properties"]:
            return rec, cached
        if self.asked[-1][0] == "Method" and not self.done:
            self.done = True
            u = rec["out"]["units"][0]
            u["sentences"][0] = None
            u["takeaway"] = ["这一段", "的要点"]
            rec["out"]["section"]["title"] = ["节", "Method"]
            if self.broken:
                u["sentences"] = [object()]
        return rec, cached


class OddReplies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        p = mock.patch.object(store, "DATA", self.tmp / "data")
        p.start()
        self.addCleanup(p.stop)
        self.pid = local.import_text(TEXT)
        (self.tmp / "replies").mkdir()

    def build(self, model):
        doc = store.assemble(self.pid)
        logs = []
        with mock.patch.object(llm, "call", model):
            translate.build(doc, "zh", CFG, self.tmp / "cache", jobs=1, log=logs.append)
        return doc, logs

    def test_fields_of_another_type_are_read_as_text(self):
        doc, _ = self.build(Odd())
        self.assertEqual(translate.gaps(doc, "zh"), [])
        c = next(c for c in doc["chunks"] if c["title"] == "Method")
        self.assertEqual(c["tr"]["zh"]["title"], "节 Method")

    def test_a_paragraph_that_cannot_be_read_is_a_gap_and_its_reply_forgotten(self):
        model = Odd(broken=True, cache=self.tmp / "replies")
        with mock.patch.object(translate, "assemble", side_effect=self._assemble):
            doc, logs = self.build(model)
        self.assertEqual(translate.gaps(doc, "zh"), [])   # (asked again at once, and answered)
        self.assertEqual([s for s, _ in model.asked].count("Method"), 2)
        self.assertTrue(any("could not read" in x for x in logs))
        first = [i for i, (s, _) in enumerate(model.asked, 1) if s == "Method"][0]
        self.assertFalse((self.tmp / "replies" / f"{first}.json").exists())   # (forgotten: not read back next time)

    _real = staticmethod(translate.assemble)

    def _assemble(self, u, o, *a):
        if any(not isinstance(z, (str, type(None))) and not isinstance(z, list) for z in o.get("sentences") or []):
            raise TypeError("a sentence that is not one")
        return self._real(u, o, *a)

    def test_titles_not_a_list(self):
        doc = store.assemble(self.pid)
        doc["meta"].setdefault("titles", {})
        rec = {"out": {"titles": "Einleitung"}, "file": str(self.tmp / "replies" / "t.json")}
        Path(rec["file"]).write_text("{}", encoding="utf-8")
        with mock.patch.object(llm, "call", return_value=(rec, False)):
            translate._titles(doc, "zh", CFG, self.tmp / "cache", False, lambda *a: None)
        self.assertFalse(Path(rec["file"]).exists())

    def test_text_of(self):
        self.assertEqual(translate.text_of(None), "")
        self.assertEqual(translate.text_of(["a", ["b"], 3]), "a b 3")
        self.assertEqual(translate.text_of({"x": 1}), "")


if __name__ == "__main__":
    unittest.main()
