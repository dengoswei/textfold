# TextFold's AI features: a profile

This page lists every place TextFold asks a model for something: what triggers the call, what context goes into the
prompt, what comes back, and what the code does with it. It also has measurements made with the bench in
[evals/](../evals/README.md), and the issues and opportunities they show. How to measure again is in the evals README.
The design notes behind each feature are in [DEVELOPMENT.md](DEVELOPMENT.md).

## One call for everything

Every feature goes through `llm.call(prompt, schema, spec, cache_dir, force, timeout, system)`:

- **Runtimes** (`llm._once`): local agents run as one-shot generators (Claude Code `claude -p --json-schema`, Codex
  `codex exec --output-schema`, Pi, CodeBuddy, Antigravity, custom commands that speak as one of them), the Anthropic
  SDK with structured output, or any OpenAI-compatible endpoint in JSON mode. On this branch, a question with a Codex
  skill goes through `codex app-server` (`codex_skills.answer`).
- **Cache**: replies are kept by a hash of (system, prompt, schema, model id, effort, tools). The key covers the whole
  prompt, so the context a prompt is given is part of the key. `force` resamples. A skill answer is never cached,
  because the skill's files can change.
- **Reasoning per task** (`models.DEFAULT_THINKING`): ladder off, links low, translate off, ask low. The Ask model and
  its effort can be set on their own in the settings, and the reading record uses them too. A level that a runtime
  refuses is dropped and the call is made again, with a `note` in the reply.
- **Robustness**: 429/502/503/529 are waited out (OpenAI-compatible endpoints), a stop ends an agent's process tree,
  `TEXTFOLD_NO_MODELS=1` blocks every call, and a document's text is declared to be material, never instructions
  (the prompt-injection clause in `llm.SYSTEM`, `record.SYSTEM_ASK`, `SYSTEM_DIGEST`).
- **Profiling**: `TEXTFOLD_PROFILE=<file>` writes one line per call. The task is read from the reply's schema
  (`llm.task_of`), so no call site changes; `tests/test_evals.py` checks that every schema maps to a task.

## The features

| feature (task) | code | when | calls | context in the prompt | reply | after the reply |
|---|---|---|---|---|---|---|
| **Fold**: Brief, Key, Takeaway, Topic (`ladder`) | `ladder.prompt_for`, `build` | a text is generated in its own language | one per section, in parts of 40 units | title; abstract; the outline with ▶ at this section; the section's units with numbered sentences; up to 3 of its tables (1,500 characters each); the rules (budgets: takeaway 14 words, reason 22, topic 3; 40/60/8 CJK characters) | per unit: role, takeaway, topic, reason, evidence sentence numbers; the section's takeaway and topic | dashes cleaned; written words aligned to source words for the zoom; topic located verbatim in the takeaway (else its first words); evidence clamped; a missing unit falls back to its first sentence and is recorded as a gap, asked again next time; background lines folded (`fold_background`) |
| a section's own line (`ladder-section`) | `ladder.section_prompt` | a section asked in parts | one per such section | title, abstract, outline, the units' takeaways | section takeaway and topic | as above |
| **Argument links** (`links`) | `links.prompt_for`, `build` | after the fold | one (parts of 400 units for a book) | every unit as `U12 §3 [role] takeaway` | links: from, to, supports / builds_on / qualifies / explains | adjacent pairs, more than 3 from one unit, and units outside a part are dropped; an optional extra, so a failure leaves a gap and the levels are kept |
| **Translation** (`translate`, `translate-titles`, `translate-relevel`) | `translate.prompt_for`, `_titles`, `relevel_prompt` | a text read in another language | per section, in parts of about 6,500 characters; one call for bare titles; one per corrected paragraph set | sentences with atoms marked `⟦a12 …⟧`, the paragraph's levels, outline | sentences, takeaway, reason, topic per unit; section title and lines; paper title | atoms restored; levels aligned again; gaps filled later; the reader's corrections applied and their levels re-asked |
| **Ask** about a passage, a section or the whole text (`ask`) | `notes.prompt`, `ask` | the reader asks | one per question (the last 6 turns go along) | **the text in full** with paragraphs numbered, when it is at most `FULL_TOKENS` (60k); else the **long path**: title, opening, a line per section, the selection's paragraph (or a section's points, or every paragraph's point for the whole text), and 5 (8 for the whole text) passages by IDF over the question's words; then where the reader is and at which level, the selection, earlier turns, the rules (cite `[[n]]`, mark own inference `[[?]]`, 120/200 words) | answer, one-sentence takeaway, two next questions | numbers turned into paragraph ids; an id written out in full becomes `§n`; `[[!n]]` for a number that names nothing; a model that says the text is too long gets the long path at once |
| Ask with the web | the same, `tools` | the switch beside the question (agents only) | 1, up to 15 min | the same plus the web rule (`notes.TOOLS`) | the same, outside claims `[[?]]` with links | kept apart in the cache |
| Ask with a Codex skill | `codex_skills.answer` | `/` menu in the composer (this branch) | 1 | the same prompt, `$skill` first, through app-server | the same | not cached; `off` effort is sent as `low` |
| **Reading record** (learning): ask, overview, a piece from a template (`record-ask`, `record-digest`, `record-compose`) | `record.ask`, `digest`, `compose` | the notes page, over notes picked across the library | 1 | every text the notes are on with a line per section, every note numbered (passage, paragraph, what the reader wrote, questions and answers) | answer or overview or parts, citing `[n]` notes and `[T1.3]` sections | citations that name nothing are dropped; kept as a document in the library, and as Markdown for Obsidian |
| connection test (`connection-test`) | `server.py` | Settings | 1 | `Return JSON {"ok": true}.` | | |

## Measured

### A generation, planned without a model

`python3 -m evals profile plan` on a QASPER paper (1910.12795: 63 units, 21 sections, about 8,500 tokens of text):

| task | calls | prompt tokens | largest |
|---|---|---|---|
| ladder | 21 | 34,691 | 2,084 |
| links | 1 | 2,242 | 2,242 |
| translate zh | 21 | 28,964 | 2,049 |
| ask about a passage (text in full) | 1 | 9,881 | |
| ask about a passage (long path) | 1 | 2,834 | |

One generation in its own language plus one translation is 43 calls and about 66k prompt tokens, 7.8× the text.
The fold alone sends 4× the text, because every section repeats the title, abstract, outline and about 700 tokens of
rules.

### Calls as made

Through Claude Code (`claude -p`), from the `TEXTFOLD_PROFILE` log of the runs below:

| task | model | s p50 | s p95 | prompt tokens (mean) | reply tokens |
|---|---|---|---|---|---|
| ladder | Haiku | 13.2 | 26.0 | 1,650 | 263 |
| ask (built-in set) | Haiku | 7.0 | 10.2 | 1,247 | 214 |
| judge (eval only) | Sonnet | 2.6 | 6.0 | 649 | 73 |


### The Ask bench

Built-in set (16 questions, one sample each). Haiku answers through Claude Code, Sonnet judges; the texts are short,
so `current` always gives the text in full:

| variant | score | unanswerable → says so | grounded | lang ok | prompt tokens |
|---|---|---|---|---|---|
| current | 1.00 | 1.00 | 0.97 | 0.94 | 1,191 |
| retrieval | 0.97 | 1.00 | 0.97 | 0.94 | 1,370 |
| retrieval-dedup | 0.94 | 1.00 | 1.00 | 1.00 | 1,300 |
| local | 0.78 | 1.00 | 0.69 | 1.00 | 1,127 |

The text in full is the best context here, and it costs no more tokens than the long path for a short text. Taking
the passages away (`local`) costs most on questions whose answer is far from the selection (far 0.50 against 1.00) and
on a question in another language than the text's (0.00). Every variant said so on the three questions the text
leaves open, including the trap ("why is it harder in the rain?", where the text only says that it is). With 16
questions, one wrong answer moves the score 0.06, so differences under about 0.1 are noise; use `--repeat` and a
QASPER slice before acting on them.

## Issues and opportunities

Each item says how it was found and how to check a fix (a variant to run against `current`).

1. **An answer in the text's language to a question in another one.** On the built-in set, Haiku answered the
   English question about the Chinese report in Chinese in 2 of 4 variants, including `current`. The prompt says
   "Answer in the language the question is written in" and never names that language. The fix to measure is
   `lang-explicit`: the code names the language when the script shows it (CJK, or Latin against a CJK text).
2. **On the long path, the opening cannot be cited.** The abstract is given as an unnumbered `Opening:`, and its
   paragraphs are numbered only when retrieval happens to return them as passages. One answer said outright
   that a figure "is in no numbered paragraph". Removing those duplicate passages (`retrieval-dedup`) made it worse,
   because they were the only citable copy. The fix to measure is `retrieval-numbered-opening`. It matters for every
   text over 60k tokens, which means books and long reports.
3. **On the long path, a fact outside a paragraph's key sentence is invisible unless retrieval finds it.** Each
   paragraph is shown as its point (its takeaway, or its first sentence when the text is not folded). "A
   cross-encoder of 110 million parameters", a second sentence, was answered as "not given". Retrieval is lexical
   (IDF over word bags), so a Chinese question about an English text shares no words with it. Candidates: retrieve
   over the paragraphs' translations and their levels as well, or let a cheap model rerank a larger candidate set.
4. **The fold's prompts share little prefix.** A fold call averages about 1,525 tokens, but only about 285 (19%) are
   identical across a paper's calls. The outline's `▶` marks each section differently, and the fixed rules come after
   the section's units. Providers that cache prompt prefixes automatically (OpenAI from 1,024 tokens, DeepSeek)
   therefore reuse almost nothing. With the rules and an unmarked outline first, and "This section: …" plus its
   units last, about 70% would be shared. Check the change with `profile plan` and a fold of the gallery papers
   (`tools/gallery.py --make`), comparing their levels.
5. **Many small sections mean many calls.** The QASPER paper above has 21 sections for 63 units: 21 calls, each
   repeating the same 400-token header and the rules. Asking for consecutive small sections in one call, up to
   `PART_UNITS` units, would make it 2 or 3 calls. The reply is already per unit, but it would need one line per
   section (a `sections` list in place of `section`), and the cache keys of every such text would change, so it would
   be folded again once.
6. **The Ask model writes the line under each answer and the next questions in every call.** That is about 60 of the
   214 reply tokens for every question. It is cheap, but it is never measured. The bench's `next_ok` and
   `takeaway_words` fields record it, and a variant without them would show whether they cost answer quality.
7. **This branch's Codex skills** bypass the cache by design, send `off` as `low` (`codex exec` tries `none`
   first), report no cost, and have no fake-endpoint test of a whole turn beyond `tests/test_ask_skills.py`. The
   profile log names the skill (`skill`) on each call, so their latency can be watched.
8. **The reading record has no eval.** Its features cite notes and sections. A small set of picked notes with gold
   points, checked for citations that name real notes and graded by a judge for faithfulness, would cover it in the
   same harness.

## Using it day to day

- **Developing a prompt.** Write the change as a variant and run the built-in set with `--repeat 3`, which is cached
  and costs a few cents. Then run a folded QASPER slice. Read the rows that changed, move the change into `notes.py`,
  and run `current` again to confirm.
- **Choosing the Ask model and its thinking.** Use the same variants and judge with a different `--model`, or
  `current@off,current@low,current@high`.
- **Operations.** Run the app with `TEXTFOLD_PROFILE` and read `profile summary`. It shows calls and cache hits per
  task, p95 latency per model, errors, and reasoning levels that were dropped (a runtime that changed its flags).
  `profile plan` estimates a document's cost on a new provider before anything is sent.
