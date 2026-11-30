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
| **Ask** about a passage, a section or the whole text (`ask`) | `notes.prompt`, `ask`, `wanted`, `open_more` | the reader asks | one, or two from the map (the last 6 turns go along) | by the settings' context (`lean`, `auto`, `full`): **the text in full**, paragraphs numbered, when it is at most `FULL_TOKENS` (20k; `full`: up to `FULL_MOST`, 60k); else its **map**: the abstract, every section's summary and every paragraph's point, numbered (at most 15k tokens), then in the authors' words the selected paragraph and the two either side (or the selected section's, 6k at most), 5 (8) passages by IDF over the question's words, and the paragraphs the last answer cited; then where the reader is and at which level, the selection, earlier turns, the rules (cite `[[n]]`, own inference `[[?]]`, 120/200 words) | answer, one-sentence takeaway, two next questions; from the map also `need`: paragraphs or sections it wants in the authors' words | from the map, the paragraphs it asked for or cited unread are given in a second call (12k tokens at most, once); numbers turned into paragraph ids; an id written out in full becomes `§n`; `[[!n]]` for a number that names nothing; a model that says the text is too long gets the map at once |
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
| ask about a passage (map, first call) | 1 | 4,300 | |

One generation in its own language plus one translation is 43 calls and about 66k prompt tokens, 7.8× the text.
The fold alone sends 4× the text, because every section repeats the title, abstract, outline and about 700 tokens of
rules.

### Calls as made

Through Claude Code (`claude -p`), from the `TEXTFOLD_PROFILE` log of the runs below:

| task | model | s p50 | s p95 | prompt tokens (mean) | reply tokens |
|---|---|---|---|---|---|
| ladder | Haiku | 14.1 | 34.7 | 1,737 | 311 |
| ask (built-in set) | Haiku | 7.0 | 10.2 | 1,247 | 214 |
| ask, the text in full (QASPER) | Haiku | 8.1 | 10.4 | 8,100 | 285 |
| links (QASPER) | Haiku | 22.0 | 52.4 | 2,375 | 416 |
| judge (eval only) | Sonnet | 2.6 | 6.0 | 649 | 73 |


### The Ask bench

**Before the map** (the Ask of `fd851e8`: the text in full up to 60k tokens, else an outline, the opening and five
passages). Built-in set, 16 questions × 3 samples, Haiku answering through Claude Code, Sonnet judging. The texts are
short, so `current` always gives the text in full:

| variant | score ± se | unanswerable → says so | grounded | lang ok | prompt tokens |
|---|---|---|---|---|---|
| current | 0.99 ± 0.01 | 1.00 | 0.96 | 0.96 | 1,191 |
| lang-explicit | 0.97 ± 0.03 | 1.00 | 1.00 | **1.00** | 1,202 |
| long path (outline, opening, 5 passages) | 0.97 ± 0.03 | 1.00 | 0.93 | 0.98 | 1,370 |
| long path, the opening numbered | 0.96 ± 0.03 | 1.00 | 0.92 | 0.98 | 1,301 |
| outline and the selection only, one sample | 0.78 | 1.00 | 0.69 | 1.00 | 1,127 |

Haiku nearly saturates this set: the scores are all within noise of one another, except where the passages are taken
away (far from the selection 0.50 against 1.00, a question in another language 0.00). Every variant said so on all
three questions the text leaves open, the trap included ("why is it harder in the rain?", where the text says only
that it is). The set is a regression guard: it catches a change that breaks grounding, abstaining or language, but it
is too easy to tell good contexts apart. QASPER is for that. What it did show:

- **Language**: the English question about the Chinese report was answered in Chinese in 6 of 13 samples without
  `lang-explicit`, and in 0 of 3 with it. The judge gave those answers full marks, since it grades content, so `lang
  ok` is what catches this.
- **A gold answer can be the error.** Nearly every variant scored 0.5 on "does it raise costs?". The text gives no
  money costs, only +12% truck mileage, so "costs are not stated, but mileage rose 12%" was the more careful answer.
  The gold answer is corrected. Read the rows behind a low score before blaming the prompt.

**On QASPER, with the map** (the Ask of this branch). 8 papers of QASPER's dev set (8k to 15k tokens each), 17
questions, one sample each. The papers are folded by Haiku first, as the app would, so the map holds the model's lines;
Haiku answers, Sonnet judges:

| variant | score ± se | evidence hit | prompt tokens (both calls) | second call | s p50 |
|---|---|---|---|---|---|
| current: the text in full (under 20k) | **0.94 ± 0.04** | **0.94** | 8,100 | – | **8.0** |
| lean: the map, then the paragraphs it asks for | 0.88 ± 0.07 | 0.82 | 7,263 | 76% | 16.3 |
| lean-one-call: the map, no second call | 0.79 ± 0.10 | 0.88 | 3,607 | – | 7.1 |
| lean-no-passages: the map, no passages by the question's words | 0.85 ± 0.08 | 0.71 | 6,813 | 100% | 14.7 |

- **For a paper, the text in full is the better context on every axis.** For papers of this length the map saves
  only 10% of the tokens. Three in four questions ask for a second call, so it takes twice as long, and it scores
  and cites lower. `auto`'s threshold (in full up to 20k tokens) is right for papers. Whether 20k should be higher is
  the next question, run with `full` on longer texts.
- **The map's second call earns its cost.** One call from the map loses 0.15 and is worse on 4 questions, better on
  none. The second call is most of the difference between `lean` and `lean-one-call`.
- **The passages by the question's words still matter** when the model can ask: without them the evidence hit falls
  from 0.82 to 0.71 and every question needs a second call.
- With 17 questions, only the gap between the full text and one call from the map is clearly more than noise. A
  larger slice (`--papers 30 --per-paper 4`, 83 questions) would settle the rest; with four variants that is about
  $8 at these models' prices (this run: about $1.5 for the answers and the judge, $0.4 for the fold), most of it the
  judge.

From the profile log of this run: a fold call took 14.1 s at p50 and 34.7 s at p95 (Haiku through Claude Code), and
the links call 22 s. Folding 8 papers took 137 fold calls. The judge cost ten times what the answers did.

## Issues and opportunities

Each item says how it was found and how to check a fix (a variant to run against `current`).

1. **An answer in the text's language to a question in another one.** Haiku answered the English question about the
   Chinese report in Chinese in 6 of 13 samples. The prompt says "Answer in the language the question is written
   in" and never names that language. `lang-explicit`, where the code names the language when the script shows it
   (CJK, or Latin against a CJK text), answered in English in 3 of 3 at the same score. This is the cheapest fix
   here: one sentence, about 30 prompt tokens, in `notes._rules`.
2. **Before the map, the opening of a long text could not be cited.** The abstract was given as an unnumbered
   `Opening:`, and one answer said outright that a figure "is in no numbered paragraph". The map
   (`4b14921`, `f2d76f8`, merged on this branch) numbers every paragraph, the abstract's included, and counts the opening
   as given. This is fixed; the bench's `lean` variants check it stays so.
3. **A fact outside a paragraph's key sentence is invisible from the map unless the model asks for it.** "A
   cross-encoder of 110 million parameters", a second sentence, was answered as "not given" when only the points were
   shown. The map's second call (`need`) is the remedy, and `lean-one-call` against `lean` measures what it buys.
   Retrieval stays lexical (IDF over word bags), so a Chinese question about an English text shares no words with it
   and finds no passages. On QASPER, `lean-no-passages` cut the evidence hit from 0.82 to 0.71, so passages still
   matter once the model can ask. For texts long enough to need the map, retrieval that also works across languages
   (over the paragraphs' translations and levels, or reranked by a cheap model) is worth trying, as a `lean` variant.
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
