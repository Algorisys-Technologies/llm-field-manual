# LLM Engineering Field Manual

**Read it:** https://algorisys-technologies.github.io/llm-field-manual/

1,097 engineering lessons from real Claude Code sessions across about 100 projects: an ERP port,
paint and vector editors, a UI component library, a hobby OS in Rust and Zig, language ports,
katas and narrated video pipelines. Every lesson comes from something that actually happened.

It is written for **forward deployed engineers and anyone who builds software with an LLM coding
agent**. The goal is that you can *judge* what the model produces, not only produce it. So each
lesson explains:

- **What happened:** the concrete symptom.
- **What's beneath:** the mechanism. This is the part that matters most.
- **Fix:** what worked, with a snippet where it helps.
- **Rule:** one line you or your agent can follow.
- **Working with the LLM:** where the model went wrong or right, and how to steer it.

## Start here

1. [00 · Principles](docs/kb/00-principles.md): the 12 lessons that recur in every stack.
2. [01 · Working with an LLM coding agent](docs/kb/01-llm-collaboration.md),
   [02 · Verification](docs/kb/02-verification-testing.md),
   [03 · Shell and processes](docs/kb/03-shell-processes-env.md).
3. The chapter for your stack. Full index: [docs/kb/README.md](docs/kb/README.md).
4. Copy Part 1 of [CLAUDE-rules.md](docs/kb/CLAUDE-rules.md) into your repo's `CLAUDE.md` or `AGENTS.md`.

## What's in the repo

| Path | Contents |
|---|---|
| `docs/kb/` | The 18 chapters and the agent rules, as Markdown |
| `docs/index.html`, `docs/app.js` | The reader served by GitHub Pages, built with [zen-ui](https://github.com/Algorisys-Technologies/zen-ui) web components: lesson cards, filters, search, tickable checklists, light and dark theme |
| `skills/agent-discipline/` | A Claude Code skill with the core checks, for the moments that go wrong most often |
| `tools/` | The pipeline that built this from session transcripts, so you can build your own |

## Build your own from your sessions

```text
~/.claude/projects/*/*.jsonl        session transcripts
  -> tools/distill.py               keep prompts, explanations, tool calls and errors
  -> agents + tools/EXTRACT_BRIEF.md   raw lessons per batch
  -> tools/parse_raw.py, assign.py  structured entries, grouped by chapter
  -> agents + tools/WRITE_BRIEF.md  chapters that merge duplicates and explain mechanisms
  -> tools/MERGE_BRIEF.md           later runs: merge new lessons into existing chapters
  -> tools/anonymize.py --map names.tsv   replace private names (keep the map out of the repo)
```

Transcripts contain your code, data and secrets. Keep the intermediate files private, and review
the output before you publish it.

## How this repo is maintained

This repo is **generated**. The knowledge base is written and updated in a private source
repository, where the real project, client and channel names live. A publish script copies the
chapters, the reader page, the skill and the pipeline scripts here, replaces those names with
generic labels, and refuses to publish if any are left.

So `docs/`, `skills/` and `tools/` are overwritten on every update. Corrections are welcome as
issues or pull requests: they are applied in the source and come back here with the next publish.
Only this README and the licence files are edited here directly.

## Notes

Internal product, client and channel names are replaced by generic labels (`erp-port`,
`paint-app`, `hobby-os`, "a client project", ...). Library versions and behaviour are as observed
in late 2026; check them against what you have installed, which is lesson one.

## Licence

Text: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Code in `tools/`, `skills/` and the reader page: [MIT](LICENSE-MIT). The reader bundles zen-ui, which is source-available under PolyForm Noncommercial 1.0.0, and marked (MIT); see [LICENSE](LICENSE).
