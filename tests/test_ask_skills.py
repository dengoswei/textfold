"""Verify the Codex protocol boundary without calling a model."""
import contextlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from textfold import agents, codex_skills

# a Codex app-server that stands in for one: a line that is not the protocol's first, then its replies as mode says
# (ok; fail: the turn fails; hang: no turn ever ends; die: it says why on stderr and ends; refuse: no effort "none")
SERVER = r"""
import json, sys, time
mode, log = sys.argv[1], sys.argv[2]
open(log, "a").write(json.dumps(sys.argv[3:]) + "\n")
print("WARNING: codex_core: something it logs", flush=True)
def say(m):
    print(json.dumps(m), flush=True)
for line in sys.stdin:
    m = json.loads(line)
    open(log, "a").write(line)
    k, i = m.get("method"), m.get("id")
    if k == "initialize":
        if mode == "die":
            sys.stderr.write("Error: not signed in, run codex login\n")
            sys.exit(1)
        say({"id": i, "result": {}})
    elif k == "skills/list":
        say({"id": i, "result": {"data": [{"skills": [{"name": "s", "path": "/s", "enabled": True}, {"name": "t"}]}]}})
    elif k == "thread/start":
        say({"id": i, "result": {"thread": {"id": "th"}}})
    elif k == "turn/start":
        if mode == "refuse" and m["params"].get("effort") == "none":
            say({"id": i, "error": {"code": -32600, "message": "unknown variant `none` for reasoning effort"}})
            continue
        say({"id": i, "result": {"turn": {"id": "tu"}}})
        if mode == "hang":
            time.sleep(60)
        say({"method": "item/completed", "params": {"threadId": "th", "turnId": "tu",
             "item": {"type": "agentMessage", "text": '{"answer": "done"}'}}})
        say({"method": "turn/completed", "params": {"threadId": "th", "turn": {"id": "tu",
             "status": "failed" if mode == "fail" else "completed", "error": {"message": "model overloaded"}}}})
"""


class AskSkills(unittest.TestCase):
    def setUp(self):
        codex_skills.forget()
        self.addCleanup(codex_skills.forget)
        self.lists = 0
        self.rows = [{"name": "same", "path": path, "enabled": enabled, "description": "a skill"}
                     for path, enabled in [("/first", True), ("/second", True), ("/disabled", False)]]
        self.requests = {}

        def request(number, method, params):
            self.requests[method] = params
            if method == "skills/list":
                self.lists += 1
                return {"data": [{"skills": self.rows}]}
            if method == "thread/start":
                return {"thread": {"id": "thread"}}
            if method == "turn/start":
                return {"turn": {"id": "turn"}}
            self.fail(method)

        events = iter([
            {"method": "item/completed", "params": {"threadId": "thread", "turnId": "turn",
             "item": {"type": "agentMessage", "text": '{"answer":"done"}'}}},
            {"method": "turn/completed", "params": {"threadId": "thread",
             "turn": {"id": "turn", "status": "completed"}}},
        ])
        connection_patch = patch.object(codex_skills, "connection",
            return_value=contextlib.nullcontext(("/scratch", request, lambda: next(events))))
        connection_patch.start()
        self.addCleanup(connection_patch.stop)

    def ask(self, **skill):
        return codex_skills.answer({"model": "local", "skill": skill}, "question", {"type": "object"}, "reading", 10)

    def test_catalog_refresh_and_selected_path(self):
        self.assertEqual(len(codex_skills.list_enabled({})), 2)
        self.rows.append({"name": "new", "path": "/new", "enabled": True, "description": "newly installed"})
        self.assertNotIn("new", [s["name"] for s in codex_skills.list_enabled({})])   # (the list kept)
        self.assertIn("new", [s["name"] for s in codex_skills.list_enabled({}, refresh=True)])
        self.assertTrue(self.requests["skills/list"]["forceReload"])
        self.assertEqual(self.ask(name="same", path="/second"), {"answer": "done"})
        self.assertEqual(self.requests["turn/start"]["input"][1], {"type": "skill", "name": "same", "path": "/second"})
        self.assertEqual(self.requests["thread/start"]["sandbox"], "read-only")

    def test_disabled_unknown_or_ambiguous_selection_never_starts_a_turn(self):
        for skill in [{"name": "same"}, {"name": "same", "path": "/disabled"}, {"name": "same", "path": "/other"}]:
            with self.subTest(skill=skill), self.assertRaises(ValueError):
                self.ask(**skill)
        self.assertNotIn("turn/start", self.requests)

    def test_the_menu_uses_the_cache_and_a_question_revalidates(self):
        codex_skills.list_enabled({})
        codex_skills.list_enabled({})
        self.assertEqual(self.lists, 1)   # (the menu opened again: Codex not started again)
        self.assertEqual(self.ask(name="same", path="/first"), {"answer": "done"})
        self.assertEqual(self.lists, 2)
        self.assertEqual(self.requests["turn/start"]["input"][1]["path"], "/first")

    def test_a_skill_disabled_after_the_menu_opened_does_not_start_a_turn(self):
        codex_skills.list_enabled({})
        next(row for row in self.rows if row.get("path") == "/first")["enabled"] = False
        with self.assertRaises(ValueError):
            self.ask(name="same", path="/first")
        self.assertNotIn("turn/start", self.requests)
        self.assertNotIn("/first", [row["path"] for row in codex_skills.list_enabled({})])

    def test_a_skill_installed_since_is_found_by_listing_again(self):
        codex_skills.list_enabled({})
        self.rows.append({"name": "new", "path": "/new", "enabled": True, "description": "newly installed"})
        self.assertEqual(self.ask(name="new", path="/new"), {"answer": "done"})
        self.assertEqual(self.lists, 2)
        self.assertIn("new", [s["name"] for s in codex_skills.list_enabled({})])   # (and kept)

    def test_an_old_list_is_given_and_looked_up_again_behind_it(self):
        codex_skills.list_enabled({})
        self.rows.append({"name": "new", "path": "/new", "enabled": True, "description": "newly installed"})
        with patch.object(codex_skills, "TTL", -1):
            self.assertNotIn("new", [s["name"] for s in codex_skills.list_enabled({})])
            for _ in range(100):
                if "new" in [s["name"] for s in (codex_skills._cache.get((None, None)) or (0, []))[1]]:
                    break
                time.sleep(.02)
        self.assertIn("new", [s["name"] for s in codex_skills.list_enabled({})])

    def test_one_lookup_at_a_time(self):
        gate, started = threading.Event(), threading.Event()
        real = codex_skills.catalog

        def slow(request, cwd, reload=True):
            started.set()
            gate.wait(5)
            return real(request, cwd, reload)
        got = []
        with patch.object(codex_skills, "catalog", slow):
            first = threading.Thread(target=lambda: got.append(codex_skills.list_enabled({})))
            first.start()
            started.wait(5)
            second = threading.Thread(target=lambda: got.append(codex_skills.list_enabled({})))
            second.start()
            time.sleep(.1)
            gate.set()
            first.join(5)
            second.join(5)
        self.assertEqual(self.lists, 1)
        self.assertEqual(got[0], got[1])

    def test_a_skill_without_its_keys_is_left_out(self):
        self.rows[:] = [{"name": "bare"}, {"name": "on", "enabled": True}, "not a skill"]
        self.assertEqual(codex_skills.list_enabled({}), [{"name": "on", "description": None, "path": None}])


class AppServer(unittest.TestCase):
    """The connection itself, to a stand-in for Codex's app-server."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "server.py").write_text(SERVER, encoding="utf-8")
        self.log = self.tmp / "log.txt"
        codex_skills.forget()
        self.addCleanup(codex_skills.forget)

    def ask(self, mode, effort=None, timeout=20):
        cmd = [sys.executable, str(self.tmp / "server.py"), mode, str(self.log)]
        with patch.object(agents, "path_of", lambda r: "/codex"), patch.object(agents, "argv", lambda p: cmd), \
             patch.object(agents, "child_env", lambda: dict(os.environ)):
            return codex_skills.answer({"runtime": "codex", "model": "m", "skill": {"name": "s"}, "effort": effort},
                                       "question", {"type": "object", "required": ["answer"]}, "reading", timeout)

    def sent(self):
        rows = [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]
        return rows[0], [r for r in rows[1:] if isinstance(r, dict)]

    def test_a_line_that_is_not_json_is_passed_over(self):
        self.assertEqual(self.ask("ok"), {"answer": "done"})
        args, _ = self.sent()
        self.assertEqual(args, [*agents.CODEX_LEAN, "app-server"])   # (lean, as every other start of Codex)

    def test_a_question_revalidates_in_its_own_connection(self):
        cmd = [sys.executable, str(self.tmp / "server.py"), "ok", str(self.log)]
        with patch.object(agents, "path_of", lambda r: "/codex"), patch.object(agents, "argv", lambda p: cmd), \
             patch.object(agents, "child_env", lambda: dict(os.environ)):
            self.assertEqual([x["name"] for x in codex_skills.list_enabled({"runtime": "codex"})], ["s"])
        self.assertEqual(self.ask("ok"), {"answer": "done"})
        _, rows = self.sent()
        self.assertEqual([r["method"] for r in rows if r.get("method") in {"skills/list", "turn/start"}],
                         ["skills/list", "skills/list", "turn/start"])

    def test_off_is_none_and_low_where_none_is_refused(self):
        self.assertEqual(self.ask("refuse", "off"), {"answer": "done"})
        _, rows = self.sent()
        self.assertEqual([r["params"].get("effort") for r in rows if r.get("method") == "turn/start"], ["none", "low"])

    def test_a_failed_turn_says_why(self):
        with self.assertRaisesRegex(RuntimeError, "model overloaded"):
            self.ask("fail", "off")
        _, rows = self.sent()
        self.assertEqual(len([r for r in rows if r.get("method") == "turn/start"]), 1)   # (not asked again at "low")

    def test_its_own_words_when_it_ends(self):
        with self.assertRaisesRegex(RuntimeError, "closed the skill connection: Error: not signed in"):
            self.ask("die")

    def test_the_timeout(self):
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            self.ask("hang", timeout=3)
