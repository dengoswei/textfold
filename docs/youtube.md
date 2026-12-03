# YouTube videos

A video's transcript, folded like any other text, with every paragraph keeping the moment it is said. The video plays
beside its text and the two stay together.

## How it comes in

Three ways, all reading the captions in the language the video is **spoken** in (below):

| Where | How | Needs |
|---|---|---|
| **The TextFold app** | paste the link on the landing: the app opens the video's page in a window of its own that is never shown, and runs the browser button's extractor there (desktop/main.js `video:read`) | nothing; a consent or sign-in YouTube asks for is given once in the app's YouTube window, which it opens |
| **Anywhere** (the app, `textfold serve`) | paste the link: TextFold asks **yt-dlp** for the video's details and one caption track (youtube.py `fetch`) | yt-dlp installed (found where agents are, or named by `TEXTFOLD_YTDLP`) |
| **Your browser** | click TextFold's button on the video's page (extension 0.2.0 or later) | the extension |

In the app a pasted link tries the app's own window first, then yt-dlp. With neither able to read it, the landing says
which ways there are (`youtube-browser`); a video without captions says so (`youtube-notranscript`).

The button, or the app's window, reads the transcript with Defuddle's YouTube extractor (extension/reader.js,
`tfYouTube`), in the page as it is open:

1. On a copy of the page: the extractor asks YouTube's player API for the caption tracks and the chapters, and fetches
   the captions in the language the video is **spoken** in: the language of its automatic captions (made from its
   sound), else of its audio track. The creator's own captions in that language come first, else the automatic ones.
   (Left to itself, the extractor took the track YouTube offers this viewer first, which for a viewer whose YouTube is
   in another language can be a translation: an English talk came in as Chinese subtitles. TextFold folds a text in
   its own language, and translates it when you ask.) A video stored before in another language than it is spoken in,
   with no notes on it yet, is stored again when the button is clicked on it. A copy, because when the
   extractor finds nothing Defuddle goes on to read the page as an article, which changes the document it reads.
2. With nothing found: on the page itself, for the transcript alone, which may open the page's own transcript panel
   (… › Show transcript) to read it there.

Without a transcript the button says so (`youtube-notranscript`) and nothing is stored.

## What it becomes

A document of the library, `yt-<video id in small letters>-<4 hex>` (a video's id tells capitals from small letters; a
Mac's folders do not). Its title, its channel as the author, its date; a section a chapter, or without chapters one
every five minutes or so, named by when it starts; a paragraph a stretch of speech as Defuddle groups the captions.
Beside it, `video.json` (format `textfold/video`): the video's id, chapters, every paragraph's start, and each
paragraph's id with its start. [youtube.py](../textfold/youtube.py) describes it.

The levels are written as for any text. Automatic captions have no punctuation, so their sentences run long and Brief
picks less well; the creator's own captions read like a text. (Restoring punctuation, word for word, is the next step.)

## In the reader: watch, pause, ask

- A video opens with its player beside the text (the player at the left, the text at the right, on a screen 1100 px
  wide or more; ⧉ floats it over the text instead). **Video**, in the top bar, shows or hides it.
- Each paragraph's moment at its left (`4:22`): a click plays the video from there. While it plays, the paragraph being
  said is lit, and followed down the page unless **Follow** is off.
- **Ask about this moment** (key **A**): the video pauses, and a question opens on the paragraph being said. It is asked
  with what was said from a minute and a half before to half a minute after, each paragraph with its time, so "what does
  he mean here?" and "what is she doing now?" mean that moment. In the TextFold app the frame on screen is taken too
  (before the player's pause screen covers it), kept with the note, and given to the model: Claude Code (it opens it with
  its Read tool), Codex (`-i`), the Claude API and OpenAI-compatible APIs (as an image; a model that takes none is asked
  again without it). Pi, CodeBuddy and Antigravity answer from what was said. Under the answer: whether the model looked
  at the frame. Its citations carry their times, and a click there takes the video to that moment too.
- **Note** (key **N**): a note at this moment, with its frame.
- **Your moments**, under the player: every question and note made on a moment, by time, with its frame; a click goes
  back there.
- In a browser (`textfold serve`) a question carries what was said, not the frame: a page cannot take a picture of
  another site's player. The app can (Electron's `capturePage`, desktop/main.js `capture-rect`).
- The player is YouTube's own embed (youtube-nocookie.com), driven by the messages its embed API listens for; no script
  of YouTube's runs in TextFold's page.
- Study, Listen, notes, Ask and the Archive work as on any text.

## Trying it on a real video (the first thing to check)

The extractor's reliability is the open question: YouTube changes how its player gives captions, and a signed-in
browser may fare differently from what was tested.

1. Load the extension from this repository: `chrome://extensions` › Developer mode › Load unpacked › `extension/`
   (remove the Web Store copy first, so that there is one button). Have TextFold (this branch) running.
2. Open a few videos and click the button on each: one with the creator's captions, one with automatic captions only,
   one with chapters, one long (an hour), one not in English, and a Short.
3. For each: did it come in (✓ on the button), are the chapters its sections, do the paragraph times match the video
   (click a time: the player should be saying those words), and does the lit paragraph follow while it plays?
4. If the button shows `!`, its tooltip says why. The page's console (F12) shows Defuddle's own errors
   (`YoutubeExtractor: …`).

## Copyright

A transcript is its creator's. It is read here, on your computer; a page saved from it should say whose it is (its
channel and link are in its head), and the public gallery takes none.
