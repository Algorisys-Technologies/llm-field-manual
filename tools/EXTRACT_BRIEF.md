# Extraction brief: mining session digests into learnings

## Purpose
These digests are condensed Claude Code transcripts from one developer (The owner) working with Claude
across about 100 projects: an ERP, paint and vector design tools, a UI component framework (zen-ui),
an OS in Zig (hobby-os), Zig/Rust/C# ports, katas and YouTube content pipelines.

We are building a knowledge base for a **forward deployed engineer or any teammate who codes with an LLM**.
The reader must not only be able to *do* the thing but also **understand what is beneath it**: the mechanism,
the root cause, and the concept that makes the fix correct. Recipes without explanations are low value.

## Digest format
- `### USER`: the human's prompt. Watch for corrections ("no, that's wrong", "why did you…", frustration):
  they mark Claude's mistakes and the user's preferences.
- `**CLAUDE:**`: the assistant's prose (explanations, diagnoses, summaries).
- `  - Tool: input`: tool calls. `<TOOL_ERROR>` / `<TOOL_OUTPUT(err-like)>` are failures.
- An error, then attempts, then success forms a troubleshooting story. Reconstruct it.

## What to extract (only non-trivial, reusable lessons)
1. **mistake**: an error that Claude or the human made, especially a *recurring* one.
2. **troubleshooting**: a symptom, then the diagnosis path, then the root cause and the fix.
3. **research**: findings about libraries, APIs, platforms, versions, or comparisons between options.
4. **pattern**: an architecture, design or code approach that worked (or failed), and why.
5. **llm-workflow**: lessons about working with Claude or LLMs. Cover prompting, how to verify output,
   where the model went wrong (hallucinated APIs, overclaimed "done", skipped tests, over-engineered),
   and how the human steered it.
6. **tooling**: build systems, package managers, CI, git, editors, Claude Code features, hooks, MCP.
7. **concept**: an underlying idea that had to be understood, such as Zig comptime, Angular change
   detection, CSS cascade layers, video encoding or OS boot.

Skip trivia, one-off typos, and anything not reusable outside that one moment.
NEVER copy secrets, API keys, tokens, passwords, emails or customer personal data. Write `<redacted>` instead.

## Output format
Append to your output file as you go (do not keep everything in memory). Each entry:

```
### <short imperative or descriptive title>
- **Category:** mistake | troubleshooting | research | pattern | llm-workflow | tooling | concept
- **Stack/Tags:** e.g. zig, angular, signals, ffmpeg, bun, css
- **Source:** <project> / session <8-char id> (date)
- **Context / Symptom:** what was happening, the exact error message if there was one
- **Root cause (what's beneath):** the real mechanism, explained so a mid-level engineer understands it
- **Fix / Approach:** what worked, with a small code or command snippet if it helps
- **Why it works:** the concept that makes the fix correct
- **Prevention / Rule of thumb:** a one-line rule a future engineer (or CLAUDE.md) could follow
- **LLM angle (optional):** what the model got wrong or right, and how to steer it
- **Recurrence:** once | several times | across projects
```

Aim for depth over count: about 25–60 strong entries per batch. Merge duplicates inside your batch.
When the same lesson appears several times, keep one entry and note the recurrence.

## Process
1. Read each assigned file in chunks with the Read tool (offset/limit, about 1500 lines at a time) until done.
   Large files need many chunks. Do not skip parts of a file.
2. After each chunk, append the new entries to your output file with Bash (`cat >> file <<'EOF'`).
3. At the end, add a `## Batch summary` section to the file: the top 10 cross-cutting themes you saw, and
   the user's evident preferences and pet peeves about how Claude should work.
4. Reply with only: the number of entries and the 5 most important themes, in under 150 words.
