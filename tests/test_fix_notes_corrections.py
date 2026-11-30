"""A correction of a translation saved while the language is generated again (minutes of model calls) is not written
over by what the generation read before: its sentences are in the translation the generation writes, and a paragraph
it marked to have its levels written again stays marked. And a correction that could not be kept with the notes leaves
the translation as it was, rather than shown until it is made again. The model is a stand-in (test_translation_edit).

Run from the repo root:
    python3 -m pytest tests/test_fix_notes_corrections.py
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textfold import corrections, llm, local, notes, pipeline, store, translate
from test_translation_edit import CFG, TEXT, Model

FIRST = "折叠句1：⟦a2 the method⟧读者。"
SECOND = "折叠句0：读者。\n折叠句1：读者。"   # (the second paragraph, its first line)


class DuringGeneration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        p = mock.patch.object(store, "DATA", self.tmp / "data")
        p.start()
        self.addCleanup(p.stop)
        self.pid = local.import_text(TEXT)
        doc = store.assemble(self.pid)
        with mock.patch.object(llm, "call", Model()):
            translate.build(doc, "zh", CFG, self.tmp / "cache", jobs=1, log=lambda *a: None)
        store.save_en(doc, "fake/levels")
        store.save_tr(doc, "zh", store.read(self.pid, "en")["version"], "fake/translator")
        self.units = [uid for c in doc["chunks"] for uid in c["units"] if "zh" in doc["units"][uid].get("tr", {})]

    def said(self, uid):
        return translate.said(corrections._doc(self.pid, "zh")[0]["units"][uid]["tr"]["zh"])["sentences"]

    def saving(self, old, new, relevel=False):
        """A model that, the first time it is called, has the reader save a correction meanwhile."""
        model, done = Model(), []

        def call(*a, **k):
            if not done:
                done.append(True)
                corrections.save(self.pid, "zh", corrections.text_of(self.pid, "zh")["text"].replace(old, new, 1), relevel=relevel)
            return model(*a, **k)
        return call

    def test_a_correction_saved_while_translated_again_stays_marked(self):
        with mock.patch.object(llm, "call", self.saving(FIRST, "他们错过了 ⟦a2⟧ 的论证。", relevel=True)):
            pipeline.generate(self.pid, "zh", CFG, force=True, jobs=1)
        self.assertEqual(self.said(self.units[0])[1], "他们错过了 ⟦a2⟧ 的论证。")
        self.assertEqual(store.read(self.pid, "tr-zh").get("relevel"), [self.units[0]])

    def test_a_correction_saved_while_levels_are_written_again_is_kept(self):
        text = corrections.text_of(self.pid, "zh")["text"].replace(FIRST, "他们错过了 ⟦a2⟧ 的论证。", 1)
        corrections.save(self.pid, "zh", text, relevel=True)
        with mock.patch.object(llm, "call", self.saving(SECOND, "第二段改过。\n折叠句1：读者。")):
            pipeline.generate(self.pid, "zh", CFG, jobs=1)   # (the first paragraph's levels written again, meanwhile the second corrected)
        self.assertEqual(self.said(self.units[1])[0], "第二段改过。")
        self.assertEqual(self.said(self.units[0])[1], "他们错过了 ⟦a2⟧ 的论证。")
        self.assertNotIn("relevel", store.read(self.pid, "tr-zh"))

    def test_a_correction_not_kept_with_the_notes_leaves_the_translation(self):
        before = store.read(self.pid, "tr-zh")
        text = corrections.text_of(self.pid, "zh")["text"].replace(FIRST, "他们错过了 ⟦a2⟧ 的论证。", 1)
        with mock.patch.object(notes, "correct", side_effect=OSError("disk full")), self.assertRaises(OSError):
            corrections.save(self.pid, "zh", text)
        self.assertEqual(store.read(self.pid, "tr-zh"), before)
        self.assertEqual(corrections.kept(self.pid, "zh"), {})


if __name__ == "__main__":
    unittest.main()
