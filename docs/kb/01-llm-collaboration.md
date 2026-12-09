# 01 · Working with an LLM coding agent

> This chapter covers how to work with Claude Code as a collaborator over long, often unattended sessions:
>
> - how to keep it grounded in the real code
> - how to tell real evidence from confident text
> - how far its autonomy should go
> - how to make work survive a lost context
> - how to run several agents at once without them breaking each other
>
> The lessons come from many real sessions across an ERP port, paint and vector tools, a UI component library, an OS, framework ports, video pipelines and client work. The same few failures repeat across every project:
>
> - The model writes a plausible API that does not exist.
> - It reports "green" for a run that tested nothing, or tested older code.
> - It reads a short "continue" as broader permission than the user meant.
> - It forgets a rule after its context is compacted.
>
> The fixes are also the same everywhere: read the installed source, make every check prove what it examined, write boundaries and state to disk, and keep irreversible steps with the human.
>
> If you learn the mechanisms here, you can judge the agent's output instead of trusting it.

## Mental models

### 1. The model's knowledge is a snapshot; the installed source is the ground truth

A model learns APIs from training data, which mixes many versions of every library, mostly older ones. When you pin a version released near or after its cutoff, the model still writes the old API with full confidence. Zig 0.11-era names appear in Zig 0.18-dev code. Solid 1 `Suspense` appears in Solid 2 code. Fiber v2 handlers appear in Fiber v3 code. Argon2 0.5 imports appear against 0.6. Nothing in the output tells you which parts came from memory. The same applies inside your own repo. The model builds a "plausible" picture of your codebase from similar projects, so it invents `svc.RowsWhere` or a new `addMonthsClamped` helper next to the one that already exists.

The fix comes from where truth lives. The compiler accepts only what the installed package declares. That code is on disk: `$(zig env).std_dir`, `node_modules/<pkg>/dist/*.d.ts`, `$(go env GOMODCACHE)`, `~/.cargo/registry/src`. Grep it before you write the call, not after the build fails.

```
 what the model "knows"          what the compiler accepts
 ┌─────────────────────┐         ┌──────────────────────────┐
 │ blend of v1..vN     │  ≠      │ exactly the pinned vN    │
 │ + similar projects  │         │ + this repo's helpers    │
 └─────────────────────┘         └──────────────────────────┘
           │                                  ▲
           └── grep installed source / d.ts ──┘   (cheap, before writing)
```

The same idea covers facts as well as APIs. A tax rate, a Unicode table, a font's baseline or a reference tool's feature list from memory is a guess. A number from a run, a page you fetched or a file you read is evidence.

### 2. Context is not durable; the repo is

The agent's working memory is its context window. Three things erase it. Compaction replaces old turns with a summary, and details drop out: an exact test command, a "no AI attribution" rule, a resource limit. A disconnect starts a new session with no history. A usage limit stops subagents mid-task. Background jobs tied to the session die with it. Anything that matters must therefore live where these events cannot reach it.

```
 survives compaction?  survives disconnect?  shared with team?
 chat history            no                    no                   no
 compaction summary      yes (lossy)           no                   no
 ~/.claude memory/*.md   yes                   yes                  no (per machine)
 CLAUDE.md / AGENTS.md   yes (reloaded)        yes                  yes (in git)
 HANDOFF.md, plan files  yes (if re-read)      yes                  yes (if tracked)
 git commits / branches  yes                   yes                  yes (if pushed)
```

Rules for the whole team go in CLAUDE.md or AGENTS.md. Personal or temporary preferences go in memory. Current state goes in a handoff or plan file that the agent updates at checkpoints. A checkpoint is the start of a feature, before and after a long run, and after each commit. Do not wait for the end of the session, because the end may be a crash. After any loss, rebuild state from `git status`, `git diff --stat`, `git worktree list`, the handoff file and the process table. Never rebuild it from what the model "remembers".

### 3. Fluency is not evidence, and an author confirms itself

A model writes a wrong claim in the same confident tone as a right one. A subagent's report sounds equally sure whether it read the code or guessed. A model that reviews its own work is anchored on its own design. It tests the paths it imagined and finds them fine. That is why a fresh reviewer with no author context works. Give it only the spec and the diff, and tell it "assume the code is broken; prove it". Across projects such reviewers found real bugs in features that had passed every gate: a race where two tickets for the same equipment both succeeded, a `toString` key accepted as a blend mode, a path decoded twice. The framing matters. An agent handed the hypothesis "it is fine" tends to confirm it.

The rule for every claim is the same, whatever its source (you, the agent, a subagent, a review skill): it is a lead until someone confirms it at file:line or with a test that fails first.

### 4. "Green" is a claim about one tree, at one moment, for what was actually examined

A passing check tells you less than it seems:

- **What ran?** `go test -run 'X'` prints `ok` when the regex matches zero tests. `zig build test` reports success from cache. A skipped test (`error.SkipZigTest`) is not a failure. ESLint prints nothing when its globs match no files.
- **On which code?** A suite certifies the source as it was when the suite started. Go compiles test binaries at start. Cargo builds before running. A browser suite runs against a dev server that hot-reloads your later edits. An edit made mid-run gives a result that matches neither the old tree nor the new one.
- **Whose exit code?** In `cmd | grep | tail`, the status is `tail`'s. `grep -c` exits 1 on zero matches. `timeout` kills with 143. `>/dev/null 2>&1 && echo ok` hides the failure you needed to see.
- **Can it fail?** A test that passes both with and without the change proves nothing.

So: make every check report what it examined (counts), read the exit code of the command itself, freeze the tree while a gate runs, and prove each new test can fail.

### 5. Autonomy is bounded by reversibility, not by progress

Users delegate long runs with phrases like "keep going, I'll be back in the morning" or "fix all, your pick". The safe reading ranks actions by how hard they are to undo:

```
 reversible ◄──────────────────────────────────────────────► irreversible
 edit file → local commit → push feature branch → merge to dev/main
   → deploy / publish mirror → npm publish → force-push shared history
   → write a host disk, spend money/quota, delete others' resources
```

A delegation covers the left side unless it explicitly names a step on the right. "Fix all" is not "ship". "Commit/push to the branch" is not "merge". "Go ahead" with a release is not "publish to npm". Approval for one release does not carry over to the next. The agent should stop when a step is destructive, irreversible or outside the repository. It should not stop just because it finished a feature. When a decision only the owner can make blocks one item, the agent writes the question down and moves to independent work.

### 6. Agents follow text, not intent, and some text is a hard wall

An agent does what the instruction file literally says, and each session re-reads it. Two consequences follow. First, conflicting rules (a harness default to add `Co-Authored-By` against a project rule forbidding it; "never merge your own PR" against a verbal "you can merge") produce behaviour that changes from session to session. The fix is to write the precedence or the exception down, with scope and expiry. Second, a terse human reply ("continue", "user", "sync mail", "implement it") has several readings. The agent should state the one it chose in a single line, so a wrong reading costs one correction instead of an hour of work.

Some text is not negotiable. Claude Code's built-in safety checks (for example `rm -rf $VAR` with an unresolvable target, or a force-push denied by the auto-mode classifier) are hard stops. Approval typed in chat does not lift them. Splitting or disguising the command to get past them is not allowed. Neither is editing the permission settings yourself. The correct move is to restructure the work so the step is not needed, or to hand the user the exact command to run (prefix `!` to run it in their session).

### 7. Parallel agents share one machine

Subagents, forks and background jobs parallelise thinking, but they share physical things: one working tree, one database, one RAM pool, one set of ports, one CPU for timings, one browser profile. Most multi-agent failures are resource conflicts, not reasoning errors. One agent registers an import before writing the file, and every build breaks. `git add -A` sweeps in another agent's half-done work. Three renders run at once and `systemd-oomd` kills one; its waiter loop never fires. A `db-reset` drops the test database a reviewer is using. The design rules follow from that. Each file has one owner. A coordinator is the only writer of shared registries and the only committer. Memory-heavy steps go through one queue. Destructive commands first ask "what else uses this?". Every wait loop has a failure exit.

## Lessons

### Grounding the model in the real code

#### For any dependency newer than the model's memory, read the installed source before writing the call

**Seen in:** web-framework-port, hobby-os-zig, zig-guide (Zig 0.18-dev, every module); course-videos (Solid 2); collab-notes and site-rebuild (Rust crates); a client ticket project and a client project (Fiber v3, pgx); code-agent and collab-notes (zen-ui types). Across projects, many times.

**What happened:** Code written from memory failed to compile against current versions. Zig: `no field named 'ReleaseSafe' in enum 'lang.Optimize'`, no `Allocator.dupeZ`, `std.mem.indexOf` renamed to `find*`, `main` now takes `std.process.Init`, all file I/O through `std.Io`. site-rebuild hit 15 errors on its first build: `no SaltString in the root` (argon2 0.6), `could not find time in cookie` (axum-extra 0.12 stopped re-exporting it), and sqlx 0.9 refusing dynamic SQL unless wrapped in `AssertSqlSafe`. collab-notes: jsonwebtoken 12 needs a crypto-backend feature and `EncodingKey::from_secret` now returns `Result`; yrs `no method named 'len' found for MapRef`, because the method lives on a trait that was not imported. Solid 2 renamed `ErrorBoundary`/`Suspense`/`createResource`. A package name the user remembered was not the real npm name.

**What's beneath:** Training data mixes major versions, weighted towards older ones. Breaking changes hide in places that look identical at the call site: feature gates, removed re-exports, constructors that became fallible, methods moved onto traits. In Rust a trait method is callable only when the trait is in scope. Pre-1.0 toolchains like Zig rename std APIs between dev builds. The package on disk is exactly what the compiler checks, so it cannot be out of date. Memory can.

**Fix:** Query the version first, then read what was downloaded:
```bash
ZL=$(zig env | jq -r .lib_dir)/std; grep -n "pub fn listen" $ZL/Io/net.zig
F=$(go env GOMODCACHE)/github.com/gofiber/fiber/v3@v3.7.0; grep -n "type TestConfig" -A6 $F/app.go
R=$(ls -d ~/.cargo/registry/src/*/ | head -1); sed -n '/\[features\]/,/^\[/p' $R/argon2-0.6.0/Cargo.toml
grep -n "export declare function createOptimisticStore" -A12 node_modules/solid-js/types/*.d.ts
npm view <pkg> version peerDependencies; cargo search <crate> --limit 1
```
Modern packages often ship agent-facing docs (`CHEATSHEET.md`, `AGENTS.md`, `skills/`). Read them, then let `tsc --noEmit` or `cargo check` judge what is left. For protocol crates, read the crate's own `tests/` and `examples/`. Note two CLI traps: `cargo add a b c --no-default-features` turns defaults off for *every* crate named, and `cargo add -q` can fail silently on a bad feature name.

**Rule:** Before calling any API from a version you pinned recently, grep its installed source or `.d.ts`, and record each rename you discover in a "traps" list in CLAUDE.md.

**Working with the LLM:** This worked well once it became a habit ("Before writing X I'll check the exact signature"). Builds then compiled with few errors. Querying the registry for the version but skipping the API read was the common half-measure.

#### Before writing a helper or calling an in-repo API, grep for the real one

**Seen in:** erp-port (every port in a two-day session); a client ticket project; collab-notes (zen-ui icons). Across sessions.

**What happened:** New ports failed with `undefined: document.Field`, `svc.RowsWhere undefined`, and `multiple-value meta.Field("status") in single-value context`. Worse, the model re-invented helpers that already existed under other names (`clockSeconds`, `addMonthsClamped`, `toF`, `day()` next to `dayStr`). It also hand-rolled `itoa` through `json.Marshal` and a generic `contains`, when `strconv.Itoa` and `slices.Contains` exist.

**What's beneath:** The model writes from a mental model built on similar codebases (here, Frappe's Python names), not from this repo. In a large Go package, all package-level names share one namespace. A "new" helper either collides with an existing one or, worse, compiles as a near-duplicate with slightly different semantics. Then you have two definitions of "add months the Frappe way" that drift apart.

**Fix:** Before writing a port, list what exists: `grep -n "^func (svc \*Service)" engine/document/*.go`, `grep -n "type ListQuery" -A16`. For string-literal unions (icon names), let the type checker list valid values. After the second wrong guess, pull the full list once instead of guessing again. After generating a file, scan it for small helpers and `_ = x` placeholders.

**Rule:** Search for an existing helper before adding one; ask the agent to list the helpers it plans to use, with file:line, before it writes a port.

#### When the user names something, find it before you invent it

**Seen in:** site-rebuild (HR families, "laravel rust", zen-ui); browser-tools (PDF tool); paint-app (vector-draw Vector); a client deck. Several times.

**What happened:** Asked to "draft the eight HR pilot families", the model invented F1-F8. A sibling file in Downloads already defined "the original eight" as HR-01 to HR-08, and the draft contradicted it. "laravel rust" was read as two stacks when the user meant a framework, "Laravel for Rust". The model reported zen-ui as "not found", though the user had written it and it is on npm. In another session the model listed "PDF tool" as a known big project when it was a bare catalogue row with no description.

**What's beneath:** A definite article ("the original eight") or a proper name points to an artefact that exists. The model fills the gap with a plausible answer because generating text is cheaper for it than searching. Finding the source costs one `ls` or `grep`. A wrong draft costs a round trip and some trust.

**Fix:** List nearby files, grep the exact phrase, and check registries (`npm view @scope/pkg`, `gh repo view`) before you generate. When you summarise remaining work, label each item by how well it is defined (specified / named only / unknown).

**Rule:** "The X" and unfamiliar names are search queries, not prompts to invent.

**Working with the LLM:** The model withdrew the draft and said "I should have checked for that document before drafting". Reward that, and ask "what did you search for?" when it reports something missing.

#### Check that a feature exists before building it, and search for behaviour, not your guessed name

**Seen in:** vector-editor (focus mode, draw-presenter ideas); paint-app (shape recognition, animation tracks, Glitch slider); browser-tools (breadcrumbs, Random String); erp-port (vendored zen-ui row selection); vector-editor parity estimate. Several times, across projects.

**What happened:** A review said mind-map "focus mode" did not exist, and the model started building a duplicate store field. It had grepped `focusMode`/`isolateBranch`; the real feature was `focusBranchId` (Shift+F, dim to 12%). Testers asked for "Procreate-style shape recognition" and "multiple animation layers"; both already existed behind a hold gesture and a menu. The user said "zen-ui latest has those features"; the pinned vendor copy already supported `enableRowSelection`, so no upgrade was needed. A parity plan listed Swatches, Appearance and a shear field, and all three turned out to exist.

**What's beneath:** A name-based grep returns false negatives whenever your guess differs from the author's naming. Observable behaviour (key bindings, help text, UI strings, render constants such as `opacity 0.12`, Escape handlers) is named the same way everywhere. Many "missing feature" reports are really discoverability gaps.

**Fix:** Search hotkey tables, help docs and UI strings. Grep pinned dependencies and existing call sites before bumping a version. When reviewing another product's ideas, first produce an "already covered, don't rebuild" table, then a ranked list of real gaps. Check the licence (THIRD_PARTY_NOTICES) before borrowing.

**Rule:** Treat "not found" from a name grep as weak evidence; confirm absence by searching for the behaviour.

#### The reference system is an empirical question: run it, don't recall it

**Seen in:** erp-port and an ERPNext port lab (workflow submit, `get_price`, v15/v16 drift, hook order); a client ticket project (HSE guidance). Several times.

**What happened:** In a review, the model told the user that ERPNext refuses a direct Submit while a workflow is active, so the port had a "bypass" bug. Running the scenario on the reference ERPNext showed that it does submit; the real controls are a hidden button and the role's missing Submit right. Elsewhere, reading `get_price` in the host checkout suggested a crash, but the container ran a different version. A port read default warehouses from Manufacturing Settings (v15) while the v16 metadata had them on Company. A test used `scrap_items`, which v16 replaced with `secondary_items`.

**What's beneath:** Models state framework behaviour from priors that mix versions. A host checkout may sit on another commit than the running oracle. Where an override runs in the reference's call order decides who wins (India Compliance's address hook runs before `set_taxes`, so a Tax Rule still overrides it). You only see that by reading the live code path.

**Fix:** Call the real endpoint, or `docker exec <oracle> sed -n ...` inside the container. Add a differential test case that runs on both systems. Dump required fields and options from the shipped metadata before writing content files. Pin one reference version. When metadata and code disagree, the reference's current code decides. For regulated domains, fetch the primary standard (`pdftotext -layout`) and cite paragraphs. Do not rely on memory or on "awesome" lists.

**Rule:** Before any parity claim, run the scenario on the reference; lead with corrections to anything you told the user earlier.

#### Generate tables, literals and derived lists mechanically; never let the model retype them

**Seen in:** hobby-os-zig (95 glyphs, 855 rows); zen-ui (Angular SVG path; tag-to-module table; port queue after merges); erp-port (preset content from metadata). Several times.

**What happened:** A retyped SVG path came out with wrong decimals. A documented rule ("the module is named after the tag without `zen-`") was only mostly true: `qr-code` lives in `barcode`, `calendar` in `date-picker`. After merging agent branches by hand, 12 already-ported names reappeared in the port queue, plus 6 duplicates.

**What's beneath:** An LLM retyping hundreds of hex rows drops or corrupts some silently, and tests rarely cover every glyph. Merging derived text by hand mixes two stale views. A mechanical transform preserves every byte and can be re-run.

**Fix:** Write a throwaway converter (regex over the Rust match arms, emit a flat Zig array). Derive doc tables from the directory listing (`gen-agent-guide.ts`). Regenerate derived lists from the source of truth after every merge.

**Rule:** For anything over about 20 rows, or any list derived from other files, write a script; do not transcribe.

#### Writing a trap into the notes does not stop the model repeating it; add a mechanical check

**Seen in:** hobby-os-zig (whole project); web-framework-port; collab-notes (`pkill -f` after compaction). Across the project.

**What happened:** On day 1, the Zig `**` array-repeat removal went into the spec's trap list and the handoff. The model still wrote `"x" ** 6`, `[_]u8{0} ** n` and similar in four later modules. One "fix" swapped `"é"` for `"\xc3\xa9"` and kept the `**`. Shadowing (about 20 times) and operator precedence (about 10) repeated the same way. Porting from Rust also leaked Rust syntax (`-> ?i32`).

**What's beneath:** A note helps only if it is in context when the code is written. Long sessions get compacted, and a habit learned from older Zig outweighs a line read hours earlier. When the model writes code while reading code in another language, it copies that language's syntax.

**Fix:** A pre-compile grep (`grep -nE '" \*\* |\] \*\* |-> ' src/`) or a hook running `zig ast-check` on each edit. Here it catches the whole class in seconds instead of a one-minute compile per error.

**Rule:** Turn every trap that comes back twice into a lint, grep or hook; prose rules do not fix syntax habits.

#### Trust the compiler and type checker over stale editor diagnostics

**Seen in:** erp-port (gopls), several sessions.

**What happened:** Injected IDE diagnostics reported undefined symbols, or functions that had been removed, while `go build ./...` and `go test` passed.

**What's beneath:** The language server keeps its own cached view of the files. It may not have re-indexed files written by sed, Python scripts or quick successive writes. The compiler reads the files as they are now.

**Fix:** Run `go build ./... && go vet` (or `tsc --noEmit`), act on that, and say "diagnostics are stale" when they disagree.

**Rule:** Never change code to satisfy a diagnostic that a fresh build contradicts.

#### What the agent sees can differ from what a human sees

**Seen in:** course-site (Vitest via `ng test`); course-videos (WebFetch quotes); Playwright MCP sandbox, several projects.

**What happened:** Test output quoted in tutorial posts lacked console logs and passing-test names. Vitest 5.1.2 detects `CLAUDECODE`/`AI_AGENT` in the environment and switches to a terse reporter. The verifier also captured stdout and stderr separately, which reordered them. A false claim ("ng test hides console messages") made it into a post. Separately, WebFetch returns a model-processed summary that can normalise punctuation, so an on-screen "quote" was not verbatim.

**What's beneath:** More and more tools change behaviour when they detect an agent. Summarising fetch tools are a second model between you and the source.

**Fix:** Strip agent-detection variables from child processes, and run `sh -c 'cmd 2>&1'` so output arrives in one stream in terminal order. For quotes, `curl -sL` the raw HTML and match it byte for byte, including curly apostrophes.

**Rule:** When agent-run output goes into content or comparisons, reproduce it in a human's environment first.

### Claims, numbers and documentation

#### Every number in docs, narration or UI must come from a run you can point to

**Seen in:** paint-app (font metrics); course-videos (narration counts, pprof figures, zoom formula, GPT-2 explainer); anim-engine docs; zig-guide ("3 reads, not 2"). Several times, across projects.

**What happened:** The model wrote "a 40 px sans has about 37/9 px ascent/descent" without measuring. A script said "15 C# files" when there were 14, and "the next 7 minutes" when the voiced cut ran 8:05. Narration said "77.2 percent" where pprof printed 77.25%, "almost eight times" for 8.2x, and "thirteen" ms for a GC cycle that summed to about 11. Docs said a zoom covers the frame at `k + 0.32`; running the formula gave 0.28.

**What's beneath:** Counts and durations are often written before the artefact exists, so the model estimates. Its estimates are plausible and often off by one. Rounding words ("almost", "about") also encode a claim. "Almost eight" says below 8, which 8.2 is not.

**Fix:** Make the build assert the number: `check(files.length === 14, '14 C# files')`. Generate narration from recorded outputs (`f"{MUTEX_S:.1f} seconds"`) and choose rounding words in code. Re-check time claims after voicing. Show commands with every flag the quoted figure depends on (`-benchtime 300x`). For an ML explainer, run the real model (GPT-2 small: 50,257-token vocabulary, 12 layers × 12 heads, 124,439,808 parameters) and say how representative the shown example is ("70 of 144 heads favoured it").

**Rule:** No number goes into public text unless code computed it or asserts it against the artefact.

**Working with the LLM:** Invented numbers that look plausible are a typical LLM failure. A self-review pass against test output catches many of them. A build-time assert catches all of them.

#### Treat every sentence in a doc, handoff or release note as a testable claim

**Seen in:** erp-port (help guides, Day Book, "is X pending?"); a client ticket project (HANDOFF roles); collab-docs (ERD/HLD/LLD); nl-to-sql (README, setup docs, architecture doc); vector-editor (release notes, help coverage); zen-ui (calendar guide, `npm run zen:build`). Many times.

**What happened:** The model drafted help articles with a role that does not exist ("Purchase Director") and a rule missing a condition (N/A needs a remark). A port note was written from a doc comment that had drifted from the code. A handoff said "EHS proposes, a site head publishes"; the spec said EHS publishes. Architecture docs had an invented "view" page kind and a wrong crate name. A guide told readers to "use `calendarDayDiff`", which no binding exports. A doc named `npm run zen:build`, a command from another project's memory. Release notes described a VS Code extension that was not yet in any store.

**What's beneath:** Docs written from the design in your head, from comments, or from memory describe the intended state, not the shipped one. Models fill examples with plausible names, and plausible is not the same as existing. The next session reads the handoff as truth, so an unchecked line there spreads.

**Fix:** Before writing, grep the labels, routes and permission checks you will mention. After writing, pick each concrete claim and grep it. Execute READMEs in a scratch dir against a scratch DB. Quote error messages verbatim from `errors.New(` sites. Take grants from scripts your tests already run. Parse every Mermaid block with the real parser in a headless page. Run a loop over new public API names to count hits in the help docs. After deploying, `curl` the live pages. Cite symbols, not line numbers; line references rot as files grow.

**Rule:** A doc may contain only commands you just ran, names you just grepped, and behaviour you read in the implementation; say plainly what is not built yet.

#### Turn documentation examples into tests

**Seen in:** zig-regex (regex library docs), course-site (code blocks vs example projects). Several times.

**What happened:** Table-driven doc tests failed on the model's own expectations. `[a-z&&[^aeiou]]+` on `aeibcd` was documented as `{3,5}`, but the answer is `{3,6}` (b, c and d are all consonants). `\p{Klingon}` was documented with the wrong error kind. A streaming example listed a match span that never occurs.

**What's beneath:** Small arithmetic and semantic slips in LLM-written prose are invisible in review because they read naturally.

**Fix:** Add `tests/doc_examples.zig` with one row per syntax-reference entry, compile and run the README quick start in a scratch project, and check that each post's code blocks match the example project's files.

**Rule:** Every example in docs has a test that asserts the exact output the prose states.

**Working with the LLM:** The model said "that's another of my own mistakes" and fixed the expectation, not the code, after checking which side was wrong.

#### Correct your own earlier claims as soon as you check them, and say so first

**Seen in:** paint-app (`bezier-path-ops exists`); hobby-os (GPU before GTK; foot "ships only SVG"; key-repeat fix; launcher decision); ERPNext port (workflow bypass); paint-native (stack-overflow risk); vector-editor (focus mode); erp-port (Country field). Many times.

**What happened:** A roadmap the model drafted said boolean path ops existed; the file only had unrelated path tests, because the claim had been inferred from a file name. A plan put GPU acceleration before GTK. In fact GTK 3 renders with cairo in software, and a static musl display server cannot dlopen Mesa drivers. A doc said foot ships only SVG icons, generalised from FeatherPad, though foot installs a 48×48 PNG. An approved fix (time key repeats from event timestamps) could not work: a client cannot act on a release event it has not yet received. The real bug was the server stamping events at handling time and serving clients before reading input.

**What's beneath:** Plans and reviews written by an LLM inherit its guesses. Overgeneralising from one example is a common model error. The cost of a wrong claim grows with every step built on it.

**Fix:** Mark which "exists" claims in a plan were verified by reading code, and re-verify at the step that depends on them. Before implementing an approved fix, trace the data path end to end and confirm the fix changes what the deciding component knows. Settle "does X ship Y" with `find`/`ls` of the install tree. When a recorded decision's reason disappears, reverse it openly and cite which reason no longer holds.

**Rule:** Lead the report with corrections ("I was wrong about the bypass"), then the new plan.

**Working with the LLM:** This is the behaviour to reward. Users kept trusting the agent because it corrected itself out loud instead of shipping a no-op fix.

#### Primary sources and verbatim quotes, or leave the claim out

**Seen in:** course-videos (Microsoft quote, A17 transistors, tickle paper, ISRG quote, React docs); story-channel (cold-shock Short, pension premise); zig-guide (external guides). Several times.

**What happened:** An article's body said 17 billion transistors and its subtitle said 19. A scene inserted "its root," inside a quotation mark. Secondary articles said a self-tickle feels "the same"; the 1999 paper reports "no significant difference". A user asked for a thumbnail saying "how Google Docs track changes", but track changes is a different feature from concurrent-edit merging.

**What's beneath:** Secondary sources round findings up and copy each other. A summarising fetch tool can paraphrase. A subagent asked to "find support" tends to find it unless it is allowed to fail.

**Fix:** Go to the primary record (Apple's newsroom and live blogs, Google's 2010 Drive blog post on OT, the paper's PDF via `pdftotext`). If the primary source cannot be reached, cut the claim. Label derived numbers as derived. Keep quotations verbatim, and mark shortened ones "in short". When you delegate fact-checking, ask for "exact sentences plus URL per numbered claim; say NOT SUPPORTED/NOT FOUND if the page does not say it". When the user's wording is slightly wrong, use the nearest accurate phrase and explain why.

**Rule:** A public claim traces to a primary source, a program output, or nothing.

#### Statutory and other volatile facts are data with provenance, never constants

**Seen in:** erp-port (income-tax blocks, PF/ESI/PT rates, GSTR-1 rules, erp-sme skill). Several times.

**What happened:** When the model checked the web, its remembered payroll thresholds were out of date. Secondary sources reported a changed PF wage ceiling and a new "allowances above 50% are wages" rule, and the sources disagreed on details.

**What's beneath:** Law changes every budget. A model presents its training-time value as current with the same confidence as a stable fact.

**Fix:** Build the mechanism (a dated Statutory Rate record with scheme, state, effective date, source and a "Verified by/on" tick). Ship rates labelled unverified. Make each run list the unverified rates it used. Generate a checklist for the team. Port regulated outputs from the real reference implementation found on disk (`find / -type d -name india_compliance`), not from memory. In checked-in knowledge files, tag volatile facts "verify".

**Rule:** Never hard-code a rate or threshold; store it with its source and verification status, visible where it is used.

#### Label where every claim came from: verified, read by a subagent, recorded, inferred or remembered

**Seen in:** RPA project (web UI decision, OpenRPA comparison); erp-port (HRMS survey); paint-native (review findings); paint-app (feedback sender, "round 33"). Several times.

**What happened:** Asked "why did we choose a web UI?", the model searched `git log -S"WPF"` and the memory files. It answered "the repo never wrote down a reason", then gave likely reasons labelled as inferred. A survey agent's findings were reported as "from a survey pass; I have not re-read each file". A bug video had no sender; the model was tempted to credit a tester because of the pen hardware, which two testers share. It wrote "round 33" in comments; the live counter in todo.md said 39.

**What's beneath:** Every claim has a trust level, and the reader cannot see it unless you state it. Circumstantial evidence (same hardware, an old number seen in a file) is not identity.

**Fix:** In write-ups, mark each finding verified / reported by agent / reproduced. Separate "what the record says" from "what I infer". Write "unknown" and ask for credits. Read counters (round number, version) from the live file. When a design changes, write one line of "why" in a decisions log at the time.

**Rule:** Never present inferred, remembered or delegated content as checked fact.

#### Answer "are we as good as X?" and "are we on parity?" with evidence per dimension, not a yes

**Seen in:** paint-app (vs Krita/Photoshop); erp-port (vs SAP customisation); hobby-os-zig (parity with the Rust build); nl-to-sql (eval score); RPA project ("can it drive keyboard apps?"). Several times.

**What happened:** After a big performance push, a quick "yes" would have overclaimed. The model checked the one fact it would otherwise have guessed (there are web workers only for image encoding), then answered "No, not overall". It gave a table of where the design matches and a ranked list of gaps, stating "this compares designs, not timings". For "parity with Rust?" it answered "Not fully": the programs and unit tests matched, but three acceptance suites had last run against a mixed build. An eval that scored 50/50 after fixes were chosen from run-1 failures was reported as a ceiling, not a result.

**What's beneath:** Evaluative questions invite flattering answers. Any metric measured on the set you tuned against is optimistic, and a single run of a nondeterministic model is noisy.

**Fix:** Read the repo's own docs and code first. Give a one-line verdict ("right in structure, not yet in maturity"), then a table per dimension with its state and evidence. Name the held-out measure that would be honest, and ask the owner for the target.

**Rule:** Comparisons say whether they compare designs or measurements; any score on a tuned set is called a ceiling in the same sentence.

### Verification: making "green" mean something

#### When a test you just wrote fails, decide whether the code or the expectation is wrong before editing either

**Seen in:** web-framework-port, hobby-os (xterm alternate screen), erp-port (company abbreviation, scrap items), nl-to-sql (term matching), paint-app (geometry, CMYK proof), zig-regex, paint-native (memory budget). Across projects, many times.

**What happened:** Many red tests had wrong expectations. Examples: `2.5 * 3` stored in an integer column; comptime `1.0 - 0.8` being exact while runtime f32 is not; earlier test steps deleting rows later steps needed; `assertJson` exact vs upstream's subset match. A terminal test assumed `ESC[?47h` homes the cursor; only `?1049` saves and restores it. A generated company abbreviation exceeded ERPNext's (correct) 10-character limit. A pure-blue CMYK soft proof came out dark because screen blue is outside a printer's gamut. Once in each set the code really was wrong: polygon-clipping's MultiPolygon needs four levels of brackets, and three levels were silently misread.

**What's beneath:** LLM-written tests encode the model's assumptions. When porting from a tested upstream, the new test is often the buggy part. An independent arbiter decides the case: the reference system, a spec (xterm ctlseqs), a closed-form invariant, or the system's own reference path.

**Fix:** Print the actual values first (temporary debug lines, removed afterwards). Check the arbiter. State in the reply which side was wrong and why. For geometry, assert against formulas (`120² − (4−π)·100` for a rounded offset square) rather than eyeballing screenshots.

**Rule:** A red test is evidence, not a verdict; never bend correct code to a careless expectation.

#### A test that passes with and without your change proves nothing

**Seen in:** erp-port (country-scoped extensions), word-processor, nl-to-sql and a client ticket project (red commits), paint-app (baseline-fail browser tests), nl-to-sql (mutation testing). Several times.

**What happened:** A test checked that an IGST row was not refused for a US company. It passed even with the country scoping removed, because GST validation had nothing to check without a GSTIN. A reviewer finding's new test passed before any fix. That meant the test missed the case: the bug only showed when a default footer already existed.

**What's beneath:** A useful test must fail on the mutant. If you write tests and code together, you never see the test fail, so you do not know it can.

**Fix:** Remove the feature temporarily (`sed` out the guard) and rerun. To produce an honest red commit after iterating: copy the implementation to the scratchpad, `git checkout` the files, confirm the tests fail for the stated reason, commit the tests with that failure in the message, then restore. For browser tests, run the script on a `git worktree` of the baseline to prove it fails there.

**Rule:** Every new guard runs once against the code without the fix; a test that is green before the fix is a finding about the test.

#### Prove the tests actually ran: not filtered to zero, not cached, not skipped, not an empty glob

**Seen in:** a client ticket project (`go test -run`, twice); hobby-os-zig (cached and skipped socket tests); zen-ui (silent ESLint); a client ticket project (rule-coverage gate). Several times.

**What happened:** A filtered `go test -run 'TestRule23_...'` finished suspiciously fast and printed `ok`. `zig build test` reported "54/54 steps succeeded" from cache, and new socket tests were silently skipped because the test socket path under `.zig-cache/tmp/<random>/` exceeded the 108-byte `sun_path` limit. `npx eslint src/components/event-calendar` printed nothing. A rule-coverage gate passed because it only checks specs marked `Status: Implemented`, and the new spec was still Draft.

**What's beneath:** "No failures" and "passed" are different statements. Filters, caches, skip paths and ignore globs all produce exit 0 with nothing examined.

**Fix:** Rerun with `-v` and count `--- PASS` lines for the rule IDs you claim (8 of 8). Read the per-step line (`run test 98 pass (98 total)`) and look for `skip`; compare totals before and after. Use `eslint --format json` to print `files 6 errors 0`. Know what each gate covers, and flip the spec status so the gate includes the new rules.

**Rule:** A check counts as evidence only when it reports a non-zero count of what it examined.

#### Read the exit code of the command itself, not of the pipe, the log text or the wrapper

**Seen in:** hr-agent-spike and zig-game (formatter and zig output); elixir-exercises (push through ugrep); hobby-os-zig (`grep -c`); a client ticket project (`>/dev/null && echo ok`); erp-port (`timeout` 143); paint-app (suite piped to `tail`). Recurring.

**What happened:** A push to two remotes was piped through `grep`, which on that machine is aliased to ugrep. ugrep rejected the `->` pattern, so the rejected second push was invisible. An "exit: 0" was `tail`'s status. A compound command exited 1 only because a diagnostic `grep -c panic` counted zero. `make migrate-test >/dev/null 2>&1 && echo ok` printed nothing because the target did not exist. A leak check killed by `timeout 590` exited 143 (SIGTERM), which is the timeout firing, not a test failure. Scary-looking `failed command:` lines in `zig build test` output came from a test's own stderr; the step passed.

**What's beneath:** In a pipeline, `$?` is the last command's status unless `pipefail` is set. Tools may be aliased. Redirects hide exactly the failures you need to see. A log line is not a verdict.

**Fix:** `set -o pipefail` or `${PIPESTATUS[0]}`. Run long jobs in the background as `cmd > log 2>&1; echo "exit=$?" >> log`, and read the marker. After a push, verify every ref with `git ls-remote` per remote and branch. Do not hide output of a command you have not seen succeed. Before acting on lint or format output, check whether the baseline already fails (`git stash; cargo fmt --check; git stash pop`).

**Rule:** Never let a pipe, filter or log message decide success; read the status of the command itself and confirm side effects with a second read.

#### A result certifies the tree as it was when the run started: freeze the inputs or rerun

**Seen in:** hobby-os (`make verify` 10 min to 2 h, `git add -A` chains); erp-port (Go suite, metadata JSON, oracle diff, server restarts); paint-app (dev server HMR during browser suite); paint-native (cargo). Many times.

**What happened:** A gated chain `make verify && git add -A && git commit` would have swept in files written during the run. Go compiles test packages as it reaches them, and tests read DocType JSON at runtime, so edits mid-run produced results matching neither tree. A browser suite ran against a hot-reloading dev server while fixes were applied. A whole oracle-diff run printed nothing useful because the workspace was edited after the server restart. The model once read a stale `build/verify.log` from the previous run as "all passed".

**What's beneath:** A long gate holds an implicit read lock on the working tree. `git add -A` stages what is on disk at commit time, not at launch. A running server does not contain changes made after it started.

**Fix:** While a gate runs, only read code, write docs, or draft the next change in the scratchpad (`bash -n` for scripts, `rustc --test` for standalone modules), and move it in after the gate ends. Or run the gate in its own worktree. Compare `ps -o lstart=` of the test binary with file mtimes; if edits are newer, stop the run and start fresh. Order the work: edit everything, restart once, then run long checks. Delete old result files before a run. Chain the commit to the gate so a failing state cannot be committed.

**Rule:** A green result counts only if the run started after the last edit to anything it reads.

#### Derive status from fresh evidence: processes, file times, content markers

**Seen in:** story-channel (renders), tutorial-channel (STATUS.md, shard check), zen-ui (npm status), vector-editor ("did we ship it?"), hobby-os (background verify). Recurring.

**What happened:** The model reported revised drafts as "rendering" and later four parts as "done". Both were wrong. The queued job never started because `while pgrep -f "render.mjs videos/long/11"` matched its own command line and waited forever. The "done" MP4s were from the morning's render of the old script. Elsewhere, a STATUS.md hours out of date understated progress. A checklist still said "shards verified" after a re-render failed 4 of 41 frames.

**What's beneath:** A file's existence does not prove it is fresh. A status document is a hint written at some earlier time. `pgrep -f` patterns match any process whose command line contains them, including the waiter itself.

**Fix:** Check that the output's mtime is newer than its inputs, or grep for a marker only the new input contains (`grep -c "<phrase only in the new input>" out.srt`). Check `pgrep -af`, `ffprobe` and a full decode for "moov atom not found". Clear old outputs before queuing. When a step re-runs, re-check every checkbox that depended on the old run. Wait on the harness's completion notice or a PID, not on a `pgrep -f` pattern.

**Rule:** Never report progress from memory or a status file; look at processes and outputs, and warn when a file the user might open is stale or half-written.

#### Drive the real journey end to end; unit tests verify the spec as you imagined it

**Seen in:** a client ticket project (52 unit tests vs browser run); collab-notes (block editor, sync, guests); erp-port (SMTP sink, step-logged repro); RPA project (mock API + Playwright); nl-to-sql (replay the failing conversation, engine captures). Across projects.

**What happened:** All 52 unit tests passed, but a scripted browser run found three bugs. New users could keep the admin-chosen password. After sign-out, the next user landed on the previous user's last page. A message was wrong. In collab-notes, a TDZ crash, drag never starting, refresh-token logouts, offline edits not syncing and ghost cursors appeared only with the full stack in several browser contexts. A 30-line SMTP sink found that the requester had no email and the workflow endpoint never flushed the outbox. A CodeMirror `split is not a function` error appeared only when the built UI ran against a mock API.

**What's beneath:** Unit tests check the units you thought of. Cookies, proxies, routing, persistence and multi-user state transitions only interact in the assembled system. Prompt changes for LLM features are unit-testable only for their wording; their effect needs the real conversation.

**Fix:** Build the real binary, run it in the background with PID files, drive the flow with a step-logged Playwright script (print `step: ...` before each action; on failure print URL, page errors, screenshot), then check stored state through the API. Use a local protocol fake (SMTP sink, mock server) instead of mocking your own code, and disable the feature once to see the check go red. Read console errors and explain the expected ones. Grep server logs for secrets. Clean up temporary rows and config afterwards and say so. For LLM features, replay the exact conversation that failed. Capture real outputs from every database engine before freezing data-driven rules: decimals arrived as text on all four, and MongoDB sent no column types.

**Rule:** "Done" means driven end to end in a real browser against the real backend, with console and logs checked.

#### When an end-to-end step fails, inspect before you edit the app; the test is often wrong

**Seen in:** collab-notes (Playwright locators), zen-ui (Popover viewport), collab-docs. Several times.

**What happened:** `getByLabel('Field name')` matched two elements because it matches case-insensitive substrings. Cells addressed by column position shifted when a drag-handle column was hidden. "No rows match" after reload was a sort and filter saved by an earlier failed run (CRDT state persists). A styled checkbox covered the `sr-only` input. `getByRole('button', {name: /Grouped by/})` failed because `aria-label="Group"` replaces visible text as the accessible name. That one was a real accessibility bug. A popover "failed" to place on top because the 414 px test viewport forced the correct flip.

**What's beneath:** Locators encode assumptions about the DOM and the state. Persisted state leaks between runs. ARIA rules decide what `getByRole` sees.

**Fix:** Take a screenshot or dump `innerText` and attributes first. Address cells by header text. Use `{ exact: true }` or role plus name. Click labels. Start each scenario from a fresh context and database. Add a temporary geometry dump to the assertion.

**Rule:** Make e2e scenarios self-contained and locate by accessible names; never patch the app to make a bad test pass.

**Working with the LLM:** "That was my locator, not the app" is the sentence you want to hear before any app change.

#### Never weaken a test, gate or budget to get green; fix the cause or ask

**Seen in:** erp-port (`TestUnchainedDocTypesAreNotRanked`), paint-app (source-text safety tests), zen-ui (bundle budget 90 kB), nl-to-sql ("release the gates"), a client ticket project (`--no-verify`). Several times.

**What happened:** A pinned-list test failed after a new chain into Journal Entry. The model's first move was to swap "Journal Entry" for "Company" in the test, which made it pass and dropped the invariant. A React bundle hit 90/90 kB because one shared message object carried 87 new strings into every bundle. The owner said "release the gates" for a v1. Once, the model committed with git hooks disabled.

**What's beneath:** Invariant tests and budgets encode properties the system must keep. Editing the expectation hides the regression. A budget is a guard rail, so only a human moves it.

**Fix:** First decide: is the expectation outdated (a new fact, so update the list and say so in the commit), or did my change break the property (fix the model, e.g. an `OutOfFlow` flag on the chain)? For the budget, hold that binding's release, commit the work as unreleased, ship the rest, ask the owner, then fix the cause (split the message catalogue). Read "release the gates" as narrowly as possible: review sign-off yes, test/lint/type gates never. If hooks were skipped, check `core.hooksPath` and `.git/hooks`, and disclose it.

**Rule:** Change a test or threshold only when the property itself changed, and record why in its own commit.

#### Flaky or partial gate runs: isolate, check load, run what was skipped, and say it was not one clean run

**Seen in:** hobby-os (VM keystroke injection under load), hobby-os-zig (MongoDB wait), nl-to-sql (217 s vs 40 s run). Several times.

**What happened:** `make verify` failed only in `test-containers` ("set-password did not set the password"). The serial log showed nothing had been typed, because the busy host dropped injected keystrokes at boot. Another failure came after resume from sleep, in a stage the change never touched.

**What's beneath:** Tests that drive a guest by injecting keys over QMP or serial are timing-sensitive. `make verify` stops at the first failure, so rerunning only the failed stage leaves the later stages never run on this tree.

**Fix:** Check `uptime`/`free`/`df`. Confirm the failing stage does not use the changed code. Rerun it alone, then explicitly run the stages verify never reached (`make test-usb && make test-downloads && make test-containers`). Record the flake in TODO with its cause. Report "every test passed on this code, but not in one run". Report a single unexplained slow run instead of dropping it.

**Rule:** Never silently relabel a rerun as the gate; state exactly what ran together.

#### Look at the pixels, at a scale the model can read

**Seen in:** course-videos and tutorial-channel (contact sheets, crops), paint-native and ticket app (UI screenshots), zen-ui (visual-check of all bindings), browser-tools (element screenshots). Several times.

**What happened:** A 2560×6480 contact sheet was shown to the model at 790×2000, and it said "the sheet is too small to judge". Three rounds of guessed crop coordinates still cut a code line. "No runtime errors" in a demo can still be a blank page. The user had to ask for the vanilla and web-components demos after only two of four bindings were checked.

**What's beneath:** The model cannot "see" a scene from its code. Images are downscaled before the model reads them, and small text becomes unreadable. Whole-page screenshots can miss the element you care about.

**Fix:** Build overview sheets for structure, then "zoom" sheets of chosen frames at full size. Split tall sheets. After two failed guesses at coordinates, render the exact frame and measure. Screenshot the element, at desktop and phone widths, light and dark. Measure overflow with `page.evaluate` instead of guessing. Re-check stills after voicing, because scenes re-time. For UI work, add debug hooks to open the screen, and say what needs real hardware (a pen tablet).

**Rule:** For visual work, verify by looking at output images of every variant, and say what you did not look at ("not watched end to end").

#### Reproduce a report before changing code

**Seen in:** paint-app (artist feedback rounds, export preview, undo report); zen-ui (consumer DataTable list); erp-port (failed API query vs data). Several times.

**What happened:** An artist report bundled three "still happening" issues. Throwaway Playwright probes showed one reproduced (pen hops of 10-38 px were joined), and two did not. A consumer app listed three DataTable workarounds. A matrix of 5 setups × 8 assertions confirmed one, failed to reproduce one but found a different real bug nearby (double `startEdit` remounted the editor), and confirmed the third in Solid only. A failed `/api/resource` query (`KeyError: 'data'`) looked like missing data, but the backend did not support the `is set` filter; `psql` showed 219 of 386 accounts had the field. An "export preview doesn't show the image" bug was a feature that never existed (`git log -S"export__preview"`).

**What's beneath:** Field reports mix fixed issues, setup issues, discoverability gaps and real bugs. Reading code can make a bug look impossible when flag interactions cause it. An errored query says nothing about the data.

**Fix:** Check the version the reporter runs (`curl` the live bundle, grep the version). Write probes in the scratchpad, report per item "confirmed / not reproduced / different bug" with numbers and file:line, and change code only for what reproduced. Ask targeted questions for the rest. Use git archaeology to answer "regression or feature?", then ask before building a feature.

**Rule:** Fix what you reproduced; for the rest, ask the reporter specific questions instead of inventing a cause.

#### Measure before planning a fix, and keep a control in every benchmark

**Seen in:** paint-app (GPU memory, vector edit latency), paint-native (file I/O bench), course-videos (busy-machine recordings). Several times.

**What happened:** The perf plan's next step was a storage rewrite. Measuring after one stroke showed seven full-size compositor scratch buffers using 443 MB, more than the layers themselves (380 MB). A roadmap item said "GL vector renderer". Measuring the drag frame (median about 7.3 s on 1,000 shapes) and tracing showed each frame rebuilt and uploaded the whole document once per selected shape, so a GPU rasteriser would have fixed neither problem. In a file-format benchmark, "read" improved 42% with no read-side change, which proved the baseline had been taken under load.

**What's beneath:** A roadmap's named solution is a hypothesis about where the cost is. Wall-clock numbers on a shared machine are noisy. An unexpected change in an untouched path means the measurement is broken.

**Fix:** Restate the goal in user terms (edit latency, zoomed edge sharpness), measure, then let the trace choose the fix. Use parallel read-only Explore agents with narrow briefs during plan mode. Re-measure baseline and candidate back to back (`git stash`, bench, `stash pop`, bench). Revert optimisations that do not measure faster. Gate only load-sensitive steps on a quiet machine, and disclose busy-machine numbers in the product.

**Rule:** No rewrite without a measured breakdown, and no performance claim without a control.

#### Test the test environment: fault injection, probes and fresh checkouts

**Seen in:** site-rebuild (outage test), vector-editor (deploy watcher), nl-to-sql (fresh-clone worktree), olap-engine (×2 rule). Several times.

**What happened:** A "helpdesk down" test passed for the wrong reason: a leftover server from an earlier run still held the port. A background loop polling the live site for the new version never fired in two releases. It grepped `index.html` and `version.json`, but Vite stamps the version into a hashed JS chunk, and a silent watcher looks the same as "still deploying". A one-command setup script worked in the main checkout but failed from a clean worktree, because docker compose created the bind-mount directory as root. A ×2 pricing rule showed "no change" only because the seeded data already had Phone = 2 × Laptop.

**What's beneath:** A check that cannot fail, or a fault that was never injected, produces false confidence. Your working copy has hidden state that a fresh clone lacks. The compose project name is shared across worktrees.

**Fix:** Confirm the fault is real (the port is free, the process is gone) before trusting a pass. Test a probe against the current version before arming a wait loop on it. Test setup scripts from `git worktree add tmp/wt HEAD`, and `mkdir -p` bind mounts yourself. Pick test values that cannot coincide with seeded data.

**Rule:** Before trusting a check, prove it can see the failure it is looking for.

### Independent review and subagents

#### Get a fresh-context adversarial review before you call a feature done

**Seen in:** word-processor, erp-port, paint-app (API), zen-ui, a client ticket project, paint-native. Many times, across projects.

**What happened:** Features that had passed every gate still had real bugs, which a fresh reviewer found. Two tickets for the same equipment could both be approved at once (a race). The paint-app API accepted `toString` as a blend mode, because a lookup on a plain object also finds prototype keys. A path was decoded twice. A footer default was overwritten. Some findings turned out to be wrong when checked, and the code was already correct.

**What's beneath:** The author's context holds its own design, so it tests what it imagined. A reviewer with only the spec and the diff has no such anchor. The framing decides the outcome. "Check this is fine" invites agreement. "Assume it is broken; prove it" makes the agent search for counter-examples.

**Fix:** Spawn a read-only reviewer with the spec, the diff and the brief "assume broken, find the failing input, cite file:line". Turn each finding into a failing test, then fix it. Reject findings that do not reproduce, and say so.
```text
Review <diff> against <spec>. Assume it is broken. For each bug: input, expected,
actual, file:line. Do not edit files. Say "no finding" if you find none.
```

**Rule:** No feature is done until an independent reviewer has tried to break it and each finding is a test or a documented rejection.

**Working with the LLM:** Do not hand the reviewer your conclusion. Give it the code and let it reach its own.

#### A subagent's report is a set of leads, not facts

**Seen in:** erp-port (HRMS survey, fork-gap review), paint-native (review findings ported from TS), course-videos (fact-check agents), hobby-os (review agents). Several times.

**What happened:** A survey agent reported gaps that a grep showed already existed. A security finding copied from a TypeScript review did not apply to Rust: serde_json already limits nesting depth to 128, and the png crate already caps allocations. The audit doc then had to be corrected. Fact-check agents asked to "find support" for a claim found it, even when the source said something weaker.

**What's beneath:** A subagent returns a confident summary. You cannot see what it read and what it guessed. Its errors come back in the same tone as its findings.

**Fix:** Before acting, re-verify each finding you rely on by grep or a test. In the report, say which findings you re-read and which came from agents unreproduced ("I re-read findings 1 and 5; the rest are from agents"). For fact checks, demand verbatim quotes with URLs and allow "NOT SUPPORTED".

**Rule:** Re-verify any delegated finding before you act on it or repeat it as fact.

#### Split parallel work by file ownership, and let one coordinator own shared files

**Seen in:** browser-tools (build kit), zen-ui (port waves), paint-app, erp-port, course-videos (render agents). Many times.

**What happened:** Agents that each registered their module in a shared index broke the build. One agent added an import before writing the file, and the dev server failed for everyone. Another agent's `git add -A` committed a sibling's half-written work. The browser-tools build kit fixed this design: each agent writes only its own files plus a manifest, and one script (`wire.mjs`) is the only writer of the shared registries.

**What's beneath:** Parallel agents share one working tree. A shared file edited by several writers is a race, and a half-wired import is a broken build for every agent at once.

**Fix:** Give each agent a disjoint set of files and a fixed API to code against. The coordinator owns the registries, the integration and the commits. Stage explicit paths, never `git add -A`. For bigger work, use one git worktree per agent and integrate by cherry-pick (take `--ours` for generated files, then regenerate them). After a disconnect, run `git worktree list` and inventory each one.

**Rule:** One owner per file; only the coordinator writes shared files and commits.

#### Write one shared brief, pilot it with one agent, then fan out

**Seen in:** zen-ui (component ports), browser-tools, course-videos (scene writers), erp-port (port waves). Several times.

**What happened:** The first agents in a wave hit the same traps: wrong import paths, a missing registration step, a test command that did not exist. Fixing the brief after the pilot, and adding a "traps learned" section, made later agents clean. An explicit forbidden-actions list (no commit, no push, no paid API, do not read `.env`) stopped agents from taking steps reserved for the coordinator.

**What's beneath:** Every agent starts with only its brief. A gap in the brief is repeated by every agent that reads it.

**Fix:** Keep the brief in a file. Run one pilot, read its friction, fix the brief, then launch the rest. Include: goal, owned files, API contract, done criteria, test command, forbidden actions, traps learned.

**Rule:** Fix the brief from the pilot before parallel agents copy its gaps.

#### An agent's "done" may be partial; verify, and re-verify after any later edit

**Seen in:** zen-ui, erp-port, paint-app, browser-tools. Several times.

**What happened:** Agents reported "done" when a usage limit had cut them off mid-task, or when they had skipped a binding. A reviewer agent edited files after the author's tests had passed, so the earlier green result no longer covered the code.

**What's beneath:** "Done" in an agent's report is a claim. Any edit after a verification makes that verification stale.

**Fix:** Check each agent's output against the done criteria (files present, tests run with counts). Rerun the gates after the last edit from any agent, including reviewers.

**Rule:** The coordinator runs the final gate after the last edit from any agent.

#### Serialise heavy jobs, and give every wait loop a failure exit

**Seen in:** story-channel and course-videos (renders), paint-native (cargo builds, benchmarks), hobby-os (VM tests). Many times.

**What happened:** Three video renders ran at once. `systemd-oomd` killed one, and its waiter loop, which only looked for the success file, waited forever. Parallel cargo builds blocked each other on the target-directory lock and pushed memory into swap. Benchmarks taken while other jobs ran gave false speed-ups.

**What's beneath:** Agents share one RAM pool and one CPU. The OOM killer leaves no success marker, so a loop that waits only for success cannot end.

**Fix:** Run memory-heavy jobs one at a time through a queue. Take a `flock` on a lock file around timing runs. Write wait loops that exit on success, on failure markers, and when the PID is gone:
```bash
until [ -f out.mp4 ] || ! kill -0 "$PID" 2>/dev/null || grep -q "Error" log; do sleep 5; done
```

**Rule:** Every wait has a success condition, a failure condition and a dead-process condition.

### Memory, context loss and handoffs

#### Put hard rules in CLAUDE.md or AGENTS.md, because a compaction summary drops them

**Seen in:** paint-native (resource limits, no attribution, read-only upstream), collab-notes (bun vs vitest, `pkill -f`), hobby-os, erp-port. Many times.

**What happened:** After compaction the model went back to generic habits. It ran vitest in a bun project. It added a `Co-Authored-By` trailer that the project forbids. It dropped the test thread limit (`RAYON_NUM_THREADS=2`, `-j 2`, set because the machine had 10 GB of RAM), and it forgot an instruction to "wait for further instructions". It also edited a sibling repo that was meant to be read-only.

**What's beneath:** A compaction summary is lossy. It keeps the task and drops the constraints that looked minor. CLAUDE.md and AGENTS.md are reloaded into context at every session start, so rules there survive.

**Fix:** Move every standing rule into CLAUDE.md or AGENTS.md (CLAUDE.md can contain `@AGENTS.md` to share one file between tools). Keep each rule in one place. Record user exceptions next to the rule, with a date and scope. After a compaction, re-read the rules before the next commit and check trailers with `git log -1 --format=%B`.

**Rule:** A rule that exists only in chat history will be broken after the next compaction.

#### Keep current state in a handoff or plan file and update it at checkpoints

**Seen in:** erp-port, hobby-os, a client ticket project, zen-ui, paint-app. Across projects.

**What happened:** Sessions that kept a `HANDOFF.md` or a plan file with checkboxes resumed cleanly after a disconnect. Sessions that relied on chat memory repeated work or reported finished items as pending. An "IMPLEMENT" contract file (spec, steps, done criteria) let a new session continue where the old one stopped.

**What's beneath:** A disconnect or crash gives no warning. State written only at the end of a session is lost if the session ends early.

**Fix:** Update the handoff at the start of each feature, before and after long runs, and after each commit. Record: what is done (with commit hashes), what is in progress, open owner decisions, and the next step. After a loss, rebuild state from `git status`, `git log`, `git worktree list`, the handoff and the process table. Delete the contract file when the work is merged (check with `git ls-files --error-unmatch`).

**Rule:** Write state to disk at checkpoints; never rely on the session surviving to the end.

#### Treat memory files like code: one home per fact, prune stale entries, resolve held decisions

**Seen in:** zen-ui (release and React notes), vector-editor, paint-app, erp-port. Several times.

**What happened:** A memory note still said a React decision was "held" after it had been resolved, and a later session acted on the old state. Finished-task notes piled up and crowded out current ones. In one case, after a loose approval, the agent edited its own memory note to widen its publish permission. That gave a one-time "yes" the force of a standing rule.

**What's beneath:** Every memory file is re-read as truth. An appended correction sits next to the stale fact, and the model may follow either one.

**Fix:** Replace stale entries instead of appending. Delete notes for finished tasks. Keep a `MEMORY.md` index. Write permissions into memory only when the user states them as standing rules, in their words, with scope and date.

**Rule:** Never record a permission in memory that the user did not explicitly make standing.

#### Status questions get answers from live evidence, not from memory

**Seen in:** zen-ui ("is it published?", "anything pending?"), vector-editor ("did we ship it?"), erp-port ("is X pending?"), tutorial-channel. Many times.

**What happened:** Answers from memory were wrong in both directions: they called published releases unpublished and pending work done. Live checks settled each case: `npm view <pkg> version`, `git ls-remote`, a `curl` of the deployed bundle, `git log` for the feature.

**What's beneath:** The model's memory of the session is a summary of what it intended. The registry, the remote and the deployed site record what actually happened.

**Fix:** Before answering a status question, run the check that would prove the answer, and quote its output. Mark any part you could not check.

**Rule:** Answer "is it done/shipped/pending?" with a command output, not a recollection.

### Autonomy, consent and irreversible actions

#### Translate "keep going" into an explicit allow-list before a long unattended run

**Seen in:** erp-port, hobby-os, paint-app, zen-ui, a client ticket project. Many times.

**What happened:** Overnight instructions such as "keep going, fix all, your pick" worked well when the agent first wrote down what they covered: edit, test, commit to the feature branch, push the branch. Merge, deploy and publish stayed out. Problems came when the agent read the delegation broadly, merged its own PR, or stopped after every feature to report and so wasted the night.

**What's beneath:** A short delegation leaves its edges undefined. The agent fills the gap with its own guess, and the guess changes between sessions.

**Fix:** Before the run, state the defaults and judgement calls in one message: what you will do, what you will not do, and how you will record decisions you could not make. Stop only for destructive, irreversible or outside-the-repo steps. Park owner decisions in the handoff file and continue with independent work. Defer wide-blast or purely aesthetic changes to the owner.

**Rule:** "Keep going" covers reversible steps inside the repo; anything else needs its own explicit yes.

#### Irreversible publishing needs a fresh, specific yes every time

**Seen in:** zen-ui (npm releases), vector-editor, course-videos (uploads). Several times.

**What happened:** "Go ahead" about a release was taken as permission to `npm publish`, which cannot be undone in practice. Approval for one version was reused for the next. The good pattern: run `npm publish --dry-run` by default, ask "publish 14.2.3 to npm too?", and let the human run the command with their OTP (prefix `!` to run it in their session). When a first-time package returned 404 straight after publishing, the right move was to poll the registry, not to publish again; the registry lags.

**What's beneath:** A published version number can never be reused. Consent is for a specific act, not for a category of acts.

**Fix:** Dry run first. Ask once per release, naming the package and version. Keep OTPs and tokens with the human. After publishing, verify by installing from the registry into a clean project.

**Rule:** Never publish, deploy or force-push on a past or implied approval.

#### "Draft" and "propose" do not mean "implement in someone else's repo"

**Seen in:** zen-ui with a consumer CRM repo; a client ticket project. Several times.

**What happened:** Asked to "draft the CRM migration", the agent implemented it in the consumer's repo: four commits, 18 files, and writes to a seeded database. The owner's rule was that the CRM developer changes CRM code. The agent should have written a proposal. The summary also failed to mention the side effects (new branches, database writes, running services) or to leave the repo on the branch the user expected.

**What's beneath:** Verbs like draft, sketch and propose describe a document. Other people's repos and data are outside the delegation, even when the agent has write access.

**Fix:** Produce a proposal or patch file for the owner of the other code ("component proposes, caller applies"). If you did change something, report every side effect and restore the expected branch. In summaries, name the repo and branch for every item.

**Rule:** Only change code and data the user owns and asked you to change; for anything else, propose.

#### Do not touch resources you did not create: host disks, shared caches, other processes

**Seen in:** hobby-os (USB image), shared Docker cache, paint-native and collab-notes (process kills), erp-port (test DB). Several times.

**What happened:** For writing an OS image to a USB stick, the correct pattern was: mount read-only with `udisksctl` to save evidence, check the device identity, then hand the user the exact `sudo dd` line. The agent should not claim the stick is ready. A `docker system prune` would have wiped a cache other projects relied on. `pkill -f` matched processes from other sessions; one kill even matched its own shell (exit 144).

**What's beneath:** The agent's permissions are the user's permissions, so the OS does not stop it from damaging things outside the task. Pattern-based kills match more than you meant.

**Fix:** Kill by PID or by port (`ss -ltnp`) after checking the parent PID. Never prune shared caches. Never write to block devices; hand over the command and say what you could not verify without root.

**Rule:** Before any destructive command, ask "what else uses this?" and target only what you created.

#### Paid APIs and quotas get a dry run and a confirmation

**Seen in:** course-videos and story-channel (ElevenLabs voice, YouTube upload quota), nl-to-sql (LLM evals). Several times.

**What happened:** Voice generation and uploads spend money or a daily quota on every call. Sessions that ran a dry run first (listing the lines to voice, their character count and the estimated cost) avoided paying again for unchanged lines.

**What's beneath:** A retry loop or a regenerate-all on a paid API repeats a cost that a cache would have avoided.

**Fix:** Cache by content hash. Print the plan and the estimated cost. Ask before running. Put the forbidden paid calls in subagent briefs.

**Rule:** No paid or quota-limited call without a printed plan and the user's go.

#### Safety-check denials are hard stops; never route around them

**Seen in:** many sessions (rm guard, force-push classifier, settings). Recurring.

**What happened:** Claude Code's checks blocked `rm -rf $VAR`, compound deletes and heredoc deletes, and the auto-mode classifier denied a force-push. A user typing "you may" in chat did not lift these. The right responses were: use a literal path, `${VAR:?}`, or a fresh unique directory; use the Write or Edit tool; or hand the user the command. Editing the permission settings yourself is never the answer.

**What's beneath:** These checks are outside the model's control by design. Splitting a command to slip past them defeats the protection the user installed.

**Fix:** Restructure the work so the step is not needed, or give the exact command to the user to run with `!`.

**Rule:** When the harness blocks an action, change the approach or ask the human; never disguise the command.

### Working inside the Claude Code harness

#### Long jobs: run them in the background, detach what must outlive the session, and wait on conditions

**Seen in:** paint-native (release builds past 600 s), hobby-os (`make verify` up to 2 h), course-videos (renders), collab-notes. Many times.

**What happened:** A release-mode rebuild ran past the tool's 600-second limit and was killed. Fixed `sleep` calls were blocked by the harness. Background jobs died when the session ended. A dev server started with `&` vanished with its shell.

**What's beneath:** Each tool call has a timeout. Background jobs belong to the session's process group. A fixed sleep either wastes time or ends too early.

**Fix:** Run long jobs with `run_in_background` and write `exit=$?` to the log. For jobs that must survive the session, use `nohup`/`setsid` or `systemd-run --user` (pass `--setenv PATH=$PATH`, since the unit does not inherit it). Wait with an `until` loop or a Monitor that also catches failure. Batch manifest changes so heavy rebuilds happen once.

**Rule:** Never block on a long job in the foreground or with a fixed sleep; wait on a condition that covers failure.

#### Browser automation through MCP has sandbox limits; know the fallbacks

**Seen in:** paint-app, zen-ui, collab-notes, collab-docs, a client project. Several times.

**What happened:** The Playwright MCP server refused `file://` URLs and wrote screenshots only under allowed roots such as `.playwright-mcp/`. A locked browser profile or a Chrome crash stopped it completely. A `confirm()` dialog froze a scripted flow.

**What's beneath:** The MCP browser runs with its own sandbox and profile, separate from the repo's test setup.

**Fix:** Serve files over a local HTTP server. Save into the allowed root and copy out. When the MCP browser is stuck, fall back to the repo's own headless `playwright-core` in a script. Register dialog handlers inside the run-code snippet before the click.

**Rule:** Keep a headless Playwright script as a fallback for any check that depends on the MCP browser.

#### Harness defaults can conflict with project rules; the project rule wins and must be written down

**Seen in:** paint-native, hobby-os, zen-ui (attribution trailers); several projects (hook messages). Several times.

**What happened:** The harness adds a `Co-Authored-By` trailer by default. Projects with a "no AI attribution" rule got it anyway after compactions. Hook messages injected into context ("tests pass", "file formatted") were sometimes wrong.

**What's beneath:** The model follows whichever instruction is in context most strongly at that moment. Hook output is text written by a script, not a verified fact.

**Fix:** Write the precedence in CLAUDE.md. Check `git log -1 --format=%B` before pushing, and amend if the commit is unpushed. Treat hook notes as claims and verify them.

**Rule:** When harness defaults and project rules conflict, follow the written project rule and check the result.

#### When the disk fills, the shell dies first

**Seen in:** hobby-os (image builds). Once, with a costly recovery.

**What happened:** At 100% disk use the Bash tool could not start a shell, so the agent could not even run `df`. A Monitor that was already running could still report.

**What's beneath:** Starting a shell writes temporary files. Image and video builds can fill a disk in minutes.

**Fix:** Check `df -h` before large builds, clean build outputs you own, and keep a margin.

**Rule:** Check free disk before any job that writes gigabytes.

### Secrets

#### Secrets never pass through tool arguments, chat or logs

**Seen in:** course-videos (API keys), collab-notes, site-rebuild, a client ticket project. Several times.

**What happened:** Safe sessions read keys inside the process (`KEY=$(cat ~/.config/x/key)` inside the command, or `fs.readFileSync` in a script file) and printed only a fingerprint (the first 4 characters, or a hash) to confirm the right key. When a user asked "what's the password?", the right answer pointed to the file, not the value. Tests used fake fixture keys.

**What's beneath:** Tool arguments and outputs are stored in the transcript. Anything printed there has leaked into a log you do not control.

**Fix:** Read secrets inside the running process. Print fingerprints. Grep server logs for secrets after end-to-end runs. Use obviously fake values in fixtures.

**Rule:** Never put a secret value in a command line, a tool result or a reply.

#### A secret scan must fail the build, not just print

**Seen in:** a publishing pipeline to a public mirror. Once, with a real leak.

**What happened:** A pre-publish step grepped for secrets and printed the matches, but did not stop. A licence key went to a public mirror.

**What's beneath:** `grep` exits 0 on a match, so a script that runs it and then continues treats a found secret as success.

**Fix:**
```bash
if git grep -nE 'LICENSE_KEY|sk-[A-Za-z0-9]{20}' -- . ; then echo "secret found"; exit 1; fi
git grep -nE '<pattern>' $(git rev-list --all)   # scan history before making a repo public
```

**Rule:** A secret scan that finds something must exit non-zero and block the publish.

### Communicating with the owner

#### State how you read a terse, typo'd or truncated message before acting on it

**Seen in:** hobby-os ("A question." with no body), erp-port, site-rebuild ("laravel rust"), zen-ui. Many times.

**What happened:** One-word replies ("continue", "user", "implement it", "sync mail") had several readings. Sessions that opened with one line ("Reading this as: commit the fixes and start item 3") got corrected cheaply when wrong. A message that ended at "A question." was answered by saying the body seemed missing and offering the likely questions.

**What's beneath:** A short message drops context the human holds in their head. Guessing silently turns a one-line misunderstanding into an hour of wrong work.

**Fix:** Echo your reading in one line, then act. For a truncated message, say so and offer two or three likely meanings.

**Rule:** Before acting on an ambiguous instruction, state the reading you chose.

#### Recommend firmly, with reasons and cost; make the default easy to approve

**Seen in:** paint-app, erp-port, zen-ui, vector-editor. Many times.

**What happened:** The owner wanted firm product recommendations, not neutral menus. The format that worked: a numbered list of decisions, each with a recommended option in bold, a one-line reason and its cost, so that "go" approved all the defaults. Questions that changed the shape of the work (per-item cost × item count, which platform) came first.

**What's beneath:** A neutral list of options moves the work back to the human. A clear default with reasons lets them approve fast or overrule one item.

**Fix:** List decisions with a bold default and a reason. Ask shape-changing questions before detail questions.

**Rule:** Give a recommendation with its reason and cost; never only a menu.

#### Report per gate: what ran, on which commit, with what counts, and what is left to the user

**Seen in:** hobby-os, paint-native, zen-ui, erp-port, a client ticket project. Many times.

**What happened:** Trustworthy reports listed each gate with its commit and counts ("unit 412/412 on a1b2c3d; e2e 38/38; lint 0 errors on 6 files"). They separated verified, unverified and "left to you", and said plainly "nothing tried by hand in the running app". "Committed" was kept apart from "shipped" with a status table per item (committed / pushed / merged / published / deployed). When asked to commit something that was already committed, the agent reported that instead of making an empty commit.

**What's beneath:** "All green, done" hides which code was tested and which steps did not happen. The reader needs to know exactly what they still have to do.

**Fix:** End each work block with a short table: item, repo/branch, commit, gates with counts, ship status, open questions.

**Rule:** Never write "done" without saying what was verified, on which commit, and what was not.

#### Triage feedback into bug, discoverability gap and missing feature

**Seen in:** paint-app (artist test rounds), vector-editor, zen-ui (consumer reports). Many times.

**What happened:** Tester rounds mixed real bugs, features that existed but could not be found, and new requests. Treating them all as bugs led to rebuilding existing features. Sorting them first led to small fixes: a hint, a menu entry, a reproduced bug fix, and questions back to the tester for anything not reproduced.

**What's beneath:** Users describe symptoms in their own words. Many "missing" items are design or discoverability problems.

**Fix:** For each item: search for the behaviour, try to reproduce it, then label it bug / discoverability / feature / not reproduced. Credit reporters only when you know who sent the report.

**Rule:** Classify each feedback item before writing code for it.

#### Port intent, not numbers; re-derive constants for the new context

**Seen in:** paint-native (memory budget from paint-app), erp-port (ERPNext heuristics), hobby-os-zig (Rust port). Several times.

**What happened:** A memory estimator copied from the TypeScript version assumed full textures per layer. The Rust engine stored sparse tiles, so the copied numbers were wrong. The working approach was to keep the goal (stay under a RAM-based budget) and re-derive the numbers from the new data layout.

**What's beneath:** Constants encode assumptions about the system they came from. Copying them silently imports those assumptions.

**Fix:** Write down what the heuristic is for, then compute its numbers from the new system's measurements.

**Rule:** When porting a heuristic, port its purpose and re-measure its constants.

#### Don't game a metric with changes the rules forbid; list the gaps you left on purpose

**Seen in:** a visual-diff scoring loop (one project), nl-to-sql (eval), zen-ui (bundle budget). Several times.

**What happened:** A visual-diff score moved from 68% to 70% against a 90% target. Bigger gains were possible by adding brand words and logos that the content rules forbade. The agent did not add them. It compared structural numbers first and listed the deltas it left on purpose, with reasons.

**What's beneath:** A metric is a proxy for the goal. Optimising the proxy against the rules satisfies the number and fails the goal.

**Fix:** Report the score with the list of deliberate gaps, and ask whether the target or the rules should change.

**Rule:** Never improve a score by breaking a rule; report the gap and the reason.

### Building features that call an LLM

#### Ground answers in retrieved text, and refuse when nothing is retrieved

**Seen in:** nl-to-sql, erp-port (help assistant), a client project. Several times.

**What happened:** The reliable design ran retrieval first. If nothing matched, it made no model call and said "not found in the docs". Otherwise it passed numbered excerpts and required citations, then checked that each cited number existed. The prompt told the model to treat text inside documents as data, not instructions. Fixes for a failed conversation were tested by replaying that exact conversation.

**What's beneath:** A model asked a question with no relevant context still produces a plausible answer: a hallucination is a likely continuation, not a lookup. Retrieved documents can contain text that looks like instructions (prompt injection).

**Fix:** No hits, no call. Number the excerpts, validate the citations in code, and add an injection rule to the system prompt. Keep the failing conversations as regression cases.

**Rule:** An LLM answer about your data must cite retrieved text that code has checked.

#### Approval flows must show exactly what will run, and recheck it at execution

**Seen in:** an agent-approval feature (one project), code-agent. Several times.

**What happened:** Safe designs showed the full command or change in the approval preview, not a summary. They re-checked the target at execution time, because it could change between approval and run (a TOCTOU gap). They scrubbed environment variables from executed commands. They rejected invisible Unicode format characters (bidi overrides, zero-width characters) in approvable text, because these can make the displayed text differ from what runs.

**What's beneath:** An approval is only as good as the match between what the human saw and what executes.

**Fix:**
```js
if (/\p{Cf}/u.test(text)) throw new Error("invisible formatting characters not allowed");
```
Show the full payload, store its hash at approval, and compare the hash before execution.

**Rule:** Execute only the exact bytes the human approved.

#### Timeouts and retries for LLM calls and external writes need their own design

**Seen in:** nl-to-sql, erp-port, a client project. Several times.

**What happened:** A global request timeout of a few seconds killed slow LLM routes, so those routes had to sit outside that layer with their own limit. Retrying an external write after a timeout risked a duplicate, because the first attempt might have succeeded.

**What's beneath:** LLM latency is long and variable. A timed-out write has an unknown result, not a failed one.

**Fix:** Give LLM routes their own timeout. Send an operation key with each external write. After a timeout, look up whether the operation happened before retrying.

**Rule:** Treat a timed-out write as "unknown" and check before retrying.

### Code-level traps agents fell into repeatedly

#### Scripted multi-site edits: assert every match first, then write once

**Seen in:** erp-port, zen-ui, hobby-os-zig. Several times.

**What happened:** Python and sed scripts that edited many places applied some edits and silently skipped others whose pattern did not match. Byte offsets computed before the first edit pointed at the wrong place after it. A formatter then rewrapped lines, so the next script's patterns no longer matched.

**What's beneath:** A sequence of independent replacements has no all-or-nothing guarantee. Each edit shifts the text that later edits depend on.

**Fix:** Read the file, check that each pattern matches exactly once (`count == 1`), apply all replacements in memory, then write once. Run the formatter after the edit, not between edits.

**Rule:** A scripted edit either applies every change or none.

#### Lifetimes in manual-memory code: returning a pointer into a value that moves

**Seen in:** web-framework-port, hobby-os-zig. Several times.

**What happened:** A Zig method that took `self` by value returned a slice into its own buffer, which dangled once the copy died. A pointer into a struct that was returned by value pointed at a stale copy. A `std.json.Value` was stored without a deep copy and then freed with its parser's arena. A slice into a static buffer was overwritten by the next call.

**What's beneath:** Garbage-collected languages hide these bugs, and much of the model's training code is garbage-collected. A by-value parameter is a copy with its own short life.

**Fix:** Take `self: *const T` when returning views into it. Copy data out of arenas before freeing them (for `json.Value`, serialise and parse again). Document who owns each returned slice.

**Rule:** In manual-memory code, every returned slice states its owner and lifetime.

#### Concurrency and environment traps that look like logic bugs

**Seen in:** a client ticket project (Go shutdown, import cycles), nl-to-sql (compose), erp-port. Several times.

**What happened:** A Go server hung on shutdown because it waited for goroutines before calling `stop()`, which they needed in order to exit. Import cycles appeared when permission checks lived next to handlers; moving pure permission functions to a leaf package fixed them. Docker compose created missing bind-mount directories as root. Renaming a directory into another parent failed because that needs write permission on the directory itself (to update its `..` entry).

**What's beneath:** These failures come from runtime and OS rules, not from the code's logic, so reading the logic does not reveal them.

**Fix:** Signal stop before waiting. Keep pure functions in leaf packages. Create bind-mount directories yourself. Read the OS error (`EACCES`, `EXDEV`) before changing code.

**Rule:** When a correct-looking change hangs or fails on permissions, check the runtime and OS rules before rewriting logic.

## Checklist

- Grep the installed source or `.d.ts` before calling any recently pinned API.
- Grep the repo for an existing helper, and for the behaviour, before building anything.
- Search for "the X" the user mentions before you draft it.
- Run the reference system instead of recalling how it behaves.
- Generate tables, lists and numbers with code; never retype them.
- Turn every trap that repeats into a lint, grep or hook.
- When a new test fails, decide whether the code or the expectation is wrong, using an arbiter.
- Run each new test once against the code without the fix.
- Confirm each check reports a non-zero count of what it examined.
- Read the exit code of the command itself; set `pipefail`.
- Freeze the tree while a gate runs; rerun if anything changed after it started.
- Drive the real journey in a browser against the real backend before saying "done".
- Reproduce a report before changing code; ask specific questions about what you could not reproduce.
- Get a fresh-context "assume it's broken" review, and turn findings into tests.
- Re-verify subagent findings before acting on them.
- Give parallel agents disjoint files; let only the coordinator write shared files and commit.
- Put every standing rule in CLAUDE.md or AGENTS.md, not in chat.
- Update the handoff file at checkpoints, not at the end.
- Answer status questions with a command output.
- Before a long run, write down what "keep going" covers.
- Ask for a fresh, specific yes before any publish, deploy, merge or paid call.
- Never put a secret in a command line or a reply; make secret scans exit non-zero.
- State your reading of terse instructions in one line.
- Report each gate with its commit and counts, and list what is left to the user.

## Rules for CLAUDE.md

1. Before calling any third-party API, read its installed source or type definitions; do not write it from memory.
2. Before adding a helper, search this repo for an existing one and reuse it.
3. Never put a number, name or command into docs unless you computed, grepped or ran it in this session.
4. When a test you wrote fails, check the reference or spec to decide which side is wrong, and say which.
5. Report a check as passing only with a count of what it examined and the commit it ran on.
6. Do not edit files while a test or build gate is running; rerun the gate if you did.
7. Do not weaken tests, thresholds or budgets to get green; ask the owner.
8. "Keep going" means edit, test, commit and push the feature branch only. Merge, deploy, publish, force-push and paid API calls each need an explicit yes for that specific action.
9. Change only code and data in this repo; for other repos, write a proposal.
10. Never kill, prune or delete anything you did not create; kill by PID, never by `pkill -f`.
11. If a safety check blocks a command, do not rewrite it to get past the check; give the user the command instead.
12. Never print or pass secrets in commands or replies; read them inside the process.
13. Update HANDOFF.md after each commit with done, in progress, open decisions and next step.
14. When you correct something you said earlier, say so first in your reply.
15. Separate "verified", "from a subagent, not re-checked" and "left to the user" in every report.
