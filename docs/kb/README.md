# Engineering with an LLM: a field knowledge base

**For:** forward deployed engineers and teammates who build software with Claude Code (or any
LLM coding agent) on this team's stacks.

**What it is:** 1,097 lessons mined from about 2,900 human prompts in real Claude Code sessions across
roughly 100 projects (December 2026 snapshot). The projects were an ERP (a port of ERPNext to Go),
paint and vector editors, a UI component library, an OS in Rust and Zig, language ports, katas and
narrated video pipelines. Every lesson comes from something that actually happened: a mistake, a
troubleshooting session, a piece of research, or a pattern that worked.

**The goal:** to make you able to *judge* what an LLM produces, not only produce it. Each lesson
explains **what happened**, **what's beneath** (the mechanism), **the fix**, a one-line **rule**, and,
where it matters, **how to steer the model**.

## How to read it

1. **Day one:** read [00 · Principles](00-principles.md). It covers the 12 lessons that recur in every
   stack, plus the team's working agreements with Claude.
2. **Week one:** read [01 · Working with an LLM coding agent](01-llm-collaboration.md),
   [02 · Verification](02-verification-testing.md) and [03 · Shell and processes](03-shell-processes-env.md).
   These cover most of the mistakes that cost the team time.
3. **Then:** the chapters for the stack you are joining. Each opens with *mental models*: the
   concepts you need before the lessons make sense.
4. **Set up your agent:** copy Part 1 of [CLAUDE-rules.md](CLAUDE-rules.md) into your repo's
   `CLAUDE.md`/`AGENTS.md`, plus the Part 2 sections for your stack.

## Chapters

| # | Chapter | Lessons | Covers |
|---|---|---:|---|
| 00 | [Principles](00-principles.md) | 12 | The cross-cutting laws and the team's working agreements |
| 01 | [Working with an LLM coding agent](01-llm-collaboration.md) | 65 | Grounding the model in real code, evidence vs confident text, autonomy and scope, memory, subagents, reporting |
| 02 | [Verification and testing](02-verification-testing.md) | 125 | Tests that can fail, false greens, flakiness, browser/E2E, oracles and differential testing |
| 03 | [Shell, processes and the dev environment](03-shell-processes-env.md) | 102 | Pipes and exit codes, `pkill -f`, dev servers and ports, long jobs, scripted edits, the shared machine |
| 04 | [Git, releases, packages and CI](04-git-release-ci.md) | 81 | Staging, fast-forwards, history rewrites, npm/registry releases, "pushed" vs "shipped", CI |
| 05 | [Zig](05-zig.md) | 60 | A moving 0.18-dev toolchain, lazy compilation, lifetimes, allocators, comptime |
| 06 | [Rust](06-rust.md) | 56 | Borrow-checker strategy, async `Send`, crate API drift, Tauri, egui |
| 07 | [Go](07-go.md) | 62 | Tenancy, type assertions, time zones, transactions, Fiber testing, goroutines |
| 08 | [TypeScript, JavaScript and Node tooling](08-typescript-node.md) | 58 | Type erasure, Vite/HMR staleness, packaging libraries, runtime decoding |
| 09 | [Python, .NET and Elixir](09-python-dotnet-elixir.md) | 32 | Scripted edits, `sys.path` shadowing, upgrade baselines, xunit v3, Elixir tooling |
| 10 | [Frontend, UI, graphics and design tools](10-frontend-ui.md) | 118 | Solid/React reactivity, CSS, a11y, zen-ui, WebGL, editor geometry, undo, CRDTs, persistence |
| 11 | [Databases, data and backend design](11-data-backend.md) | 65 | Transactions and pools, locking, migrations, after-commit side effects, LLM-generated SQL |
| 12 | [ERP, accounting and porting](12-erp-porting.md) | 53 | Porting against a live oracle, statutory data, ledger invariants |
| 13 | [Media and content pipelines](13-media-content.md) | 47 | ffmpeg verification, TTS cost control, narration as an API, publishing |
| 14 | [Systems: OS, VMs, low-level testing](14-systems-os-vm.md) | 35 | QEMU timing, kernel config, firmware, host-caused failures |
| 15 | [Security and privacy](15-security-privacy.md) | 36 | Secrets and agents, CSRF, fail-closed authz, supply chain, the `owasp` skill and OWASP 2025 |
| 16 | [Containers, infrastructure and performance](16-infra-docker-perf.md) | 18 | Signals in containers, proxies, safe Docker cleanup, measuring performance |
| 17 | [General engineering craft](17-engineering-craft.md) | 84 | Graphics internals, data modelling, single source of truth, build and packaging |
| — | [Rules for CLAUDE.md / AGENTS.md](CLAUDE-rules.md) | 32 + stack | Paste-ready rules for your agent |

## Related team skills

- `owasp`: security review on OWASP Top 10:2025 (JS/TS, Python, Go, Rust, Elixir) with a scanner.
  Siblings: `pii-guard`, `threat-model`, `sec-sweep`, `money-safety`, `audit-trail`, `resilience`, `regtech`.
- `agent-discipline`: the core rules from this KB as a skill that loads before claiming "done",
  killing processes, editing by script or shipping (see [`skills/agent-discipline`](../../skills/agent-discipline/SKILL.md)).
- `ste80-humanizer`: plain-English writing for docs, release notes and reports.

## How this was made

Session transcripts (`~/.claude/projects/*/*.jsonl`, about 5 GB) → `tools/distill.py` (prompts, the
assistant's explanations, tool calls and errors only; 29 MB) → 10 parallel extraction agents
(`tools/EXTRACT_BRIEF.md`, 2,309 raw entries in `raw/`) → topic assignment (`tools/assign.py`) →
chapter writers (`tools/WRITE_BRIEF.md`), which merged duplicates and explained mechanisms. Client
projects are named generically; secrets and personal data were excluded. To refresh, rerun the
pipeline on new sessions.
