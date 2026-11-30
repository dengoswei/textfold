"""A model's call, where it went wrong: a reply's JSON after a reasoning model's thoughts or before prose of its own; a
reply cut off at its length limit; a reasoning level dropped only where it was refused, not after a timeout or a rate
limit (each would fail again, at twice the cost); Claude Code asked again with the user's settings only where it could
not sign in. And the processes a call starts: a timeout without a stop ends an agent's whole tree, as Stop ends a step
of the PDF engine's; the settings written whole, readable by their owner alone, a broken file kept aside. No model,
no network.

Run from the repo root:
    python3 -m unittest discover tests
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from textfold import agents, engine, llm, llm_openai, models

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}

TREE = '''\
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
open(sys.argv[1], "w").write(str(child.pid))
print("started", flush=True)
time.sleep(60)
'''


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:   # (a zombie, ended but not reaped by its parent, counts as ended)
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except OSError:
        return True


class ReplyJSON(unittest.TestCase):
    def test_its_object_wherever_it_stands(self):
        for text in ('<think>Maybe {"ok": false} or {x}?</think>\n{"ok": true}',
                     'Just the closing tag: {"a"}</think>{"ok": true}',
                     '```json\n{"ok": true}\n```\nI hope that helps {see above}.',
                     '{"ok": true}\n\nNote: {"ok"} is the key.'):
            with self.subTest(text=text):
                self.assertEqual(llm_openai.json_of(text, SCHEMA), {"ok": True})

    def test_an_object_missing_a_key_is_read_as_before(self):
        self.assertEqual(llm_openai.json_of('{"other": 1}', SCHEMA), {"other": 1})
        with self.assertRaisesRegex(RuntimeError, "no JSON in reply"):
            llm_openai.json_of("no object here", SCHEMA)

    def test_claude_code_s_result_when_it_has_no_structured_output(self):
        got = {"type": "result", "result": '<think>{x}</think>{"ok": true} and {more}', "total_cost_usd": 0}
        run = lambda cmd, **kw: SimpleNamespace(returncode=0, stdout=json.dumps(got), stderr="")  # noqa: E731
        with mock.patch.object(agents, "path_of", lambda r: "/bin/claude"), mock.patch.object(agents, "argv", lambda p: [p]), \
             mock.patch.object(agents, "run", run), mock.patch.object(agents, "child_env", lambda: {}):
            self.assertEqual(llm._claude("p", SCHEMA, "m", None, 60), ({"ok": True}, 0))


class CutOff(unittest.TestCase):
    def call(self, d):
        with mock.patch.object(llm_openai, "_post", return_value=d):
            return llm_openai.call("p", SCHEMA, {"model": "m", "base": "https://example.invalid/v1"}, "s", 30)

    def test_a_reply_at_its_length_limit_says_so(self):
        d = {"choices": [{"message": {"content": '{"ok": tr'}, "finish_reason": "length"}]}
        with self.assertRaisesRegex(RuntimeError, "cut off at max_tokens"):
            self.call(d)

    def test_a_streamed_reply_keeps_its_finish_reason(self):
        raw = b'data: {"choices": [{"delta": {"content": "{\\"ok\\""}}]}\n' \
              b'data: {"choices": [{"delta": {}, "finish_reason": "length"}]}\ndata: [DONE]\n'
        self.assertTrue(llm_openai.cut_off(llm_openai._events(raw)))

    def test_a_whole_reply(self):
        self.assertEqual(self.call({"choices": [{"message": {"content": '<think>{</think>{"ok": true}'},
                                                 "finish_reason": "stop"}]}), ({"ok": True}, None))


class LevelDropped(unittest.TestCase):
    def test_what_counts_as_refused(self):
        refused = [RuntimeError("Anthropic API error 400: thinking is not supported"),
                   RuntimeError("x: HTTP 400 {\"error\": \"bad\"}"),
                   RuntimeError("claude -p exited 1: error: option '--effort <level>' argument 'max' is invalid"),
                   RuntimeError("codex exec exited 2: unknown variant `xhigh`")]
        not_refused = [subprocess.TimeoutExpired(["claude"], 900), RuntimeError("Anthropic API: rate limited, try again"),
                       RuntimeError("x: HTTP 429 Too Many Requests"), RuntimeError("Anthropic API: the key was rejected"),
                       RuntimeError("x: HTTP 401 invalid api key"), RuntimeError("x: timed out"),
                       RuntimeError("no JSON in reply"), RuntimeError("claude -p error: Not logged in · Please run /login")]
        for e in refused:
            self.assertTrue(llm.level_refused(e), e)
        for e in not_refused:
            self.assertFalse(llm.level_refused(e), e)

    def calls(self, error):
        asked = []

        def once(prompt, schema, spec, timeout, system):
            asked.append(spec.get("effort"))
            if spec.get("effort"):
                raise error
            return {"ok": True}, 0
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(llm, "_once", once), mock.patch.dict(os.environ):
            os.environ.pop("TEXTFOLD_NO_MODELS", None)
            try:
                llm.call("p", SCHEMA, {"kind": "api", "id": "x", "effort": "high"}, Path(tmp))
            except Exception:
                pass
        return asked

    def test_asked_again_only_where_refused(self):
        self.assertEqual(self.calls(RuntimeError("x: HTTP 400 reasoning_effort is not supported")), ["high", None])
        self.assertEqual(self.calls(subprocess.TimeoutExpired(["codex"], 900)), ["high"])
        self.assertEqual(self.calls(RuntimeError("x: HTTP 429 rate limited")), ["high"])


class ClaudeSignIn(unittest.TestCase):
    def runs(self, said):
        cmds = []

        def run(cmd, **kw):
            cmds.append(cmd)
            return SimpleNamespace(returncode=1, stdout="", stderr=said)
        with mock.patch.object(agents, "path_of", lambda r: "/bin/claude"), mock.patch.object(agents, "argv", lambda p: [p]), \
             mock.patch.object(agents, "run", run), mock.patch.object(agents, "child_env", lambda: {}):
            with self.assertRaises(RuntimeError):
                llm._claude("p", SCHEMA, "m", None, 60)
        return cmds

    def test_with_the_user_settings_only_to_sign_in(self):
        signin = self.runs("Invalid API key · Please run /login")
        self.assertEqual(len(signin), 2)
        self.assertIn("--setting-sources", signin[0])
        self.assertNotIn("--setting-sources", signin[1])
        self.assertEqual(len(self.runs("API Error: 529 overloaded")), 1)


@unittest.skipIf(os.name == "nt", "the process tree is checked by its group (POSIX)")
class Trees(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "tree.py").write_text(TREE, encoding="utf-8")
        self.pidfile = self.tmp / "child.pid"

    def gone(self):
        child = int(self.pidfile.read_text())
        for _ in range(60):
            if not alive(child):
                return True
            time.sleep(.05)
        os.kill(child, 9)
        return False

    def test_a_timeout_without_a_stop_ends_the_agent_s_tree(self):
        t0 = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            agents.run([sys.executable, str(self.tmp / "tree.py"), str(self.pidfile)], capture_output=True, text=True, timeout=2)
        self.assertLess(time.monotonic() - t0, 20)
        self.assertTrue(self.gone(), "the agent's own child outlived its timeout")

    def test_stop_ends_a_step_of_the_engine_and_what_it_started(self):
        stop = threading.Event()

        def line(text):
            if text == "started":
                stop.set()
        with mock.patch.object(engine, "STOP_GRACE", .5), self.assertRaises(engine.Stopped):
            engine._run([sys.executable, str(self.tmp / "tree.py"), str(self.pidfile)], dict(os.environ), line, stop)
        self.assertTrue(self.gone(), "the engine's own child outlived the stop")


class Settings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.f = Path(tmp.name) / "settings.json"
        for p in (mock.patch.object(models, "SETTINGS", self.f), mock.patch.object(models, "OLD_HOMES", [])):
            p.start()
            self.addCleanup(p.stop)

    def test_written_whole_and_its_owner_s_alone(self):
        models.save_settings({"model": "m", "use_thoughtdag_env": False})
        self.assertEqual(models.load_settings()["model"], "m")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.f.stat().st_mode), 0o600)
        self.assertEqual([x.name for x in self.f.parent.iterdir()], ["settings.json"])   # (no temporary left)

    def test_a_broken_file_is_kept_aside(self):
        self.f.write_text('{"model": "m", "provid', encoding="utf-8")
        s = models.load_settings()
        self.assertIsNone(s["model"])
        self.assertFalse(self.f.exists())
        self.assertEqual(len(list(self.f.parent.glob("settings.json.bad-*"))), 1)


if __name__ == "__main__":
    unittest.main()
