"""A YouTube video from the browser (youtube.py, capture.py): its address, its transcript as Defuddle's YouTube extractor
gives it (extension/reader.js tfYouTube), stored as a document of chapters and paragraphs with each paragraph's moment,
and a link pasted on the landing sent to the browser instead.

Run from the repo root:
    python3 -m unittest discover tests
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textfold import build, capture, store, youtube

# what Defuddle's buildTranscript writes (extension/vendor/defuddle: transcript.js), after its player and description
TRANSCRIPT = """<iframe width="560" height="315" src="https://www.youtube.com/embed/AbC_dEf-123"></iframe><p>A talk on rivers.<br>Slides: example.org</p>
<div class="youtube transcript">
<h2>Transcript</h2>
<h3>Introduction</h3>
<p class="transcript-segment"><strong><span class="timestamp" data-timestamp="0.5">0:00</span></strong> · Rivers carry water from the hills to the sea, and they carve the land as they go.</p>
<p class="transcript-segment"><strong><span class="timestamp" data-timestamp="41.2">0:41</span></strong> · Today we look at how a meander forms, and why it moves over the years.</p>
<h3>How meanders form</h3>
<p class="transcript-segment"><strong><span class="timestamp" data-timestamp="95">1:35</span></strong> · Water runs faster on the outside of a bend, so it wears that bank away.</p>
<p class="transcript-segment"><strong><span class="timestamp" data-timestamp="130.7">2:10</span></strong> · On the inside it slows down and drops sand, which builds a point bar.</p>
</div>"""
URL = "https://www.youtube.com/watch?v=AbC_dEf-123&t=42s"
YT = {"html": TRANSCRIPT, "title": "How rivers bend", "author": "Earth Lab", "published": "2025-03-04T10:00:00Z",
      "language": "en", "description": "A talk on rivers."}
SNAP = {"format": "textfold/snapshot", "version": 1, "url": URL, "title": "How rivers bend - YouTube",
        "html": "<html><body><h1>How rivers bend</h1></body></html>", "taken": "2026-12-01T10:00:00Z", "how": "extension",
        "read": {"youtube": YT}}


class Addresses(unittest.TestCase):
    def test_every_kind_of_address(self):
        for url in ("https://www.youtube.com/watch?v=AbC_dEf-123", "https://youtube.com/watch?v=AbC_dEf-123&list=x",
                    "https://m.youtube.com/watch?feature=share&v=AbC_dEf-123", "https://youtu.be/AbC_dEf-123?t=9",
                    "https://www.youtube.com/shorts/AbC_dEf-123", "https://www.youtube.com/embed/AbC_dEf-123",
                    "https://www.youtube-nocookie.com/embed/AbC_dEf-123", "https://www.youtube.com/live/AbC_dEf-123"):
            self.assertEqual(youtube.video_id(url), "AbC_dEf-123", url)
        for url in ("https://www.youtube.com/@earthlab", "https://www.youtube.com/watch?v=short", "https://example.org/watch?v=AbC_dEf-123",
                    "https://notyoutube.com/watch?v=AbC_dEf-123", "", "not a url"):
            self.assertIsNone(youtube.video_id(url), url)

    def test_ids_tell_capitals_apart_on_any_disk(self):
        a, b = youtube.pid_of("AbC_dEf-123"), youtube.pid_of("abc_def-123")
        self.assertNotEqual(a, b)
        self.assertTrue(a.startswith("yt-abc_def-123-"))
        self.assertTrue(store.valid_id(a) and store.is_imported(a))

    def test_the_transcript_read_back(self):
        chapters, paras = youtube.transcript(TRANSCRIPT)
        self.assertEqual(chapters, [{"title": "Introduction", "start": 0.5}, {"title": "How meanders form", "start": 95.0}])
        self.assertEqual([p["start"] for p in paras], [0.5, 41.2, 95.0, 130.7])
        self.assertTrue(paras[0]["text"].startswith("Rivers carry water"))   # (its moment taken off)
        self.assertNotIn("A talk on rivers", " ".join(p["text"] for p in paras))   # (the description is not speech)

    def test_the_transcript_as_text_read_back_the_same(self):
        text = ("### Introduction\n\n**0:00** · Rivers carry water.\n**0:41** · Today we look at meanders.\n\n"
                "### How meanders form\n\n**1:35** · Water runs faster outside.\n**1:02:10** · Much later.")
        chapters, paras = youtube.transcript_text(text)
        self.assertEqual([(c["title"], c["start"]) for c in chapters], [("Introduction", 0.0), ("How meanders form", 95.0)])
        self.assertEqual([(p["start"], p["chapter"]) for p in paras], [(0.0, 0), (41.0, 0), (95.0, 1), (3730.0, 1)])

    def test_without_chapters_a_section_every_few_minutes(self):
        paras = [{"start": s, "text": f"Said at {s}.", "chapter": None} for s in (0, 100, 290, 310, 650)]
        got = youtube.sections([], paras)
        self.assertEqual([(t, len(ps)) for t, _, ps in got], [("0:00", 3), ("5:10", 1), ("10:50", 1)])


class Capture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        for p in (mock.patch.object(store, "DATA", self.data), mock.patch("textfold.local.prefetch", lambda srcs: {})):
            p.start()
            self.addCleanup(p.stop)

    def test_stored_as_chapters_and_paragraphs_with_their_moments(self):
        r = capture.receive(SNAP)
        pid = youtube.pid_of("AbC_dEf-123")
        self.assertEqual((r["ok"], r["paper"], r["new"]), (True, pid, True))
        meta = json.loads((store.pdir(pid) / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual((meta["title"], meta["authors"], meta["date"]), ("How rivers bend", ["Earth Lab"], "2025-03-04"))
        self.assertEqual((meta["source"]["kind"], meta["source"]["video"]), ("youtube", "AbC_dEf-123"))
        self.assertEqual(meta["abs_url"], "https://www.youtube.com/watch?v=AbC_dEf-123")   # (its moment and fragment aside)
        doc = store.parsed(pid)
        self.assertEqual([c["title"] for c in doc["chunks"] if c["units"]], ["Introduction", "How meanders form"])
        video = json.loads((store.pdir(pid) / "video.json").read_text(encoding="utf-8"))
        order = [u for c in doc["chunks"] for u in c["units"]]
        self.assertEqual([video["times"][u] for u in order], [0.5, 41.2, 95.0, 130.7])
        page = json.loads(build.payload(store.assemble(pid), True))
        self.assertEqual(page["video"]["id"], "AbC_dEf-123")
        self.assertEqual(page["video"]["times"], video["times"])
        self.assertEqual(capture.receive(SNAP)["new"], False)   # (once)

    def test_without_a_transcript_it_says_so(self):
        for read in ({}, {"youtube": {"html": "<p>Just a description.</p>", "title": "x"}}):
            with self.subTest(read=read), self.assertRaisesRegex(ValueError, "youtube-notranscript"):
                capture.receive(dict(SNAP, read=read))
        self.assertFalse(store.pdir(youtube.pid_of("AbC_dEf-123")).exists())

    def test_stored_in_a_translation_it_is_stored_again_in_the_language_it_is_spoken_in(self):
        pid = youtube.pid_of("AbC_dEf-123")
        zh = dict(YT, html=TRANSCRIPT.replace("Rivers carry water", "河流把水"), language="zh-Hans", spoken="")
        capture.receive(dict(SNAP, read={"youtube": zh}))   # (as before the spoken language was asked for)
        self.assertEqual(json.loads((store.pdir(pid) / "video.json").read_text())["language"], "zh-Hans")
        en = dict(YT, language="en", spoken="en")
        r = capture.receive(dict(SNAP, read={"youtube": en}))
        self.assertTrue(r["new"])
        video = json.loads((store.pdir(pid) / "video.json").read_text())
        self.assertEqual((video["language"], video["spoken"]), ("en", "en"))
        self.assertFalse(capture.receive(dict(SNAP, read={"youtube": en}))["new"])   # (right already: kept)
        (store.pdir(pid) / "notes.json").write_text("{}")
        self.assertFalse(youtube.mistaken(pid, dict(en, language="en")))

    def test_with_notes_on_it_a_mistaken_one_is_kept(self):
        pid = youtube.pid_of("AbC_dEf-123")
        capture.receive(dict(SNAP, read={"youtube": dict(YT, language="zh-Hans")}))
        (store.pdir(pid) / "notes.json").write_text("{}")
        self.assertFalse(capture.receive(dict(SNAP, read={"youtube": dict(YT, language="en", spoken="en")}))["new"])

    def test_a_link_pasted_goes_to_the_browser(self):
        with mock.patch.object(youtube, "ytdlp", return_value=None), self.assertRaisesRegex(ValueError, "youtube-browser"):
            store.resolve("https://youtu.be/AbC_dEf-123")
        capture.receive(SNAP)
        self.assertEqual(store.resolve("https://youtu.be/AbC_dEf-123"), youtube.pid_of("AbC_dEf-123"))   # (once it is there)


# A yt-dlp of its own: -J gives a video's details, including dubbed audio and English spoken as en-US.
FAKE_YTDLP = r"""#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
if "-J" in args:
    print(json.dumps({"id": "AbC_dEf-123", "title": "How rivers bend", "channel": "Earth Lab", "upload_date": "20250304",
        "description": "A talk.", "language": "en-US",
        "chapters": [{"start_time": 0, "title": "Introduction"}, {"start_time": 60, "title": "Meanders"}],
        "subtitles": {"live_chat": [{"ext": "json"}]},
        "automatic_captions": {"ar-orig": [{"ext": "json3"}], "zh-Hans": [{"ext": "json3"}],
                               "en-orig": [{"ext": "json3"}], "en": [{"ext": "json3"}]}}))
    sys.exit(0)
out = args[args.index("-o") + 1].replace("%(ext)s", args[args.index("--sub-langs") + 1] + ".json3")
events = [{"tStartMs": 1000 * t, "dDurationMs": 4000, "segs": [{"utf8": w}]} for t, w in
          [(0, "rivers carry water to the sea"), (5, "and they carve the land."), (25, "so today we look at meanders"),
           (61, "water runs faster on the outside of a bend"), (66, "so it wears that bank away.")]]
open(out, "w").write(json.dumps({"events": events}))
"""


class Pasted(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.tool = self.tmp / "yt-dlp"
        self.tool.write_text(FAKE_YTDLP)
        self.tool.chmod(0o755)
        self.log = self.tmp / "log"
        for p in (mock.patch.object(store, "DATA", self.tmp / "data"),
                  mock.patch.dict("os.environ", {"FAKE_LOG": str(self.log), "TEXTFOLD_YTDLP": str(self.tool)})):
            p.start()
            self.addCleanup(p.stop)

    def test_without_yt_dlp_a_link_goes_to_the_browser_or_the_app(self):
        with mock.patch.dict("os.environ", {"TEXTFOLD_YTDLP": str(self.tmp / "none")}):
            with self.assertRaisesRegex(ValueError, "youtube-browser"):
                store.resolve("https://youtu.be/AbC_dEf-123")

    def test_a_link_pasted_is_read_by_yt_dlp_in_the_language_it_is_spoken_in(self):
        pid = store.resolve("https://www.youtube.com/watch?v=AbC_dEf-123&t=5")
        self.assertEqual(pid, youtube.pid_of("AbC_dEf-123"))
        youtube.fetch(pid)
        calls = [json.loads(x) for x in self.log.read_text().splitlines()]
        sub = calls[1]
        self.assertEqual((sub[sub.index("--sub-langs") + 1], "--write-auto-subs" in sub), ("en-orig", True))
        meta = json.loads((store.pdir(pid) / "meta.json").read_text())
        self.assertEqual((meta["title"], meta["authors"], meta["date"], meta["source"]["via"]), ("How rivers bend", ["Earth Lab"], "2025-03-04", "yt-dlp"))
        video = json.loads((store.pdir(pid) / "video.json").read_text())
        self.assertEqual((video["language"], video["spoken"]), ("en", "en-US"))
        self.assertEqual([p["start"] for p in video["paragraphs"]], [0.0, 25.0, 61.0])   # (a sentence's end after 20 s; a chapter)
        self.assertEqual(video["paragraphs"][0]["text"], "rivers carry water to the sea and they carve the land.")
        doc = store.parsed(pid)
        self.assertEqual([c["title"] for c in doc["chunks"] if c["units"]], ["Introduction", "Meanders"])
        self.assertEqual(store.resolve("https://youtu.be/AbC_dEf-123"), pid)   # (stored: no yt-dlp asked)
        self.assertEqual(len(self.log.read_text().splitlines()), 2)

    def test_the_track_the_creator_s_own_first_never_a_translation(self):
        both = {"language": "en", "subtitles": {"en-GB": [{}], "de": [{}]}, "automatic_captions": {"en-orig": [{}], "de": [{}]}}
        self.assertEqual(youtube.track_of(both), ("en-GB", "subs", "en"))
        self.assertEqual(youtube.track_of({"automatic_captions": {"fr-orig": [{}], "en": [{}]}}), ("fr-orig", "auto", "fr"))
        self.assertIsNone(youtube.track_of({"automatic_captions": {"en": [{}], "de": [{}]}}))   # (which was spoken: not said)

    def test_other_original_tracks_do_not_stand_in_for_the_spoken_language(self):
        auto = {"ar-orig": [{}], "de-orig": [{}]}
        self.assertIsNone(youtube.track_of({"language": "en-US", "automatic_captions": auto}))
        self.assertIsNone(youtube.track_of({"automatic_captions": auto}))

    def test_webvtt_s_rolling_lines_said_once(self):
        f = self.tmp / "v.en.vtt"
        f.write_text("WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nrivers carry\n\n00:00:02.000 --> 00:00:04.000\n"
                     "rivers carry\nwater &amp; sand<00:00:03.000><c> on</c>\n")
        self.assertEqual(youtube.segments(f), [(0.0, 2.0, "rivers carry"), (2.0, 4.0, "water & sand on")])


class AppRoute(unittest.TestCase):
    """POST /api/video, as the app asks it (app.js viaApp), on a server of its own."""

    @classmethod
    def setUpClass(cls):
        import os, site, socket, subprocess, sys, time, urllib.request
        cls.tmp = tempfile.TemporaryDirectory()
        home, data = Path(cls.tmp.name) / "home", Path(cls.tmp.name) / "data"
        home.mkdir()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "TEXTFOLD_DATA": str(data), "TEXTFOLD_NO_MODELS": "1",
               "TEXTFOLD_YTDLP": str(Path(cls.tmp.name) / "none"), "PYTHONUSERBASE": site.getuserbase()}
        cls.proc = subprocess.Popen([sys.executable, "-m", "textfold", "serve", "--port", str(cls.port)],
                                    cwd=Path(__file__).resolve().parent.parent, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/api/papers", timeout=1)
                break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.tmp.cleanup()

    def call(self, path, body):
        import urllib.error, urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_not_stored_then_stored_from_the_app_s_reading(self):
        url = "https://www.youtube.com/watch?v=AbC_dEf-123"
        self.assertEqual(self.call("/api/video", {"url": url}), (404, {"error": "not-stored", "paper": youtube.pid_of("AbC_dEf-123")}))
        self.assertEqual(self.call("/api/video", {"url": url, "youtube": {"html": "<p>none</p>"}})[0], 422)
        code, got = self.call("/api/video", {"url": url, "youtube": dict(YT, spoken="en")})
        self.assertEqual((code, got["stored"]), (200, False))
        self.assertEqual(self.call("/api/video", {"url": url})[1], {"paper": got["paper"], "stored": True})
        self.assertEqual(self.call("/api/generate", {"paper": "https://youtu.be/ZZZZZZZZZZZ"}), (400, {"error": "youtube-browser"}))
        self.assertEqual(self.call("/api/video", {"url": "https://example.org"})[0], 400)


if __name__ == "__main__":
    unittest.main()
