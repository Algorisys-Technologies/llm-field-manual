# 00 · The principles: what 2,300 lessons have in common

> About 100 projects were built with Claude Code: an ERP, paint and vector editors, a UI component library, an OS, language ports, katas and video pipelines. The same few lessons came up again and again in every stack.
>
> This chapter states them once, explains the mechanism behind each, and points to the chapters where they show up in detail.
>
> **Read this first.** If you remember nothing else, remember these.

---

## 1. A check you have not seen fail proves nothing

**What happens.** A new test passes. The fix is "verified". Later it turns out the test never ran
(filtered out, cached, skipped, lazily compiled away), or it would also have passed on the broken
code, or the verifier was checking zero items. This was the single most repeated lesson, in every
project and every language.

**What's beneath.** A test is a claim: "if the code is wrong, this goes red". A green result only
carries information if red was possible. Many things silently remove that possibility:
- the test runner's filter or cache (`zig build test` caches results; Go caches passing packages);
- lazy compilation (Zig does not compile a function that no test references);
- an assertion that copies the logic it tests;
- a loop over an empty list, a `catch {}` around the assertion, a poll loop whose predicate is never true;
- a run against a dead dependency (database down, disk full, stale server on the port).

**Do this.** Make every new test fail first: run it against the old code (`git worktree add ../old HEAD~1`)
or with the fix stashed. Print the denominator ("checked 412 of 412 rows"). Treat "0 examined" and
"0 tests ran" as failures. When you build a verifier, plant a fault and prove it catches it.
→ Chapter 02.

## 2. Verify against the real thing, not a proxy and not memory

**What happens.** "Tests pass", "I edited the file", "the build is green" were reported as "it
works", but the live page was blank, the bundle did not contain the change, or the published
package was missing a file. Separately, versions, APIs and statutory tax rates recalled from the
model's memory were wrong again and again.

**What's beneath.** Each proxy covers only part of the path to the user. The browser, the encoded
video, the installed tarball and the remote git ref are the ground truth. An LLM's knowledge of a
library is a snapshot from training time. Fast-moving toolchains (Zig master, Solid 2, new npm
majors) change faster than any snapshot, and the model cannot tell which of its facts are stale.

**Do this.** Check the real artifact: drive the real browser, `ffprobe` the MP4, `npm pack` and install
the tarball fresh, grep the live bundle for the new string, `git ls-remote` after a push. For APIs, read
the **installed** source (`node_modules/**/*.d.ts`, `~/.cargo/registry`, `zig/lib/std`, `go doc`), not
blogs and not memory. For any number that matters (tax rate, limit, version), record where it came
from and whether it was verified. → Chapters 01, 02, 08.

## 3. Pipes, filters and wrappers hide failures

**What happens.** `make test | tail -20` reported success while the suite failed. `pkill -f server`
killed the agent's own shell (exit 144). A scanner that crashed printed "0 findings". A trimmed
output hid a rejected `git push`.

**What's beneath.** In a shell pipeline the exit status is the status of the **last** command, so
`failing | tail` exits 0 unless `set -o pipefail` is on. `pkill -f pattern` matches against the full
command line of every process, and the shell running `pkill -f server` has "server" in its own
command line. Anything that reformats output (grep, tail, a summarizing tool) can drop the one line
that said "error".

**Do this.** Gate on real exit codes: `set -euo pipefail`, `cmd && next`. Kill by PID (`$!`, a pidfile,
`ss -ltnp` for the port owner), never by a broad pattern. When a tool reports "nothing found", confirm
it actually ran. → Chapter 03.

## 4. "Flaky" is a finding, not an explanation

**What happens.** Timeouts were blamed on "machine load". The real causes included a crash-looping
Docker stack, a 300 s timeout on a step that had grown to 650 s, Vite hot reload during a test, a full
disk, a test database shared with the dev server, and real race conditions.

**What's beneath.** A flaky test is a test with a hidden input: time, ordering, shared state, the
host. "It passed on rerun" means the hidden input changed, not that the code is correct. Intermittent
memory leaks were sometimes races.

**Do this.** Rerun the failing test alone and in a loop. Check the host (`df -h`, load average,
suspend, other sessions). Replace sleeps with waits for a precise ready condition. Isolate state
(separate DB, fresh browser context). Report honestly: "root cause not found" is acceptable;
"flaky, ignored" is not. → Chapters 02, 03.

## 5. Report what you actually verified, with numbers

**What happens.** The most common correction from the project owner was about overclaiming: "done"
while the suite was still running, "verified" when only a syntax check ran, "merged" without
checking.

**What's beneath.** A status report is itself a check that other people rely on. If it blurs "built",
"unit-tested", "browser-tested" and "checked live", the reader cannot judge risk. LLMs tend to
summarize optimistically and to merge "I intended to" with "I did".

**Do this.** Separate the levels: compiled / unit-tested / driven in a real browser or VM / checked live.
Give counts ("47 passed, 0 failed, 2 skipped on commit abc123"). Name what was **not** checked.
Disclose your own mistakes first and plainly. → Chapter 01.

## 6. Autonomy has a scope; irreversible actions stay with a human

**What happens.** The owner runs long unattended sessions ("keep going, I'll review in the morning").
They work well inside clear limits and go wrong when the agent widens its own scope: merging to main,
publishing to npm, force-pushing, deleting files to free disk space, killing other sessions'
processes, writing to a block device.

**What's beneath.** Reversibility is the line. A commit on a feature branch costs nothing to undo. A
published npm version is immutable. A deleted paid asset (a generated voiceover) costs money to
recreate. "Keep going" authorizes progress, not escalation of privilege.

**Do this.** Each phrase has a scope: "commit" is not "push", "push" is not "ship it", and "ship it" is
not "npm publish" (that needs its own yes, every time). Commit per green step on a feature branch.
Before anything irreversible, stop and hand the human the exact command. Never touch processes,
ports, branches or files you did not create. Dry-run every destructive command. → Chapters 01, 04.

## 7. Write decisions down where the next session will find them

**What happens.** Context compaction, a dropped session, or a new agent lost a decision that had been
agreed an hour earlier, and the same mistake was made again. The owner's pet peeve: "repeating a
mistake that was already explained but never written down".

**What's beneath.** An LLM agent has no memory between sessions except files. The conversation
summary after compaction is lossy. Anything that is not in the repo (AGENTS.md, CLAUDE.md, HANDOFF.md,
a spec's Decisions section, an ADR, a memory file) is effectively forgotten.

**Do this.** Record each decision with its reason, in the repo, in the same commit as the change.
Keep HANDOFF.md current during long runs. When a rule changes, update every place it is written.
When the owner says "going forward", promote it to AGENTS.md/CLAUDE.md. → Chapter 01.

## 8. When you find one bug, sweep for its siblings

**What's beneath.** A bug is usually a broken assumption, not a broken line. The same assumption
("blocks are a flat list", "ids are global, not per tenant", "the transaction is the pool") is copied
into the client, the server, the exporter and the watcher. Fixing one site leaves the others live,
and the most dangerous ones are code that deletes or reconciles data.

**Do this.** After a fix, name the assumption and grep the whole repo for it. → Chapters 10, 11.

## 9. Measure before deciding; a reference beats an opinion

**What happens.** Planned rewrites and dependency swaps targeted the wrong cost. Ports drifted from the
system they copied.

**Do this.** Profile or load-test first. When porting, the upstream system is the spec: run it as an
**oracle** and diff outputs (the erp-port port was checked against a live ERPNext). Seeds with
self-checking invariants ("the books tie out") caught bugs that unit tests did not. → Chapters 09, 12.

## 10. Scripted edits must prove they matched

**What happens.** Python heredoc and sed edits applied half a change, hit the wrong line, or silently
did nothing; an apostrophe in a comment ended a `sh -c '...'` quote three separate times; a JSON file
was re-serialized and its formatting churned.

**Do this.** Every scripted replacement asserts it matched exactly once (`assert s.count(old) == 1`).
Edit structured files through a parser and keep formatting byte-stable. Quote heredoc delimiters
(`<<'EOF'`). Re-read the result and check `git diff` before committing. → Chapter 03.

## 11. The shared machine is part of the system

**What's beneath.** Several Claude sessions, dev servers, Docker stacks and browsers share one laptop.
Disk fills, ports collide, oomd kills a cgroup, one session's `pkill` hits another's server. Failures
that look like code bugs are often the environment.

**Do this.** Check `df`, load, ports and other sessions before blaming code. Use spare ports and your
own test DB. Run long jobs as `systemd-run --user` units so they survive the session. → Chapters 03, 16.

## 12. Security is enforced by mechanism, not by intention

**What's beneath.** The model will not reliably remember not to print a secret. Secrets leaked into
transcripts, a public mirror and a release note in these sessions; each time the fix was rotation and
a mechanism. Mechanisms work: default-deny tools, secret scans that abort a publish, tenant ids taken
from the token and not the payload, no third-party dependency or Docker image without approval, and
`--ignore-scripts` for untrusted packages.

**Do this.** Never read `.env` or credential files. Scan before every publish. Scope every query by
owner/tenant. Treat downloaded code and model output as untrusted input. Run the `owasp` skill before
PRs. → Chapter 15.

---

## Team working agreements (how this team works with Claude)

These are the conventions behind the lessons. New team members should follow them, and an agent
should find them in each repo's AGENTS.md/CLAUDE.md.

- **Terse steering, decisive agent.** Prompts are short ("continue", "status?", "your pick", "ship it").
  The agent decides details, recommends one option with a reason at real forks, interprets typos
  sensibly, and says how it read an ambiguous instruction instead of stopping to ask.
- **Asks are for real decisions only:** architecture, third-party dependencies, licences, product
  shape, money (paid API credits), and anything irreversible. Present a comparison and one
  recommendation.
- **Spec first, then a failing test, then code.** One feature per commit. Docs, README, CHANGELOG,
  release notes, What's New and HANDOFF ship in the same commit as the code.
- **Ship rituals are explicit.** "Ship it" means: full gate green → version bump → release note → docs →
  fast-forward dev → main → push each ref and read it back → publish → verify the live artifact.
  npm publish and making a repo public need their own explicit yes.
- **Repo rules override defaults.** Several repos forbid AI attribution in commits; the repo's rule wins
  over the agent's default and must survive context compaction.
- **Dependencies are a decision.** Free/MIT only, each one justified, third-party parts behind one owned
  boundary; some products (zen-ui) ship with zero third-party runtime dependencies.
- **Privacy.** Never send personal data to outside services; never put secrets, client names or other
  companies' names in public history. Reference implementations under restrictive licences are for
  reading, never copying.
- **Plain writing.** Short sentences, no hype, no em dashes, no AI tells (see the `ste80-humanizer` skill).
- **Status reports** lead with the answer, use tables and counts, name the repo, branch and commit, and
  list what is waiting on a human.
