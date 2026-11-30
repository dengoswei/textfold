# Learning from a folded text

TextFold's levels are already a ladder of questions and answers. A section's title is the cue for its takeaway; a
paragraph's topic is the cue for its takeaway; the takeaway is the cue for its reason (Key); and every line a model
wrote rests on the author's own sentences (Brief), which check it. So a reader can be asked about a text, and checked,
without a model writing anything new. What follows is how the reader learns a text, not only reads it.

Why these and not more highlighting: of the common study techniques, testing yourself and spacing the tests over days
help most, and highlighting and rereading least (Dunlosky et al., 2013, *Psychological Science in the Public Interest*).
Explaining a text to yourself helps too (g = 0.55 over 64 studies: Bisra et al., 2018, *Educational Psychology
Review*). And a model that hands answers over helps practice and harms the exam after it, unless it is told to tutor
(Bastani et al., 2025, *PNAS*).

## In the reader

**Study**, in the top bar, opens a panel for a section, or the whole text:

| Tab | What it asks | Model? |
|---|---|---|
| **Predict** | before a section is read: what will it argue? Then its takeaway and its paragraphs' takeaways | no |
| **Recall** | after: each paragraph's topic, and what the paragraph established. Then its takeaway, its reason, and the author's sentences | no |
| **Explain** | the section (or the whole text) in the reader's own words, typed or dictated. The model compares it with the section's own lines and says what they got, what they missed, and what the text says instead of what they got wrong, each with its paragraphs | one call, a section's lines only |

Each item is graded by the reader: **Missed it**, **Partly**, **Got it**, **Easy** (keys 1 to 4). The grade makes a card
and schedules when it is asked again. What an explanation missed or got wrong becomes cards too.

**Guide me**, the compass beside a question (in a note, or in **Ask the whole text**): the model does not answer at once.
It says what is right in the reader's try, asks one question back, and points to the paragraph to read; it answers once
they have tried twice, or ask (**Show me the answer**). The switch is kept for the next questions.

**Review this**, in a note's actions: the note becomes a card. A highlight is asked as its sentence with the marked words
left out; a note with words, as those words, answered by its passage; a question, as the question, answered by its
one-line answer.

**Listen**, in the top bar: the text read aloud by the system's voices at the level being read, from the paragraph in
view, each paragraph lit as it is read. At Full every sentence; at Brief the author's key sentences; at Key and
Takeaway the written line; at Topic the sections' titles and lines. A level changed while it reads applies from the
next paragraph. Formulas are read as "formula". Escape stops it.

**Save › Copy for NotebookLM**: the text at the level being read, with the notes chosen, as Markdown in the clipboard,
and NotebookLM opened to paste it as a source (Add source › Copied text). NotebookLM has no API for a program on your
computer (its API is Google Cloud's NotebookLM Enterprise), so nothing is sent to it but what you paste.

## Review, on the notes page

**Notes › Review** (the third view, or `/notes#review`): the cards of the whole library that are due, the most overdue
first. Recall the answer, show it (Space), grade it (1 to 4). **Review ahead** goes through cards not due yet. **Open in
the text** opens the paragraph, section or note the card is on.

The schedule is FSRS-4.5 with its default parameters, as Anki uses it: a card's stability is the number of days after
which it is recalled nine times in ten, and the next review falls when recall is expected to drop to 0.9. A card missed
comes back ten minutes later.

**For Anki** saves every card as a text file Anki imports (File › Import: tab-separated, HTML, a deck named TextFold,
formulas as MathJax, each card ending with a `textfold://` link to its place). **For Obsidian** saves Markdown for the
Spaced Repetition plugin (`#flashcards/textfold`, a question, a `?` line, its answer).

## Where it is kept

`papers/<id>/learn.json`, beside the document's `notes.json`, which it leaves as it is (other programs read the notes:
Obsidian's TextFold Bridge, TextFold to Zotero). Format `textfold/learn`, version 1; [learn.py](../textfold/learn.py)
describes every field. A card keeps where it is (a paragraph, a section, or a note) rather than its words, so it reads
as the text reads now, after a refold or in another language; it keeps the words it had when it was made too, shown when
its place is gone.

```json
{"format": "textfold/learn", "version": 1, "paper": {"id": "2512.23916", "title": "…"},
 "cards": [{"id": "c-1a2b3c4d", "kind": "recall", "target": {"unit": "S3.p1.1", "section": null}, "lang": "en",
            "front": "arithmetic reasoning", "back": "Chain-of-thought prompting …", "created": "…", "updated": "…",
            "srs": {"state": "review", "due": "2026-12-04T10:00:00Z", "s": 3.7145, "d": 5.16, "reps": 1, "lapses": 0, "last": "…"},
            "log": [{"at": "…", "g": 3}]}],
 "explains": [{"id": "x-…", "section": "S3", "lang": "en", "text": "…", "at": "…", "model": "…", "verdict": "…",
               "got": [{"point": "…", "cites": [{"unit": "S3.p1.1", "section": "S3"}]}],
               "missed": [{"point": "…", "question": "…", "cites": […]}],
               "wrong": [{"said": "…", "correct": "…", "question": "…", "cites": […]}], "cards": ["c-…"]}]}
```

`kind`: `predict` (a section, before it is read), `recall` (a paragraph, or a section of the whole text), `gap` (a point an
explanation missed or got wrong), `note` (a note marked Review this). A grade `g` is 1 missed it, 2 partly, 3 got it, 4 easy.

## For programs

| | |
|---|---|
| `GET /api/learn/<id>` | a document's cards and explanations |
| `POST /api/learn/<id>` | `{op: "grade", g, id \| kind, target, lang}`, `{op: "add", kind, target \| note, lang}`, `{op: "delete", id}`, `{op: "forget", explain}` |
| `POST /api/learn/explain` | `{paper, section, text, lang, ui}`: an explanation compared with the text |
| `GET /api/review` | the cards due in the library (`?ahead=1`: all of them), each with its faces as the text reads now |
| `GET /api/review/export?fmt=anki\|obsidian` | every card as a file |
| `POST /api/ask` | `guide: true` asks as **Guide me** does |

The interface speaks English, 简体中文 and 繁體中文 here; other languages show these parts in English.
