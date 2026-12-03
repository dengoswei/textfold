"""A YouTube video as a text: its transcript, folded like any other, every paragraph keeping the moment it is said.

The transcript comes from the reader's own browser (extension/reader.js, tfYouTube): Defuddle's YouTube extractor runs
in the video's page, as the reader is signed in there, and asks YouTube's own player for the captions (the creator's,
else the automatic ones), with the video's chapters. Nothing here asks YouTube for anything: a link pasted on the landing
is answered with youtube-browser (use the button on the video's page), since YouTube gives its captions to its own
player and not to a program.

Defuddle gives the transcript as HTML: an <h3> a chapter, a <p class="transcript-segment"> a stretch of speech that
begins with its moment (<span class="timestamp" data-timestamp="83.2">1:23</span> · words). Here it becomes a document
of the library (yt-<the video's id, small letters>-<4 hex>: the id itself tells capitals from small letters, and a
Mac's folders do not): a section a chapter (or, without chapters, a section every few minutes, named by when it
starts), a paragraph a stretch of speech. Beside it, video.json keeps the video's id, its chapters, every paragraph's
start and, once the text is parsed, each paragraph's id with its start (times): the reader's Video pane (web/video.js)
plays the video beside the text and keeps the two together.

    {"format": "textfold/video", "version": 1, "id": "dQw4w9WgXcQ", "url": "https://www.youtube.com/watch?v=…",
     "channel": "…", "published": "2009-10-25", "language": "en", "description": "…",
     "chapters": [{"title": "Intro", "start": 0.0}], "paragraphs": [{"start": 0.0, "text": "…"}],
     "times": {"<paragraph id>": 0.0}}
"""
import hashlib
import html as htmlmod
import json
import re
import time
import urllib.parse

from lxml import html as lhtml

FORMAT, VERSION = "textfold/video", 1
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
PID = re.compile(r"yt-[a-z0-9_-]{11}-[0-9a-f]{4}")
SECTION_SECONDS = 300   # without chapters: a section every five minutes or so, at a paragraph's start


def video_id(url):
    """The video a YouTube address shows (a watch page, youtu.be, a short, an embed, a live), or None."""
    try:
        u = urllib.parse.urlparse((url or "").strip())
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host == "youtu.be":
        vid = u.path.strip("/").split("/")[0]
    elif host == "youtube.com" or host.endswith(".youtube.com") or host == "youtube-nocookie.com" or host.endswith(".youtube-nocookie.com"):
        q = urllib.parse.parse_qs(u.query)
        m = re.match(r"/(?:shorts|embed|live|v)/([^/?#]+)", u.path)
        vid = (q.get("v") or [""])[0] if u.path.rstrip("/") == "/watch" else m.group(1) if m else ""
    else:
        return None
    return vid if VIDEO_ID.fullmatch(vid or "") else None


def pid_of(vid):
    return f"yt-{vid.lower()}-{hashlib.sha256(vid.encode()).hexdigest()[:4]}"


def watch_url(vid, at=None):
    return f"https://www.youtube.com/watch?v={vid}" + (f"&t={int(at)}s" if at else "")


def clock(seconds):
    s = int(seconds or 0)
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def transcript(content):
    """Defuddle's transcript HTML read back: (chapters [{title, start}], paragraphs [{start, text, chapter}]). A
    paragraph's start is its timestamp's; its words without the moment they open with."""
    root = lhtml.fragment_fromstring(content or "<div></div>", create_parent="div")
    chapters, paras, chapter = [], [], None
    for el in root.iter("h3", "p"):
        if el.tag == "h3":
            if el.getparent() is not None and "transcript" in (el.getparent().get("class") or ""):
                chapter = re.sub(r"\s+", " ", el.text_content()).strip()
                if chapter:
                    chapters.append({"title": chapter, "start": None})
            continue
        if "transcript-segment" not in (el.get("class") or ""):
            continue
        stamp = el.find(".//span[@class='timestamp']")
        if stamp is None:
            continue
        try:
            start = float(stamp.get("data-timestamp"))
        except (TypeError, ValueError):
            continue
        text = re.sub(r"\s+", " ", el.text_content()).strip()
        text = re.sub(r"^\d{1,2}(?::\d{2}){1,2}\s*·\s*", "", text)
        if not text:
            continue
        if chapters and chapters[-1]["start"] is None:
            chapters[-1]["start"] = start
        paras.append({"start": round(start, 2), "text": text, "chapter": len(chapters) - 1 if chapters else None})
    return [c for c in chapters if c["start"] is not None], paras


def transcript_text(text):
    """The same from Defuddle's transcript as text (what it gives when it read the page's own transcript panel):
    "### <chapter>" lines, and "**1:23** · words" lines."""
    chapters, paras = [], []
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("### "):
            chapters.append({"title": line[4:].strip(), "start": None})
            continue
        m = re.match(r"\*\*(\d{1,2}(?::\d{2}){1,2})\*\*\s*·\s*(.+)", line)
        if not m:
            continue
        parts = [int(x) for x in m.group(1).split(":")]
        start = float(parts[-1] + 60 * parts[-2] + (3600 * parts[0] if len(parts) == 3 else 0))
        if chapters and chapters[-1]["start"] is None:
            chapters[-1]["start"] = start
        paras.append({"start": start, "text": re.sub(r"\s+", " ", m.group(2)).strip(), "chapter": len(chapters) - 1 if chapters else None})
    return [c for c in chapters if c["start"] is not None], paras


def sections(chapters, paras):
    """The paragraphs under their sections: [(title, start, [paragraphs])]. The chapters, when the video has them (a
    paragraph before the first: under "Start"); else one every SECTION_SECONDS, named by when it starts."""
    if chapters:
        out = [(c["title"], c["start"], [p for p in paras if p["chapter"] == k]) for k, c in enumerate(chapters)]
        before = [p for p in paras if p["chapter"] is None]
        return ([(clock(0), 0.0, before)] if before else []) + [s for s in out if s[2]]
    out = []
    for p in paras:
        if not out or p["start"] - out[-1][1] >= SECTION_SECONDS:
            out.append((clock(p["start"]), p["start"], []))
        out[-1][2].append(p)
    return out


def article(chapters, paras):
    """The document's HTML, for local.store_doc: a section a chapter, a paragraph a stretch of speech."""
    esc = lambda s: htmlmod.escape(s, quote=False)  # noqa: E731
    return "<article>" + "".join(
        f"<section><h2>{esc(title)}</h2>" + "".join(f"<p>{esc(p['text'])}</p>" for p in ps) + "</section>"
        for title, _, ps in sections(chapters, paras)) + "</article>"


def _norm(s):
    return re.sub(r"[^\w]+", " ", (s or "").lower()).strip()


def times_of(doc, paras):
    """Each paragraph of the parsed document (doc: store.parsed) with the moment it is said: its own paragraph of the
    transcript's, found in order by its first words (a stretch read as two paragraphs: both at its start)."""
    from .tokens import plain
    out, j = {}, 0
    texts = [_norm(p["text"]) for p in paras]
    order = [uid for c in doc["chunks"] for uid in c["units"] if uid in doc["units"]]
    for uid in order:
        head = _norm(plain(doc["units"][uid]["toks"], doc["atoms"]))[:60]
        if not head:
            continue
        for k in range(j, min(j + 4, len(texts))):
            if texts[k].startswith(head[:40]) or head[:40] in texts[k]:
                out[uid], j = paras[k]["start"], k
                break
    return out


def store_capture(pid, url, yt, snapshot, taken=None, via="browser"):
    """A video's page read in a browser with its transcript (yt: extension/reader.js tfYouTube's reading; via "browser",
    the extension's button, or "app", the desktop app's own window), stored as a document of the library with video.json
    beside it. ValueError("youtube-notranscript") when it came without one (no captions, or YouTube would not give them)."""
    vid = video_id(url)
    chapters, paras = transcript(yt.get("html") or "")
    if not paras and yt.get("text"):
        chapters, paras = transcript_text(yt.get("text"))
    if not vid or not paras:
        raise ValueError("youtube-notranscript")
    return store_video(pid, vid, chapters, paras, title=yt.get("title"), channel=yt.get("author"), published=yt.get("published"),
                       language=yt.get("language"), spoken=yt.get("spoken"), description=yt.get("description"),
                       snapshot=snapshot, taken=taken, via=via)


def store_video(pid, vid, chapters, paras, title="", channel="", published="", language="", spoken="", description="",
                snapshot="", taken=None, via="browser"):
    """A video's transcript (chapters [{title, start}], paragraphs [{start, text, chapter}]) stored as a document of the
    library, video.json beside it."""
    from . import local, store
    title = re.sub(r"\s+", " ", str(title or "")).strip()[:300] or vid
    channel = re.sub(r"\s+", " ", str(channel or "")).strip()[:200]
    published = str(published or "")[:10]
    meta = {"id": pid, "version": "", "title": title, "authors": [channel] if channel else [], "date": published,
            "snapshot": time.strftime("%Y-%m-%d"), "abs_url": watch_url(vid), "html_url": "", "license": "",
            "source": {"kind": "youtube", "site": "YouTube", "url": watch_url(vid), "via": via, "video": vid},
            "label": f"YouTube · {channel}" if channel else "YouTube",
            "snapshot_kind": via, "snapshot_taken": taken or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "reader": "youtube"}
    if language:
        meta["source"]["captions"] = str(language)[:20]
    local.store_doc(pid, article(chapters, paras), meta, "snapshot.html", snapshot or "", lambda folder: (lambda src: src))
    video = {"format": FORMAT, "version": VERSION, "id": vid, "url": watch_url(vid), "channel": channel, "published": published,
             "language": str(language or "")[:20], "spoken": str(spoken or "")[:20], "via": via,
             "description": str(description or "")[:5000],
             "chapters": chapters, "paragraphs": [{"start": p["start"], "text": p["text"]} for p in paras]}
    try:
        video["times"] = times_of(store.parsed(pid), paras)
    except Exception:   # (found again when the page is drawn: reader_data)
        video["times"] = {}
    (store.pdir(pid) / "video.json").write_text(json.dumps(video, ensure_ascii=False, indent=1), encoding="utf-8")
    return pid


# ── a link pasted: the transcript by yt-dlp, where it is installed ────────────────────────────────────────────────
# yt-dlp (github.com/yt-dlp/yt-dlp) is the reader's own program, found where agents are (agents.locate; TEXTFOLD_YTDLP
# names another): it asks YouTube for a video's details (-J: its title, channel, chapters, spoken language and caption
# tracks) and for one track's captions, which it keeps up with as YouTube changes. The track: the creator's own in the
# spoken language, else the automatic one made from its sound ("<lang>-orig"), never a translation.

def ytdlp():
    import os
    from . import agents
    own = os.environ.get("TEXTFOLD_YTDLP")
    if own:
        return own if os.path.isfile(own) else None
    return agents.locate("yt-dlp", ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "~/Library/Python/3.9/bin", "~/AppData/Roaming/Python/Scripts"))


def register(url):
    """A video's id for a link pasted on the landing, its address kept for the fetch (fetch): only where yt-dlp is
    there to read it; ValueError("youtube-browser") otherwise (the browser's button, or the app)."""
    from . import store
    vid = video_id(url)
    pid = pid_of(vid)
    if store.has(pid):
        return pid
    if not ytdlp():
        raise ValueError("youtube-browser")
    d = store.pdir(pid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "url.txt").write_text(watch_url(vid), encoding="utf-8")
    return pid


def track_of(info):
    """The caption track to read, from yt-dlp's details: (its key, "subs" or "auto", the spoken language), or None.
    Prefer yt-dlp's spoken language. A video can have a -orig track for each dubbed audio language."""
    subs = {k: v for k, v in (info.get("subtitles") or {}).items() if k != "live_chat" and v}
    auto = {k: v for k, v in (info.get("automatic_captions") or {}).items() if v}
    originals = [k for k in auto if k.endswith("-orig")]
    spoken = info.get("language")
    if not spoken and len(originals) == 1:
        spoken = originals[0][:-5]
    if not spoken and not originals and len(subs) == 1:
        spoken = next(iter(subs))
    if not spoken:
        return None
    for key in subs:   # the creator's own, in the spoken language (en, en-US, en-GB)
        if base(key) == base(spoken):
            return key, "subs", spoken
    exact = f"{spoken}-orig"
    if exact in auto:
        return exact, "auto", spoken
    for key in originals:
        if base(key[:-5]) == base(spoken):
            return key, "auto", spoken
    if spoken in auto:
        return spoken, "auto", spoken
    return None


def _clock_s(t):
    h, m, s = (["0"] * 3 + t.replace(",", ".").split(":"))[-3:]
    return int(h) * 3600 + int(m) * 60 + float(s)


def segments(path):
    """A captions file yt-dlp wrote as (start, end, words) segments: json3 (YouTube's own: events of word pieces) or
    WebVTT (cues; an automatic track's rolling lines, each said once)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    out = []
    if path.suffix == ".json3":
        for ev in json.loads(text).get("events") or []:
            words = "".join(seg.get("utf8", "") for seg in ev.get("segs") or []).replace("\n", " ")
            words = re.sub(r"\s+", " ", words).strip()
            if words:
                t = ev.get("tStartMs", 0) / 1000
                out.append((t, t + (ev.get("dDurationMs") or 0) / 1000, words))
        return out
    last = ""
    for block in re.split(r"\n\s*\n", text):
        m = re.search(r"(\d[\d:.,]*)\s+-->\s+(\d[\d:.,]*)", block)
        if not m:
            continue
        lines = [re.sub(r"<[^>]+>", "", x).strip() for x in block[m.end():].splitlines()]
        for line in [x for x in lines if x]:
            if line != last:
                out.append((_clock_s(m.group(1)), _clock_s(m.group(2)), htmlmod.unescape(line)))
                last = line
    return out


def group(segs, chapters=()):
    """Segments as paragraphs of speech, as a reader reads them: a paragraph ends at a sentence's end once it has run
    for 20 seconds, at a pause once it has run for 45, at a minute in any case, and where a chapter begins."""
    starts = sorted(c["start"] for c in chapters)
    paras, cur = [], None
    for t, end, words in segs:
        k = sum(1 for s in starts if s <= t + 0.01) - 1 if starts else None
        if cur is not None:
            span, gap = t - cur["start"], t - cur["end"]
            if (k != cur["chapter"] or span >= 60 or (span >= 20 and re.search(r"[.!?。！？]$", cur["text"]))
                    or (span >= 45 and gap >= 0.6)):
                paras.append(cur)
                cur = None
        if cur is None:
            cur = {"start": round(t, 2), "end": end, "text": words, "chapter": k if k is not None and k >= 0 else None}
        else:
            cur["text"] += " " + words
            cur["end"] = end
    if cur:
        paras.append(cur)
    return [{"start": p["start"], "text": p["text"], "chapter": p["chapter"]} for p in paras]


def fetch(pid, progress=None):
    """A video registered from a pasted link (register), its transcript read by yt-dlp and stored (store_video).
    RuntimeError for what went wrong, in words the reader can act on: youtube-ytdlp-missing, youtube-notranscript,
    or yt-dlp's own last line."""
    import subprocess
    import tempfile
    from pathlib import Path
    from . import agents, store
    d = store.pdir(pid)
    if (d / "meta.json").exists() and (d / "source.html").exists():
        return pid
    url = store.read_text(d / "url.txt").strip()
    vid = video_id(url)
    yt = ytdlp()
    if not yt or not vid:
        raise RuntimeError("youtube-ytdlp-missing")

    def run(args, timeout):
        r = subprocess.run([*agents.argv(yt), "--no-playlist", "--no-warnings", *args, url], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=agents.child_env())
        if r.returncode:
            last = ((r.stderr or r.stdout or "").strip().splitlines() or [f"exited {r.returncode}"])[-1]
            raise RuntimeError(f"yt-dlp: {last}"[:400])
        return r.stdout
    info = json.loads(run(["-J", "--skip-download"], 180))
    chapters = [{"title": re.sub(r"\s+", " ", str(c.get("title") or "")).strip() or clock(c.get("start_time") or 0),
                 "start": float(c.get("start_time") or 0)} for c in info.get("chapters") or []]
    track = track_of(info)
    if not track:
        raise RuntimeError("youtube-notranscript")
    key, kind, spoken = track
    with tempfile.TemporaryDirectory() as tmp:
        run(["--skip-download", "--write-subs" if kind == "subs" else "--write-auto-subs", "--sub-langs", key,
             "--sub-format", "json3/vtt/best", "-o", str(Path(tmp) / "v.%(ext)s")], 180)
        files = sorted(Path(tmp).glob("v.*"))
        segs = segments(files[0]) if files else []
    paras = group(segs, chapters)
    if not paras:
        raise RuntimeError("youtube-notranscript")
    date = str(info.get("upload_date") or "")
    return store_video(pid, vid, chapters, paras, title=info.get("title"), channel=info.get("channel") or info.get("uploader"),
                       published=f"{date[:4]}-{date[4:6]}-{date[6:8]}" if len(date) == 8 else "", language=key.replace("-orig", ""),
                       spoken=spoken, description=info.get("description"), via="yt-dlp")


def base(code):
    return str(code or "").strip().lower().replace("_", "-").split("-")[0]


def mistaken(pid, yt):
    """Whether a video stored before is in another language than it is spoken in, and this reading (yt) has it in its
    own (an English talk stored from a viewer's Chinese subtitles, before the spoken language was asked for: #youtube),
    with no notes made on it yet: then it is stored again."""
    from . import store
    d = store.pdir(pid)
    if (d / "notes.json").exists() or not isinstance(yt, dict):
        return False
    spoken, now = base(yt.get("spoken")), base(yt.get("language"))
    if not spoken or now != spoken:
        return False
    try:
        was = json.loads(store.read_text(d / "video.json"))
    except (OSError, ValueError):
        return False
    return base(was.get("language")) not in ("", spoken)


def reader_data(pid, doc):
    """What the reader's Video pane needs of a video's document (None for any other): its id, its chapters, and each
    paragraph's moment, found again when the text's paragraphs are not the ones video.json knows (a text edited)."""
    from . import store
    f = store.pdir(pid) / "video.json"
    if not f.exists():
        return None
    try:
        v = json.loads(store.read_text(f))
    except (OSError, ValueError):
        return None
    times = v.get("times") or {}
    if not times or any(uid not in doc["units"] for uid in times):
        times = times_of(doc, v.get("paragraphs") or [])
    return {"id": v.get("id"), "chapters": v.get("chapters") or [], "times": times}
