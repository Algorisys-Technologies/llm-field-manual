---
name: agent-discipline
description: Field-tested checks distilled from 1,097 lessons in ~100 real Claude Code projects. Load BEFORE any of these moments - reporting work as done, verified or "tests pass"; calling a failure flaky, pre-existing or load-related; killing or restarting a process or dev server; running a scripted multi-file edit (sed, Python, heredoc); deleting, pruning or cleaning up; committing, pushing, merging, releasing, publishing or "ship it"; writing code against a library API or version from memory; resuming after a disconnect or context compaction.
user-invocable: true
---

# agent-discipline

Each section is a short gate for one risky moment. The *why* behind every rule is in the knowledge
base at https://algorisys-technologies.github.io/llm-field-manual/ (chapter numbers in brackets; source in `docs/kb/` of the llm-field-manual repo). Follow the repo's own
AGENTS.md/CLAUDE.md first; where it is stricter, it wins.

## Before you say "done", "verified" or "tests pass"  [02, 01]
- [ ] Did you see each new test **fail** on the unfixed code? (`git worktree add ../base <base-sha>` or
      `git stash push -- <fix files>`, then confirm the revert took effect.) If not, do it or say so.
- [ ] Do you have a **count** of what ran (tests, rows, pages, frames), and is it non-zero and plausible?
- [ ] Is the exit code the measured command's own? (No `| tail`, `| grep`, `$?` after a pipe.)
- [ ] Did it run on the commit you are reporting, against **your** freshly started server or build?
- [ ] For UI: opened in a real browser, console errors captured, screenshots read (light, dark, ~390 px)?
- [ ] For artifacts: checked the real thing (ffprobe, packed tarball in a clean project, live bundle)?
- [ ] Report format: **verified** (numbers, commit) / **from a subagent, not re-checked** /
      **not checked** / **waiting on the user**. Your own mistakes go first.

## Before calling something flaky, pre-existing or "load"  [02, 03, 14]
- [ ] Ran it alone, several times? Ran it on the base commit in a worktree?
- [ ] Checked the host: `df -h`, `cat /proc/loadavg`, `journalctl -k | grep -i suspend`, free memory,
      other sessions' servers on the port?
- [ ] If the cause is still unknown, write "root cause not found" and what would confirm it.
      Never loosen the assertion, timeout or budget to make it pass.

## Before killing or restarting anything  [03, 16]
- Never `pkill -f` / `pgrep -f`: the pattern matches your own shell (exit 144, endless waits).
- Kill by saved PID (`$!`), process group, or the port owner from `ss -ltnp 'sport = :PORT'`, after
  checking `readlink /proc/<pid>/cwd` is inside this repo.
- Never touch processes, containers, volumes, ports or databases you did not start. No daemon-wide
  `docker ... prune`. If you disturbed another session, restore it and say so.
- Afterwards confirm the port is free, and that the new server started after your last edit.

## Before a scripted edit  [03, 09]
- Prefer the Edit/Write tools. If scripting: assert every anchor matches exactly once
  (`assert s.count(old) == 1, (path, old[:40])`), check **all** anchors before writing **any** file.
- Quote heredoc delimiters (`<<'PY_END'`) and make them unique; never let file content contain the
  delimiter on its own line.
- JSON/YAML: edit through a parser and keep formatting byte-stable, or make anchored text edits.
- After: `git diff --stat` matches the expected file count; read `git diff -U0`; run a parse/type check.

## Before deleting, pruning or cleaning  [03]
- Print the exact list first (`find ... -print`, `git clean -n`), review it, then delete. Never
  combine `-prune` with `-delete`.
- Ask before deleting anything not regenerable: user media, paid assets (TTS), volumes, data, models.
- Diagnose disk-full events (`du -xh --max-depth=1 | sort -h`) before freeing space, and tell the user.

## Before commit / push / merge / release / publish  [04]
- Scope of phrases: "commit" ≠ "push" ≠ "ship it" ≠ "npm publish". "Keep going" covers reversible
  steps inside this repo only. Merge, deploy, publish, force-push, paid calls, making a repo public and
  writing to devices each need an explicit yes **for that action**; otherwise hand over the exact command.
- Stage explicit paths; read `git diff --cached --stat`; run a secret scan. No `git add -A` in a tree
  with changes you did not make.
- `main` moves only by proven fast-forward (`git log HEAD..origin/main` empty). No `--force`. No
  `git checkout` under a running dev server (use `git push origin dev:main` or a worktree).
- Follow the repo's commit and attribution rules (several repos forbid AI attribution), even after
  context compaction.
- "Shipped" only when the registry or production serves the new version **and** contains the change.

## Before writing code against an API or version  [01, 05, 06, 08, 10]
- Read the installed source: `node_modules/<pkg>/**/*.d.ts`, `npm view <pkg> version`,
  `~/.cargo/registry/src/*/<crate>-<ver>/`, `$(zig env lib_dir)/std`, `go doc <pkg>.<Sym>`.
- Zig here is 0.18-dev: unmanaged `ArrayList`, `std.Io`, `@splat` (no `**`), no shadowing. Probe in the
  scratchpad when unsure.
- Numbers that matter (tax rates, limits) come from a cited source and are stored as dated data marked
  verified or unverified.

## After a disconnect or context compaction  [01, 17]
- Rebuild state from `git status`, `git log`, HANDOFF.md, and the last test logs before changing anything.
- Restate the hard rules (attribution, branch flow, what needs approval) before continuing.
- Keep HANDOFF.md current: done, in progress, open decisions, next step.
