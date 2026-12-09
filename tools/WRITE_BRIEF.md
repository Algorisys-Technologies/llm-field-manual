# Writing brief: turn raw learnings into knowledge base chapters

## Who reads this
A **forward deployed engineer**, or any teammate who builds software **with an LLM coding agent**
(Claude Code), joining a team that has already shipped an ERP, paint and vector design tools, a UI
component library (ui-kit), an OS in Zig, Rust/Go/C# ports, katas and video-content pipelines.
They are competent but new to these stacks. The goal: they do not only *produce* working code with
an LLM, they **understand what is beneath it**, so they can judge the model's output, debug when it
breaks, and steer it.

## Your input
One or more files in `chapters_in/`. Each holds raw entries mined
from about 2,300 real sessions (fields: Category, Tags, Source, Context/Symptom, Root cause, Fix,
Why it works, Prevention, LLM angle, Recurrence). The same lesson often appears several times from
different projects or batches. **Read every entry** (use Read with offset/limit; the files are long).

## Your output
For each input chapter `NN-name.md`, write `kb/NN-name.md`.
Write it in sections as you go (Write the first part, then append with Bash heredocs), so a long chapter
is not lost if your context is compacted.

### Chapter structure
```
# NN · <Chapter title>

> One paragraph: what this chapter covers and why it matters for someone coding with an LLM.

## Mental models
3–7 short sections. Each explains one underlying concept the lessons depend on, from first
principles, the way a senior engineer explains it at a whiteboard (for example "Why a pipe hides an
exit code", "What comptime actually executes", "Why a passing test can prove nothing").
Use a small diagram (ASCII or a fenced mermaid block) where it really helps.

## Lessons
Group into ### sub-topics. Each lesson:

#### <Lesson title as a rule or a sharp observation>
**Seen in:** projects, and how often (once / several times / across projects)
**What happened:** the concrete story: symptom, exact error text if useful.
**What's beneath:** the real mechanism. This is the most important part; explain it fully.
**Fix:** what worked, with a short code or command snippet when it clarifies.
**Rule:** one line a future engineer or a CLAUDE.md could adopt.
**Working with the LLM:** (only when relevant) what the model got wrong or right, and how to steer it.

## Checklist
10–25 imperative one-line checks distilled from the chapter.

## Rules for CLAUDE.md
5–15 rules phrased as instructions to an AI coding agent, ready to paste.
```

## Quality rules
- **Merge duplicates aggressively.** One strong lesson with "Seen in: ui-kit, erp-port, paint-app
  (5×)" beats five weak ones. Recurrence across projects is itself a signal: say so.
- **Depth over count.** Typical chapter: 25–70 lessons. Drop trivia and one-off typos. Keep every
  lesson that teaches a mechanism.
- **Teach the mechanism.** If an entry's root cause is thin, use your own expertise to explain the
  underlying concept correctly. If you are not sure that an explanation is correct, say what is
  known and mark the rest "(unverified)". Do not invent facts, versions or numbers.
- Plain, clear English: short sentences, active voice, no hype, no filler.
- **Privacy:** never include secrets, tokens, keys, passwords, emails, personal data, or customer
  data. Refer to client work generically ("a client project", "a client demo"). Keep a private list of
  client project names outside this repo and pass it to the writers; never commit it.
- Do not modify any file other than your output files. Do not run project code.

## When done
Reply with only: per chapter, the lesson count and the 3 lessons you consider most valuable for a
newcomer; under 150 words in total.
