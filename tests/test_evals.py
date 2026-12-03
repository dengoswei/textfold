"""The developer's bench for the AI features (evals/): the profile line every model call writes when TEXTFOLD_PROFILE
names a file, the task each caller's schema is told by, and the Ask bench run end to end with a fake model, its
variants, its scoring and its QASPER converter. No agent and no network.

Run from the repo root:
    python3 -m unittest discover tests
"""
import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textfold import agents, ladder, links, llm, notes, record, store, translate

from evals import ask, ask_variants, dataset, qasper
from evals.common import workspace

DATA = Path(__file__).resolve().parent.parent / "evals" / "data" / "ask-builtin.json"
SPEC = {"id": "claude/claude-code/haiku", "kind": "agent", "runtime": "claude-code", "model": "haiku", "effort": None}


def fake_once(prompt, schema, spec, timeout, system):
    """A model that cites the first paragraph it may, and a judge that finds every answer right."""
    keys = set(schema["properties"])
    if "verdict" in keys:
        return {"verdict": "correct", "abstained": False, "grounded": "yes", "reason": "ok"}, 0.001
    if keys == {"answer", "takeaway", "next"}:
        return {"answer": "It says so [[1]]. Mine [[?]]. Wrong [[999]].", "takeaway": "It says so.", "next": ["a?", "b?"]}, 0.002
    if keys == {"answer", "takeaway", "next", "need"}:   # (from the map: it asks for a section's words)
        return {"answer": "Not sure yet [[?]].", "takeaway": "Not sure.", "next": ["a?", "b?"], "need": ["§2", "§7", "§8", "§9"]}, 0.001
    return {}, None


class Profile(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TEXTFOLD_NO_MODELS", None)   # these tests replace the model with a stand-in

    def test_every_callers_schema_is_a_task(self):
        titles = {"type": "object", "properties": {"titles": {"type": "array"}}, "required": ["titles"]}   # (translate._titles)
        want = {"ladder": ladder.SCHEMA, "ladder-section": ladder.SECTION_SCHEMA, "links": links.SCHEMA,
                "translate": translate.SCHEMA, "translate-relevel": translate.RELEVEL_SCHEMA, "translate-titles": titles,
                "ask": notes.ASK_SCHEMA, "ask-map": notes.ASK_MAP_SCHEMA, "record-ask": record.ASK_SCHEMA, "record-digest": record.DIGEST_SCHEMA,
                "record-compose": record.COMPOSE_SCHEMA}
        for task, schema in want.items():
            self.assertEqual(llm.task_of(schema), task)
        self.assertEqual(llm.task_of(ask.JUDGE_SCHEMA), "other")

    def test_a_call_writes_a_line_cached_or_not_and_failed(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(llm, "_once", fake_once), \
                mock.patch.dict(os.environ, {"TEXTFOLD_PROFILE": f"{tmp}/p.jsonl"}):
            llm.call("Q?", notes.ASK_SCHEMA, SPEC, Path(tmp) / "c", system="S")
            llm.call("Q?", notes.ASK_SCHEMA, SPEC, Path(tmp) / "c", system="S")
            with mock.patch.object(llm, "_once", side_effect=RuntimeError("boom")), self.assertRaises(RuntimeError):
                llm.call("Other?", notes.ASK_SCHEMA, SPEC, Path(tmp) / "c", system="S")
            rows = [json.loads(x) for x in Path(f"{tmp}/p.jsonl").read_text().splitlines()]
        self.assertEqual([r["cached"] for r in rows], [False, True, False])
        self.assertEqual({r["task"] for r in rows}, {"ask"})
        self.assertEqual(rows[0]["cost"], 0.002)
        self.assertIn("boom", rows[2]["error"])
        self.assertGreater(rows[0]["reply_tokens"], 0)

    def test_the_same_call_made_twice_at_once_is_kept_by_both(self):
        import threading
        gate, real = threading.Barrier(2), os.replace

        def replace(a, b):   # (both replies written, then both moved: the order that lost one)
            gate.wait(timeout=5)
            real(a, b)
        errors = []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(llm, "_once", fake_once), \
                mock.patch.object(llm.os, "replace", replace):
            def one():
                try:
                    llm.call("Same?", notes.ASK_SCHEMA, SPEC, Path(tmp), system="S")
                except Exception as e:   # noqa: BLE001
                    errors.append(e)
            ts = [threading.Thread(target=one) for _ in range(2)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(errors, [])
            self.assertEqual([p.suffix for p in Path(tmp).iterdir()], [".json"])

    def test_without_the_variable_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(llm, "_once", fake_once), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TEXTFOLD_PROFILE", None)
            rec, cached = llm.call("Q?", notes.ASK_SCHEMA, SPEC, Path(tmp) / "c", system="S")
            self.assertFalse(cached)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["c"])


class Bench(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        for p in (mock.patch.object(store, "DATA", store.DATA), mock.patch.dict(os.environ, {}),
                  mock.patch.object(agents, "scan", lambda *a, **k: None),
                  contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):   # (the run's tables)
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        os.environ.pop("TEXTFOLD_NO_MODELS", None)
        os.environ.pop("TEXTFOLD_PROFILE", None)

    def args(self, **kw):
        a = dict(data=str(DATA), variants="current,lean", model="claude/claude-code/haiku", judge=None, fold=None, tags=None,
                 items=None, limit=None, repeat=1, jobs=2, timeout=60, force=False, dry_run=False, name="t", work=str(self.work))
        return argparse.Namespace(**{**a, **kw})

    def test_every_variant_builds_a_prompt_for_every_kind_of_question(self):
        workspace(self.work)
        data = dataset.load(DATA)
        pids = dataset.import_docs(data)
        docs = {d: dataset.doc_of(p) for d, p in pids.items()}
        for it in data["items"]:
            doc = docs[it["doc"]]
            note = {"id": "n-x", "anchor": dataset.anchor(doc, it)}
            if not it["gold"]["unanswerable"]:
                self.assertEqual(len(dataset.evidence_units(doc, it)), len(it["gold"]["evidence"]), it["id"])
            for name, fn in ask_variants.VARIANTS.items():
                asked = fn(doc, note, it["question"], "en")
                self.assertIn(it["question"], asked.text, (it["id"], name))
                self.assertTrue(asked.nums and asked.system, (it["id"], name))
                self.assertEqual(bool(asked.plan.get("map")), name.startswith("lean"), (it["id"], name))
        bcs = docs["bcs"]
        whole = {"id": "n-x", "anchor": {"on": "paper", "level": 4}}
        self.assertNotIn("one line per section", ask_variants.VARIANTS["full-no-outline"](bcs, whole, "What?", "en").text)
        self.assertIn("(none)", ask_variants.VARIANTS["lean-no-passages"](bcs, whole, "BCS LongReports", "en").text)

    def test_from_the_map_a_second_call_gives_what_the_first_asked_for(self):
        with mock.patch.object(llm, "_once", fake_once):
            out = ask.run(self.args(limit=2, variants="lean,lean-one-call"))
        rows = {r["variant"]: r for r in map(json.loads, (out / "results.jsonl").read_text().splitlines()) if r["item"] == "bcs-far-limit"}
        self.assertEqual((rows["lean"]["calls"], rows["lean"]["need"]), (2, 4))
        self.assertIn("It says so", rows["lean"]["answer"])          # (the second call's answer)
        self.assertEqual(rows["lean-one-call"]["calls"], 1)
        self.assertIn("Not sure yet", rows["lean-one-call"]["answer"])

    def test_a_run_asks_scores_judges_and_sums_up(self):
        with mock.patch.object(llm, "_once", fake_once):
            out = ask.run(self.args(limit=3, judge="claude/claude-code/sonnet"))
        rows = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), 6)
        r = rows[0]
        self.assertFalse(r.get("error"), r.get("error"))
        self.assertEqual((r["bad_cites"], r["unsure"], r["score"]), (1, 1, 1.0))
        self.assertTrue(r["cites"])
        summary = json.loads((out / "summary.json").read_text())
        self.assertEqual([v["variant"] for v in summary["variants"]], ["current", "lean"])
        self.assertEqual(summary["paired"][0]["vs"], "current")
        self.assertTrue((out / "summary.md").exists() and list((out / "prompts").iterdir()))
        with mock.patch.object(llm, "_once", side_effect=AssertionError("asked again")):   # (answers kept: nothing asked)
            ask.run(self.args(limit=3, judge="claude/claude-code/sonnet"))

    def test_a_dry_run_asks_nothing(self):
        with mock.patch.object(llm, "_once", side_effect=AssertionError("asked")):
            out = ask.run(self.args(dry_run=True, model=None))
        self.assertEqual(len((out / "results.jsonl").read_text().splitlines()), 32)


class Scoring(unittest.TestCase):
    def test_f1_and_language(self):
        self.assertEqual(ask.f1("the BM25 baseline", ["BM25 baseline"]), 1.0)
        self.assertLess(ask.f1("something else entirely", ["BM25 baseline"]), 0.1)
        self.assertGreater(ask._cjk_share("会：里程增加了12%"), 0.3)
        self.assertTrue(ask.ABSTAIN.search("The paper does not say which GPU."))
        self.assertTrue(ask.ABSTAIN.search("文中未提及货车品牌。"))
        self.assertFalse(ask.ABSTAIN.search("BCS reaches 48.7% exact match."))


class Qasper(unittest.TestCase):
    PAPER = {"title": "A *Title*", "abstract": "We do $x$ things.", "figures_and_tables": [{"caption": "Table 1: Scores."}],
             "full_text": [{"section_name": "Intro", "paragraphs": ["# not a heading", "Second."]},
                           {"section_name": "Intro ::: Sub", "paragraphs": ["Deeper."]}],
             "qas": [{"question": "Q1?", "question_id": "q1aaaaaaaa", "answers": [
                         {"answer": {"unanswerable": False, "extractive_spans": ["Second"], "yes_no": None, "free_form_answer": "",
                                     "evidence": ["Second."]}}]},
                     {"question": "Q2?", "question_id": "q2aaaaaaaa", "answers": [
                         {"answer": {"unanswerable": False, "extractive_spans": [], "yes_no": True, "free_form_answer": "",
                                     "evidence": ["FLOAT SELECTED: Table 1: Scores."]}}]},
                     {"question": "Q3?", "question_id": "q3aaaaaaaa", "answers": [
                         {"answer": {"unanswerable": True, "extractive_spans": [], "yes_no": None, "free_form_answer": "", "evidence": []}},
                         {"answer": {"unanswerable": True, "extractive_spans": [], "yes_no": None, "free_form_answer": "", "evidence": []}},
                         {"answer": {"unanswerable": False, "extractive_spans": ["x"], "yes_no": None, "free_form_answer": "", "evidence": ["Deeper."]}}]}]}

    def test_a_paper_and_its_questions(self):
        md = qasper.markdown(self.PAPER)
        self.assertIn("## Intro\n\n\\# not a heading", md)
        self.assertIn("### Sub\n\nDeeper.", md)
        self.assertIn("$x$", md)   # (a formula stays a formula)
        self.assertIn("## Figures and tables\n\nTable 1: Scores.", md)
        items = qasper.items_of("p1", self.PAPER)
        self.assertEqual([it["question"] for it in items], ["Q1?", "Q3?"])   # (Q2's evidence is a table alone)
        self.assertEqual(items[1]["gold"], {"answers": ["x"], "unanswerable": True, "evidence": []})
        self.assertEqual(items[1]["tags"][1], "unanswerable")
        self.assertEqual(len(qasper.items_of("p1", self.PAPER, floats=True)), 3)


if __name__ == "__main__":
    unittest.main()
