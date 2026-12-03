"""Asking about a moment of a video (notes.py, llm.py, video.js): the question carries what was said around that moment,
paragraph by paragraph with when each begins, and the frame of the video then, for a model that sees pictures. A frame
is kept with its note. Pictures go to Claude Code (streaming input), Codex (-i), and the
APIs (as image parts); a model that takes none is asked again without them.

Run from the repo root:
    python3 -m unittest discover tests
"""
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textfold import capture, llm, llm_openai, notes, store, youtube

LINES = ["Rivers carry water from the hills to the sea.", "Today we look at how a meander forms.",
         "Water runs faster on the outside of a bend, so it wears that bank away.",
         "On the inside it slows down and drops sand, which builds a point bar.",
         "Eventually the neck of the loop is cut through in a flood.", "The old loop becomes an oxbow lake."]
HTML = '<div class="youtube transcript"><h2>Transcript</h2><h3>Meanders</h3>' + "".join(
    f'<p class="transcript-segment"><strong><span class="timestamp" data-timestamp="{60 * k}">{k}:00</span></strong> · {line}</p>'
    for k, line in enumerate(LINES)) + "</div>"
SNAP = {"format": "textfold/snapshot", "version": 1, "url": "https://www.youtube.com/watch?v=AbC_dEf-123", "title": "V",
        "html": "<html></html>", "read": {"youtube": {"html": HTML, "title": "How rivers bend", "author": "Earth Lab"}}}
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 64
CLAUDE = {"id": "claude-code/sonnet", "kind": "agent", "runtime": "claude-code", "model": "sonnet"}
PI = {"id": "pi/x", "kind": "agent", "runtime": "pi", "model": "x"}
API = {"id": "api/gpt", "kind": "api", "protocol": "openai", "model": "gpt", "base": "https://api.example.org/v1"}


class Moment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(store, "DATA", Path(tmp.name)), mock.patch("textfold.local.prefetch", lambda srcs: {}),
                  mock.patch.object(capture, "_server_url", lambda: None)):
            p.start()
            self.addCleanup(p.stop)
        self.pid = capture.receive(SNAP)["paper"]
        self.doc = store.assemble(self.pid)
        self.times = json.loads((store.pdir(self.pid) / "video.json").read_text())["times"]
        self.at = {t: uid for uid, t in self.times.items()}

    def note(self, at=185.0, frame=None, data=None):
        a = {"unit": self.at[180.0], "section": self.doc["units"][self.at[180.0]]["chunk"], "lang": "en", "level": 4,
             "tokens": None, "sents": None, "quote": {"exact": ""}, "at": at, **({"frame": frame} if frame else {})}
        n = {"id": "n-moment1", "kind": "ask", "text": "", "thread": [], "anchor": a}
        notes.put(self.pid, n, frame=data)
        return n

    def test_the_question_says_what_was_said_around_the_moment(self):
        text, nums = notes.prompt(self.doc, self.note(), "What is he doing now?", "en", moment={"times": self.times, "frame": True})
        self.assertIn("They paused the video at 3:05", text)
        self.assertIn("If an image is attached", text)
        for k in (2, 3):   # (from a minute and a half before it to half a minute after)
            self.assertIn(f"({k}:00) {LINES[k]}", text)
        after = text.split("They paused")[1]
        self.assertNotIn("(1:00)", after)
        self.assertNotIn("(4:00)", after)
        tag = next(n for n, uid in nums.items() if uid == self.at[180.0])
        self.assertIn(f"[{tag}] (3:00)", text)   # (cited by the paragraph numbers the rest of the prompt uses)
        plain_text, _ = notes.prompt(self.doc, {**self.note(), "anchor": {**self.note()["anchor"], "at": None}}, "Why?", "en", moment=None)
        self.assertNotIn("paused the video", plain_text)

    def test_asked_with_its_frame_for_a_model_that_sees(self):
        self.assertEqual(self.note(data=JPEG)["anchor"]["frame"], "frames/n-moment1.jpg")
        seen = {}

        def call(prompt, schema, spec, cache, timeout=0, system="", images=None):
            seen.update(prompt=prompt, images=images)
            return {"out": {"answer": "He points at the outer bank [[1]].", "takeaway": "The outer bank.", "next": []}, "saw": True}, False
        with mock.patch.object(notes.llm, "call", call):
            got = notes.ask(self.pid, "n-moment1", "What is he pointing at?", CLAUDE)
        self.assertEqual([p.name for p in seen["images"]], ["n-moment1.jpg"])
        self.assertIn("If an image is attached", seen["prompt"])
        self.assertTrue(got["thread"][-1]["saw"])
        seen.clear()
        with mock.patch.object(notes.llm, "call", call):   # (a model that sees no pictures: the words alone, said so)
            got = notes.ask(self.pid, "n-moment1", "And now?", PI)
        self.assertIsNone(seen["images"])
        self.assertNotIn("If an image is attached", seen["prompt"])
        self.assertNotIn("saw", got["thread"][-1])

    def test_a_frame_is_a_picture_of_its_note(self):
        for nid, data in (("../x", JPEG), ("n-a", b"GIF89a"), ("n-a", b""), ("n-a", JPEG * 70000)):
            with self.subTest(nid=nid), self.assertRaises(ValueError):
                notes.save_frame(self.pid, nid, data)
        self.assertIsNone(notes.frame_path(self.pid, "../meta.json"))
        self.assertIsNone(notes.frame_path(self.pid, "frames/n-none.jpg"))

    def test_frame_follows_the_lifetime_of_its_saved_notes(self):
        frame = notes.save_frame(self.pid, "n-moment1", JPEG)
        self.assertIsNone(notes.note_frame(self.pid, frame))
        n = self.note(frame=frame)
        notes.put(self.pid, {**n, "id": "n-followup"})
        notes.delete(self.pid, n["id"])
        self.assertEqual(notes.note_frame(self.pid, frame).read_bytes(), JPEG)
        notes.delete(self.pid, "n-followup")
        self.assertIsNone(notes.frame_path(self.pid, frame))

    def test_failed_note_write_does_not_leave_a_frame(self):
        with mock.patch.object(notes, "_write", side_effect=OSError), self.assertRaises(OSError):
            self.note(data=JPEG)
        self.assertIsNone(notes.frame_path(self.pid, "frames/n-moment1.jpg"))


class Pictures(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.img = self.dir / "frame.jpg"
        self.img.write_bytes(JPEG)

    def test_claude_code_receives_an_image_without_file_access(self):
        seen = {}

        def run(cmd, input=None, cwd=None, **kw):
            seen.update(cmd=cmd, prompt=input, files=sorted(p.name for p in Path(cwd).iterdir()))
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"type": "result", "structured_output": {"ok": True}}), "")
        with mock.patch.object(llm.agents, "path_of", lambda k: "/bin/claude"), mock.patch.object(llm.agents, "argv", lambda p: [p]), \
                mock.patch.object(llm.agents, "run", run):
            out, _ = llm._claude("What is on screen?", {"type": "object"}, "sonnet", None, 60, images=[self.img])
        self.assertEqual(out, {"ok": True})
        self.assertEqual(seen["files"], [])
        i = seen["cmd"].index("--tools")
        self.assertEqual(seen["cmd"][i + 1], "")
        self.assertEqual(seen["cmd"][seen["cmd"].index("--input-format") + 1], "stream-json")
        parts = json.loads(seen["prompt"])["message"]["content"]
        self.assertEqual(parts[0], {"type": "text", "text": "What is on screen?"})
        self.assertEqual(parts[1]["source"]["media_type"], "image/jpeg")

    def test_codex_takes_it_with_i(self):
        seen = {}

        def run(args, **kw):
            seen["args"] = args
            Path(args[args.index("-o") + 1]).write_text('{"ok": true}')
            return subprocess.CompletedProcess(args, 0)
        with mock.patch.object(llm.agents, "path_of", lambda k: "/bin/codex"), mock.patch.object(llm.agents, "argv", lambda p: [p]), \
                mock.patch.object(llm.agents, "run", run):
            llm.agents.run_codex("gpt", "What?", {"type": "object", "properties": {}}, "sys", None, 60, images=[self.img])
        a = seen["args"]
        self.assertEqual(a[a.index("-i") + 1], str(self.img))
        self.assertEqual(a[-1], "-")

    def test_an_api_gets_an_image_part_and_one_that_refuses_it_is_asked_without(self):
        bodies = []

        def post(url, body, headers, timeout):
            bodies.append(body)
            content = body["messages"][1]["content"]
            if isinstance(content, list):
                error = io.BytesIO(b'{"error":{"message":"image input is not supported"}}')
                raise llm_openai.urllib.error.HTTPError(url, 400, "Bad Request", {}, error)
            return {"choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}]}
        with mock.patch.dict("os.environ", {"TEXTFOLD_NO_MODELS": ""}), mock.patch.object(llm_openai, "_post", post), \
                mock.patch.object(llm_openai, "_WORKED", {}):
            rec, _ = llm.call("What?", {"type": "object", "properties": {"ok": {"type": "boolean"}}}, API, self.dir / "cache", images=[self.img])
        parts = bodies[0]["messages"][1]["content"]
        self.assertEqual(parts[1]["image_url"]["url"][:23], "data:image/jpeg;base64,")
        self.assertEqual((rec["out"], rec["saw"]), ({"ok": True}, False))   # (asked again without it, and said so)

    def test_another_frame_another_answer_and_none_for_a_model_that_does_not_see(self):
        calls = []
        with mock.patch.dict("os.environ", {"TEXTFOLD_NO_MODELS": ""}), \
                mock.patch.object(llm, "_once", lambda *a: calls.append(a) or ({"ok": True}, None)):
            llm.call("Q", {"type": "object"}, CLAUDE, self.dir / "c", images=[self.img])
            llm.call("Q", {"type": "object"}, CLAUDE, self.dir / "c", images=[self.img])   # (kept)
            other = self.dir / "other.jpg"
            other.write_bytes(JPEG + b"1")
            llm.call("Q", {"type": "object"}, CLAUDE, self.dir / "c", images=[other])
            llm.call("Q", {"type": "object"}, PI, self.dir / "c", images=[self.img])
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(calls[2]), 5)   # (Pi: no pictures passed)
        self.assertFalse(llm.sees(PI))
        self.assertTrue(llm.sees(CLAUDE) and llm.sees(API))

    def test_reasoning_fallback_keeps_the_image(self):
        spec = {**API, "effort": "high"}
        with mock.patch.dict("os.environ", {"TEXTFOLD_NO_MODELS": ""}), mock.patch.object(
                llm, "_once", side_effect=[RuntimeError("400: unsupported reasoning_effort"), ({"ok": True}, None)]) as one:
            rec, _ = llm.call("Q", {"type": "object"}, spec, self.dir / "c", images=[self.img])
        self.assertTrue(rec["saw"])
        self.assertEqual(one.call_args.args[-1], [self.img])
        self.assertIsNone(one.call_args.args[2]["effort"])


if __name__ == "__main__":
    unittest.main()
