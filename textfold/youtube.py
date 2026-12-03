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


def store_capture(pid, url, yt, snapshot, taken=None):
    """A video's page sent from the browser with its transcript (yt: extension/reader.js tfYouTube's reading), stored
    as a document of the library with video.json beside it. ValueError("youtube-notranscript") when it came without
    one (no captions, or YouTube would not give them)."""
    from . import local, store
    vid = video_id(url)
    chapters, paras = transcript(yt.get("html") or "")
    if not paras and yt.get("text"):
        chapters, paras = transcript_text(yt.get("text"))
    if not vid or not paras:
        raise ValueError("youtube-notranscript")
    title = re.sub(r"\s+", " ", str(yt.get("title") or "")).strip()[:300] or vid
    channel = re.sub(r"\s+", " ", str(yt.get("author") or "")).strip()[:200]
    published = str(yt.get("published") or "")[:10]
    meta = {"id": pid, "version": "", "title": title, "authors": [channel] if channel else [], "date": published,
            "snapshot": time.strftime("%Y-%m-%d"), "abs_url": watch_url(vid), "html_url": "", "license": "",
            "source": {"kind": "youtube", "site": "YouTube", "url": watch_url(vid), "via": "browser", "video": vid},
            "label": f"YouTube · {channel}" if channel else "YouTube",
            "snapshot_kind": "browser", "snapshot_taken": taken or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "reader": "youtube"}
    if yt.get("language"):
        meta["source"]["captions"] = str(yt["language"])[:20]
    local.store_doc(pid, article(chapters, paras), meta, "snapshot.html", snapshot or "", lambda folder: (lambda src: src))
    video = {"format": FORMAT, "version": VERSION, "id": vid, "url": watch_url(vid), "channel": channel, "published": published,
             "language": str(yt.get("language") or "")[:20], "spoken": str(yt.get("spoken") or "")[:20],
             "description": str(yt.get("description") or "")[:5000],
             "chapters": chapters, "paragraphs": [{"start": p["start"], "text": p["text"]} for p in paras]}
    try:
        video["times"] = times_of(store.parsed(pid), paras)
    except Exception:   # (found again when the page is drawn: reader_data)
        video["times"] = {}
    (store.pdir(pid) / "video.json").write_text(json.dumps(video, ensure_ascii=False, indent=1), encoding="utf-8")
    return pid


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
