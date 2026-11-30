# TextFold evals

A local bench for TextFold's AI features: what each model call costs (profiling), and how well questions are answered
when the prompt or its context changes (the Ask bench). Run it from the repository root. Each eval keeps its own library
in `out/evals/` (or `--work`), never the reader's, and keeps every model reply it gets, so running it again costs
nothing until a prompt changes. The features themselves, what each sends and why, are described in
[docs/ai-profile.md](../docs/ai-profile.md).

```bash
python3 -m pip install -r requirements.txt
python3 -m unittest tests.test_evals          # the bench itself, with a fake model: no agent, no network
```

## Profiling

**Every call the app makes.** With `TEXTFOLD_PROFILE` set, `llm.call` appends one JSON line per model call: the
task (told by the reply's schema: ladder, ladder-section, links, translate, translate-titles, translate-relevel, ask,
record-ask, record-digest, record-compose), the model and reasoning level, whether it came from the cache, its time,
the prompt's and reply's size in tokens (counted roughly: a CJK character one, four other characters one), its cost
where the runtime reports one, a reasoning level dropped, and its error. Without the variable nothing changes.

```bash
TEXTFOLD_PROFILE=out/profile.jsonl python3 -m textfold serve
python3 -m evals profile summary out/profile.jsonl [--by-model]
```

**A generation planned.** Every prompt a generation of a document would send, built and measured, with no model:

```bash
python3 -m evals profile plan paper.md --lang zh --price-in 3 --price-out 15
```

## The Ask bench

```bash
# what each variant sends, measured, nothing asked
python3 -m evals ask run --dry-run --variants current,retrieval,local
# asked and scored: a fast model answers, a stronger one grades against the gold answers
python3 -m evals ask run --variants current,retrieval,retrieval-numbered-opening \
    --model claude/claude-code/haiku --judge claude/claude-code/sonnet --repeat 3
python3 -m evals ask report out/evals/runs/<run>            # the summary again
python3 -m evals ask compare out/evals/runs/<a> out/evals/runs/<b>
```

`--model` and `--judge` take any TextFold model id, the same as the settings (`claude/claude-code/sonnet`,
`codex/codex/gpt-5.5`, `pi/<provider>/<model>`, an API model id from a provider in `~/.textfold/settings.json`).
Without `--model` it uses the Ask model from the settings. Use a judge from a different family or a stronger tier
than the model that answers, so it does not grade its own wording.

A run writes `out/evals/runs/<time>-<name>/` with:

- `summary.md`, `summary.json`: per variant, per tag, and each variant paired against the first one
- `results.jsonl`: one row per question, variant and repeat, holding the answer, its citations, the judge's verdict and the measures
- `prompts/`: the exact system prompt and prompt each variant sent

### Variants

A variant is a function in `evals/ask_variants.py` that turns (document, note, question, language) into the prompt,
its paragraph numbers and the system prompt. `current` is what TextFold ships (`notes.prompt`); each of the others
changes one thing:

| variant | what it changes |
|---|---|
| `current` | nothing: the whole text first when it fits `FULL_TOKENS`, else the long-text path |
| `retrieval` | the long-text path for every text: opening, a line per section, the selection's paragraph, 5 (8) passages found by the question's words |
| `retrieval-k16` | the same, with 16 passages |
| `retrieval-dedup` | the same, never the opening again as a passage |
| `retrieval-numbered-opening` | the same, with the opening's paragraphs numbered so they can be cited |
| `local` | no text in full and no passages: the selection's paragraph and the outline only |
| `full-no-outline` | the whole text, without the model's line per section |
| `full-question-first` | the whole text after the question (no shared prefix for a provider's cache) |
| `lang-explicit` | as shipped, with the question's language named outright when its script shows it |

`name@level` asks a variant at a reasoning level (`current@off,current@low,current@high`). This is how to bench
thinking for questions (`models.DEFAULT_THINKING["ask"]`).

To try an idea, add a function with `@variant("my-idea", "what it changes")` and run it beside `current`. If it wins on
the built-in set and on a QASPER slice, make the change in `notes.py` and run `current` again.

### What is measured

| measure | needs | meaning |
|---|---|---|
| `score` (± se) | `--judge` | correct 1, partial 0.5, incorrect 0, against the gold answers; for a question the text leaves open, correct means the answer says so. `± se` is the standard error over questions |
| `unans→abstain` | gold | on questions the text does not answer: the share where the answer says so |
| `false abstain` | gold | on answerable questions: the share where the answer claims the text is silent |
| `grounded` | `--judge` | the cited paragraphs bear out what they are attached to (yes 1, partly 0.5) |
| `ev hit`, `ev recall` | gold evidence | it cites a paragraph the evidence is in; the share of those paragraphs it cites |
| `F1` | gold | QASPER's token F1 against the gold answers (low for answers of 120 words; compare variants, not absolute values) |
| `bad cites` | | citations that name no paragraph given (`[[!n]]` in the reader) |
| `[[?]]` | | statements marked as the model's own |
| `too long`, `lang ok` | | over the word limit (not counted for CJK); answered in the question's script |
| `prompt tok`, `full text`, `s p50/p95`, `$` | | what it took |

### Eval sets

- `evals/data/ask-builtin.json`: two short texts written for this bench, an English paper and a Chinese report,
  both fictional and free to use. They have 16 questions about a passage, a section or the whole text, with answers
  far from the selection, numbers, questions the text leaves open (one a trap: "why" where it only says "that"), and
  questions asked in another language than the text's. The texts are short (14 and 10 paragraphs), so every
  paragraph is near every selection. It catches regressions in grounding, abstaining and language, but not the
  distance effects of a long text.
- **QASPER** (Dasigi et al., 2021, CC BY 4.0): questions about NLP papers, written from the title and abstract and
  answered by others who read the whole paper, with evidence paragraphs and unanswerable questions. It is the public
  set closest to Ask about the whole text:

  ```bash
  python3 -m evals qasper --download
  python3 -m evals qasper out/evals/qasper/qasper-dev-v0.3.json --papers 10 --per-paper 3
  python3 -m evals ask run --data out/evals/data/qasper-qasper-dev-v0.3-10.json --fold claude/claude-code/haiku \
      --variants current,retrieval --model ... --judge ...
  ```

  `--fold` writes the papers' levels first, as the app does. The long-text path reads the model's line for each
  section and paragraph, and without a fold those lines are the first sentence, cut to length, so it scores lower than
  it would in the app.

Other public sets that fit other features, not wired in yet: QASA (Lee et al., 2023, reasoning questions about papers),
PeerQA (2025, reviewers' questions with evidence) and LongBench's Qasper and MultiFieldQA parts for long texts;
SciTLDR (Cachola et al., 2020) for a paper's one-line summary (Takeaway/Topic); SummaC-style NLI checks for whether a
written level is faithful to its paragraph; FLORES-200 sentences for translation, though TextFold translates whole
sections with their formulas, which needs its own checks.

### Reading a result

A difference smaller than about twice `± se` is noise. Run `--repeat 3` or a larger QASPER slice before believing it.
Read the rows behind a number in `results.jsonl`: the answer, the judge's reason, and the prompt in `prompts/` show
whether a variant lost because of its context or because of the judge.
