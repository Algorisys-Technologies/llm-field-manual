# Rules for AI coding agents (CLAUDE.md / AGENTS.md)

Distilled from 1,097 lessons across about 100 projects. **Part 1** is universal: paste it into any
repo's `CLAUDE.md` or `AGENTS.md`. **Part 2** holds stack-specific rules: paste only the sections
that match the repo. Each rule links back to the chapter that explains *why*.

## Part 1 · Universal rules

### Facts and sources
1. Before calling a library or std API, read its **installed** source or type definitions
   (`node_modules/**/*.d.ts`, `~/.cargo/registry/src`, `$(zig env lib_dir)/std`, `go doc`). Never write
   versions, props, token names or signatures from memory. (ch. 01, 08, 10)
2. Never put a number, name, path or command into docs, reports or narration unless you computed,
   grepped or ran it in this session. Mark anything else "unverified". (ch. 01)
3. Statutory rates, thresholds and platform policies are dated data with a source and a verified flag,
   never constants in code. (ch. 12, 17)
4. Before writing a helper or feature, grep for an existing one and for the closest sibling feature;
   reuse or extend it. (ch. 01, 17)

### Proving things work
5. A check counts only if you have seen it fail: show every new test red on the unfixed code
   (`git worktree add` of the base commit, or `git stash push -- <fix files>`). (ch. 02)
6. Report a check as passing only with the count of what it examined, the commit it ran on, and its
   own exit code. Zero tests run, zero rows checked, or a skipped suite is a failure. (ch. 02)
7. Never read `$?` after a pipe or judge a gate by grepping its output. `cmd > log 2>&1; rc=$?`, then
   read the log. Chain commits with `&&`. (ch. 03)
8. Do not call a failure "flaky", "pre-existing" or "load" without evidence: a run on the base commit
   and isolated repeats. If you could not find the cause, say "root cause not found". (ch. 02, 14)
9. Verify the real artifact: drive the UI in a real browser (both themes, phone width), `ffprobe` the
   video, install the packed tarball in a clean project, fetch the live bundle. (ch. 02, 04, 10, 13)
10. Before testing against a server, confirm it is **your** process and that it started after your last
    change; readiness is a real API call, not `/health`. (ch. 03, 08)
11. Never weaken a test, threshold, budget or checker to get green. Find the cause, or stop and ask. (ch. 01, 02)
12. Do not edit the working tree while a build or test gate runs from it; use a separate worktree. (ch. 02, 03)

### Editing safely
13. Every scripted edit asserts its anchor matched exactly once; multi-file scripts check all anchors
    before writing any file. Read `git diff` afterwards. (ch. 03, 09)
14. Edit JSON/YAML through a parser, keeping formatting byte-stable; prefer the Write/Edit tools over
    heredocs, and quote heredoc delimiters (`<<'EOF'`). (ch. 03, 08)
15. When you add a field, type or invariant, grep every constructor, copier, serializer and hand-written
    list for it. When you fix a bug, sweep the repo for the same broken assumption. (ch. 00, 10)

### Processes, machine and data
16. Never `pkill -f` / `pgrep -f`; it matches your own shell. Kill by saved PID, process group, or the
    port's owner after checking its `/proc/<pid>/cwd`. (ch. 03)
17. Never kill, prune, reset or delete anything you did not create: other sessions' servers, Docker
    volumes, the dev database, user media. No daemon-wide `prune`. (ch. 03, 16)
18. Dry-run every destructive command and review the exact list first; never `find -prune -delete`. (ch. 03)
19. Long jobs run as `systemd-run --user` units (or `run_in_background`) with a log and a final exit line;
    wait on a completion signal that also fires on failure, never on chained `sleep`. (ch. 03)
20. Before blaming code for many failures at once, check the host: `df -h`, `/proc/loadavg`, suspend,
    memory, other sessions. (ch. 03, 14)

### Scope, git and shipping
21. "Keep going" covers reversible work inside this repo: edit, test, commit, push the feature branch.
    Merge, deploy, publish, force-push, paid API calls, making a repo public and writing to devices each
    need an explicit yes for that action. Hand the user the exact command. (ch. 01, 04)
22. Stage explicit paths, never `git add -A` in a tree with changes you did not make; read
    `git diff --cached --stat` before committing. (ch. 04)
23. Move `main` only by a proven fast-forward. Never `--force`; never `git checkout` under a running dev
    server. (ch. 04)
24. A release is done only when the registry or production serves the new version and it contains the
    change. "Pushed" is not "shipped". (ch. 04)
25. Follow the repo's own rules (commit message format, AI attribution, branch flow) over your defaults,
    and keep following them after context compaction. (ch. 00, 04)

### Security and privacy
26. Never print, log or commit secret values; never read `.env` or credential files to learn
    configuration. Answer secret questions with names, presence and hashes. (ch. 15)
27. Take tenant and user identity only from the authenticated token; scope every query by owner/tenant;
    lookups fail closed. (ch. 07, 11, 15)
28. Treat model output, downloaded code and uploaded files as untrusted input. Install unvetted packages
    with `--ignore-scripts`; add no dependency or Docker image without approval. (ch. 15)
29. Run the `owasp` skill (`/owasp --diff`) before a PR and report OWASP Top 10:2025 IDs. (ch. 15)

### Memory and reporting
30. Write decisions, with reasons, into the repo (AGENTS.md, spec Decisions, ADR, HANDOFF.md) in the
    same commit as the change. Update HANDOFF.md during long runs. (ch. 01)
31. In every report, separate: verified (with numbers) / from a subagent, not re-checked / not checked /
    waiting on the user. Disclose your own mistakes first. (ch. 01)
32. After a disconnect or context loss, rebuild state from git and test output and report it before
    changing anything. (ch. 17)

---

## Part 2 · Stack-specific rules

### 01 · Working with an LLM coding agent  ([chapter](01-llm-collaboration.md))

- Before calling any third-party API, read its installed source or type definitions; do not write it from memory.
- Before adding a helper, search this repo for an existing one and reuse it.
- Never put a number, name or command into docs unless you computed, grepped or ran it in this session.
- When a test you wrote fails, check the reference or spec to decide which side is wrong, and say which.
- Report a check as passing only with a count of what it examined and the commit it ran on.
- Do not edit files while a test or build gate is running; rerun the gate if you did.
- Do not weaken tests, thresholds or budgets to get green; ask the owner.
- "Keep going" means edit, test, commit and push the feature branch only. Merge, deploy, publish, force-push and paid API calls each need an explicit yes for that specific action.
- Change only code and data in this repo; for other repos, write a proposal.
- Never kill, prune or delete anything you did not create; kill by PID, never by `pkill -f`.
- If a safety check blocks a command, do not rewrite it to get past the check; give the user the command instead.
- Never print or pass secrets in commands or replies; read them inside the process.
- Update HANDOFF.md after each commit with done, in progress, open decisions and next step.
- When you correct something you said earlier, say so first in your reply.
- Separate "verified", "from a subagent, not re-checked" and "left to the user" in every report.

### 02 · Verification and testing: proving it works  ([chapter](02-verification-testing.md))

- Never report "tests pass" without the number of tests that ran; a run with zero matching or executed tests is a failure. Use `go test -v`, `--summary all` or the runner's count.
- For every bug fix, write a regression test and show it failing without the fix (git worktree of the base commit, `git stash push -- <impl file>`, or a reverted line confirmed with `git diff`). State this in the report.
- Do not call a failure "pre-existing", "unrelated" or "flaky" without evidence: a run on the base commit in a worktree, and isolated repeats. Name the test and the reason.
- Never read `$?` after a pipe. Redirect output to a file, then check the exit code and grep the file.
- Before changing product code to fix a failing test, check the test's own assumptions (names, zero values, ordering, timing, precision). Grep real labels, constants and error codes; never invent them.
- Tests must not duplicate production logic; import the real code. Expected values come from an independent source.
- Never use fixed sleeps or `networkidle` in browser tests. Wait for a specific state that is false before and true after the step.
- Use Playwright `getByRole` with `exact: true`, scope inside dialogs, and never use `force: true` to hide an overlap bug. Capture `pageerror` and console output in every browser script.
- Inject a clock for domain time only. Timeouts, lock waits and poll deadlines use a real monotonic clock.
- In shared test databases, give every created record a unique per-run name (`uniq()`), and run each new DB test twice in a row.
- Before running tests against a server, verify it is the current build and answers a real API query; never rely on `/health` alone. Never restart shared infrastructure while a suite runs.
- Do not edit files while a test suite or sweep is running; use a separate git worktree for parallel work.
- Run browser and desktop-app tests headless (xvfb for Electron) with isolated profiles; never touch the user's own browser session, editor profile or demo data.
- Before calling UI work done, drive the screen once in a real browser and read screenshots in light and dark themes and at phone width. If you did not, write "not opened in a browser" in the report.
- In every report, state which verification layers ran and which did not, every retry and known flake, and any regression you caused.

### 03 · Shell, processes and the dev environment  ([chapter](03-shell-processes-env.md))

- Never run `pkill -f` or `pgrep -f` with a pattern that appears anywhere in the same command. Kill by saved PID (`$!`), by the PID that owns the port (`ss -ltnp 'sport = :PORT'`), or with `pkill -x <name>`. Wait on PIDs or log markers, not on `pgrep -f`.
- Never kill processes you did not start. Check `/proc/<pid>/cwd` is inside this repo before signalling a port's owner; if you disturb another project or session, restore it and say so.
- Never report a gate as passed from a piped exit status. Run `cmd > log 2>&1; rc=$?`, then read the log. Commit only behind `&&` or after testing `rc`.
- Start dev servers with `setsid` (or `run_in_background`), record the real PID or PGID, use `--strictPort`, and stop them by process group. After stopping, confirm the port is free.
- Before trusting results from a local server, confirm it is your process and that it started after your last change.
- Do not chain `sleep` to wait. Use `run_in_background` and its completion notice, or one until-loop whose pattern matches both success and failure.
- Jobs longer than ten minutes run under `systemd-run --user` or `setsid`, with absolute `--working-directory`, explicit `PATH`, a per-run log, and a final `exit=<status>` line.
- Do not edit the working tree while a long gate runs; draft in the scratchpad or a separate worktree.
- Write source files with the Write tool. If you must use a heredoc, quote the delimiter (`<<'PY_END'`), make it unique, and pass values as arguments.
- Every scripted edit asserts the anchor's exact match count. After any bulk or regex edit, read `git diff -U0` before continuing.
- Edit JSON or YAML with a parser, never with sed.
- Never run `find ... -delete`, `rm -rf` with variables, or any prune command without first printing and reviewing the exact list. Never combine `-prune` with `-delete`.
- Ask before deleting anything that is not regenerable (user media, Docker volumes, models, data folders). Check for running builds and other agent sessions before clearing shared caches.
- Never print secret values from `.env` or the environment. Quote `.env` values that contain spaces or shell metacharacters.
- Say exactly what was verified: "compiled" is not "ran", and "the harness exited 0" is not "the output is correct".

### 04 · Git, releases, packages and CI  ([chapter](04-git-release-ci.md))

- Never use `git add -A` or `git commit -a` in a working tree that contains changes you did not make. Stage explicit paths, run `git diff --cached --stat` and a secret scan, and list what you left uncommitted.
- Commit, push, merge or release only when the user explicitly asks. "Commit and push" is not "ship". Report exactly which commits were pushed and how a merge was done (PR or direct fast-forward).
- Move `main` only by fast-forward. First prove `git log HEAD..origin/main` is empty. Never use `--force`. Use `--force-with-lease=<branch>:<full-sha>` only for an approved history rewrite.
- Never run `git checkout` or `git switch` while a dev server or long-running test uses the working tree. Move refs with `git push origin A:B`, or use `git worktree add` in the scratchpad.
- When splitting work into several commits, build and test each staged snapshot (`git checkout-index -a --prefix=<scratch>/`) before committing it.
- Gate commits on test exit codes with `&&`, never `;`. Do not pipe long-running commands into `head` or `tail`. Log to a file instead.
- Before making a repository public or pushing to a new remote, scan the full history for secrets, personal data and large files, then report what remains exposed. Leave licence choices and history rewrites to the owner.
- A release is done only when the production artifact or registry serves the exact new version and contains the change. Poll for it, and never report "shipped" from a push or publish exit code.
- Before shipping, follow the project's written release procedure step by step, check that no one else has shipped (origin and the live version), and follow its commit-message and attribution rules.
- Verify every package release by unpacking the tarball, grepping for the change, and installing it into a clean consumer project with strict type checks.
- Never depend on a branch URL. Pin git or tarball dependencies to a full commit SHA or a published version, and pin versions exactly where the repo says so.
- Never run `npm audit fix --force`. Use targeted updates and `overrides`, move paired packages together, and compare a real build output before and after.
- Before adopting or upgrading a dependency, check its licence, peer dependency ranges and changelog for breaking changes, and ask the owner when the licence or a major version changes.
- Leave steps that need the user's credentials or OTP (npm publish, auth flows) to the user. Hand over the exact command.
- When running git on a repository you do not control, disable hooks, fsmonitor, pagers and filters, clear `GIT_*` config, and never use a shell.

### 05 · Zig  ([chapter](05-zig.md))

- This project uses Zig 0.18-dev. Your Zig knowledge is older. Before using any std API, grep `$(zig env lib_dir)/std` for its current signature. The installed std wins over memory and docs.
- Current idioms: `ArrayList` is unmanaged (`.empty`, `append(gpa, x)`); I/O goes through `std.Io`; `main` takes `std.process.Init`; `std.lang` replaces `std.builtin`; `bitpack` replaces `packed`; type info uses `field_names`/`field_types`/`param_types`.
- Never use `**` for array repetition; use `@splat`. Parenthesise any expression that mixes bit, arithmetic, comparison or `orelse`/`catch` operators.
- Never give a parameter, local or capture the same name as any declaration in the file (functions, methods, constants). Name functions as verbs.
- When unsure whether a language feature works, compile a 10-line probe in the scratchpad before writing the module.
- A Zig module is not done until a test references it and calls each public function; "it compiles" proves nothing for unreferenced code.
- Never return a pointer or slice to a stack local or a runtime `&.{...}`. Use `inline fn`, a `comptime` parameter, a caller buffer or an allocator.
- When porting Rust, check every value that borrows from an argument: who owns the memory, and is it still alive when the value is used?
- Never assign a union or struct from fields of itself; copy the fields into locals first.
- Always brace loop and `if` bodies when an `else` follows.
- Give `@min`/`@max` results an explicit type (`const r: u32 = @min(...)`).
- Env vars do not invalidate the Zig build cache. Run env-dependent tests with `--cache-poison=poisoned` or run the test binary directly.
- Run tests in Debug or ReleaseSafe with `std.testing.allocator`. A value of 170/0xAA in a panic means undefined or freed memory.
- Before claiming a fix to a cache, lifetime or flaky failure, rerun it cleanly at least twice.

### 06 · Rust  ([chapter](06-rust.md))

- Before using any crate API, read its source for the locked version in `~/.cargo/registry/src/`. Do not write crate code from memory.
- Fix the first compiler error only, then rebuild.
- When the borrow checker complains, restructure (compute a value first, then mutate once; collect before mutating) before adding `clone()`, `Rc`, `RefCell` or `unsafe`. Explain any clone you add.
- In async code use `Box<dyn std::error::Error + Send + Sync>`; prefer `tokio::join!` when work need not move to another task.
- Never compare a `Result` with `==`; use `is_ok_and`, `matches!` or a `match`.
- Before saying done, run `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings` and `cargo test`, and show the `test result` lines.
- Do not apply a clippy suggestion that moves a call with side effects (UI widgets, I/O) into a guard or condition.
- Do not edit `Cargo.toml` while a cargo build is running; restart it after.
- Write user files only through the atomic write helper.
- In Tauri apps, make cross-origin HTTP calls from Rust commands, not from webview `fetch`.
- For UI or rendering changes, render a PNG and inspect it before reporting success.
- Restart the dev server after any server-side change before testing in the browser.
- Authorisation checks live on the server, at the unit the server sends (row, document, tool); never only in the client.

### 07 · Go  ([chapter](07-go.md))

- Never use a predeclared identifier (`any`, `len`, `new`, `string`, `error`, `copy`, `min`, `max`) as a variable name.
- Before adding a package-level helper, grep the package for the name; prefix new helpers with their feature.
- Never write `v, _ := x.(T)` on values from the database or `map[string]any`; use the project's typed getters (`getFloat`, `getDate`, ...) or check `ok`.
- Parse stored datetimes with `time.ParseInLocation` in the configured site zone; never `time.Parse` for zone-less values.
- Treat LLM JSON output as hostile: decode it token by token, rejecting duplicate and unknown keys.
- Derive tenant and user identity only from the authenticated token. Every by-ID query filters by tenant; foreign IDs return 404.
- Never call an external service inside a database transaction; use the after-commit hook.
- Run `go vet ./...` and `go test -race ./...` before reporting done, and compare any failure with the base branch first.
- Never run a golden-file update flag (`UPDATE_*=1`) without first reading the failing diff and confirming it contains only intended additions.
- Always use `go build -o <path>` for main packages; never commit build outputs.
- Build test Fiber apps with the same config as the server, and `url.PathEscape` names in test URLs.
- Use the standard library features of the project's Go version (1.22 routing and loop variables, `testing/synctest`, `errgroup`) before adding libraries or sleeps.
- In scripted edits, use raw strings and assert that each anchor matched; run gofmt only on files you changed.
- Compute test constants (epochs, totals) with a tool, not mentally.

### 08 · TypeScript, JavaScript and Node tooling  ([chapter](08-typescript-node.md))

- After editing anything under `src/`, restart the Vite dev server (kill by process group, start with `< /dev/null`) and wait for HTTP 200 before running browser tests.
- Never edit, create or format files in the working tree while a test suite is running against it; queue the change and say so.
- If the browser shows behaviour that contradicts the source, `curl` the served module and compare it with the file before changing any code or config.
- A TypeScript task is not done until `tsc --noEmit` (or the project's `check` script) passes; `bun test` and Vite do not type-check.
- Before calling a library API you have not seen used in this repo, grep its installed `.d.ts` and cite the line.
- Type maps keyed by a closed set as `Record<Union, V>` so new members fail the build where unhandled.
- Decode every external input (API response, JSON attribute, postMessage, file) at runtime into a typed value or a named error; never cast `res.json()`.
- Never use `eval` or `new Function` on user-typed or synced text; write a recursive-descent parser.
- When adding a field to a data type, grep every function that constructs or copies it, decide keep or drop for each, and add a round-trip test.
- Scripted edits must assert each anchor matches exactly once, report "N of M files changed", and be followed by `git diff --stat` plus a parse or type check.
- Do not rewrite JSON files with load/dump unless a no-op round trip is byte-identical; otherwise make anchored text edits.
- Write files atomically (temp file + rename) when a dev server is watching them.
- Libraries: every bare `import()` in `dist` must be a dependency or an optional peer; verify with the packed tarball in an empty consumer app.
- Put scratch scripts that import project packages inside the repo in a gitignored folder, not in `/tmp`.
- Report a suspiciously small measurement (bytes, counts, durations) as a probable harness bug, not as a pass.

### 09 · Python, .NET and Elixir  ([chapter](09-python-dotnet-elixir.md))

- For scripted text edits, use a helper that asserts `s.count(old) == expected` and fails with the file name and anchor; never use `sed` on a pattern you have not proven unique.
- Multi-file edit scripts check every anchor before writing any file, use absolute paths, and are saved as files in the scratchpad.
- If an edit script fails part-way, report which files were already written (`git diff --stat`) before rerunning anything.
- After a mass edit, state the expected number of changed files and compare it with `git diff --stat`.
- Before writing code that reads a data file or config, print one record or grep for the key; do not guess the format or location.
- Never name a Python script after a standard-library module; run scratch scripts with `python3 -I`.
- In repos with a `.venv`, run Python as `.venv/bin/python`; for one-off dependencies use `uv run --no-project --with <pkg>` and do not install into system Python.
- Retry handlers for HTTP in Python catch `OSError` and `http.client.HTTPException` and retry only 429 and 5xx.
- Before changing a type or calling an API across several C# files, confirm the signature and compile one file first.
- In C#, cast one branch to `object` when a conditional expression feeds `object`, `dynamic` or COM.
- For .NET 10+ test projects using xunit v3, configure Microsoft.Testing.Platform in `global.json` and do not add VSTest packages.
- Pin Erlang and Elixir together in `.tool-versions`; prefix all Elixir library modules with the library namespace.
- Before an upgrade or refactor, record the test count and failures grouped by exception, and compare against that baseline afterwards.
- Do not accept "built successfully" from a native build; verify by loading every required module or library.

### 10 · Frontend, UI, graphics and design tools  ([chapter](10-frontend-ui.md))

- Never write package versions, CSS token names, utility classes, icon names or component props from memory. Read them from `npm view`, the installed `.d.ts` files and the built CSS, and say where each came from.
- In SolidJS, do not read props or create effects or memos after an `await`; capture values first or use `runWithOwner`. Use `on()` and `untrack` so an effect tracks only its intended trigger.
- Do not use `structuredClone` on values that may come from a Solid store; use a typed clone helper.
- Before declaring a UI change done, open it in a real browser with `pageerror` and console listeners, click through the user's actual path, and take screenshots at 390 px and a desktop width. Report anything you did not exercise.
- Every new regression test must be shown failing on the unfixed code (`git stash push -- <fix files>`), and every equivalence or "no visible change" test needs a positive control proving the feature changes the output.
- Do not size layouts with `calc(100vh - Npx)` guesses. Use a bounded flex or grid chain with `min-width: 0` / `min-h-0` and `minmax(0, 1fr)`; check computed styles of the ancestor chain before changing values.
- Do not use `!important` to win a cascade fight. Find the winning rule from computed styles and fix order, scope or specificity.
- Every interactive element must have an accessible name on the element itself; verify it by measuring in a browser. Never convey status by colour alone. Every gesture needs a keyboard path.
- Compute WCAG contrast for any new colour pair (4.5:1 text, 3:1 UI boundaries) before using it.
- In WebGL code, restore all global state a helper changes, never call synchronous `readPixels` on an interactive path, and treat a `null` from `gl.create*` or a lost context as "do not save".
- Use one transform function per element type for rendering, selection overlays and hit-testing. When adding a state field or a type, grep for a sibling and update every hand-written list, dependency list and serializer.
- Any operation that may overwrite or drop user data (load errors, compaction, multi-tab saves, rules that write into input cells) must preserve the original and require a version check or explicit confirmation.
- Never change the formula behind a saved setting without a per-object version marker, and keep golden render fixtures that are regenerated only to add cases.
- For CRDT documents, build anything shared outside the collaboration (public pages, copies, exports) from the current value, never from update bytes, and run document-triggered side effects only for local transactions.
- When you could not reproduce a cause, label it "inferred" and say what evidence would confirm it.

### 11 · Databases, data and backend design  ([chapter](11-data-backend.md))

- Never call `db.Begin()` (or acquire a pooled connection) in code that may run inside a transaction; pass the transaction or a tx-bound store, and use savepoints for nested rollback.
- Side effects outside the database (email, jobs, search sync, webhooks) run in after-commit hooks and are dropped on rollback; test both paths.
- Any check-then-insert invariant across rows must lock the parent row with `SELECT ... FOR UPDATE` in the documented lock order, or use a constraint; add a parallel test run with `-count=20`.
- Escape LIKE wildcards in user input and put access-control predicates inside the SQL query, never in post-filtering.
- Every `ON CONFLICT (cols)` needs a matching UNIQUE index; if adding one to existing data, write a dedupe step first and test on planted duplicates.
- Read generated migrations line by line; execute up, down and up once before committing; look up constraint names in `pg_constraint` instead of guessing.
- Do not edit a migration or rename a patch ID after any database has applied it; say so explicitly if an exception is unavoidable.
- Test seeds and migrations on a scratch database (create, run twice, compare aggregates, drop); never reseed or reset the dev database without the user's explicit go-ahead.
- Before trusting a test run, confirm the database is up and the disk has space; if a "flake" recurs a second time, investigate instead of rerunning.
- Do not restart the dev stack or run dev servers against the test database while a suite runs.
- End-to-end tests assert the final stored rows, not that an API returned "accepted" or 200.
- Never rely on a text filter as the main defence for SQL from users or LLMs; enforce read-only with login privileges and read-only transactions, and test each layer by breaking it.
- Production error responses for 5xx contain only a generic message; add a test for it.
- Never build links in emails from request headers; use the configured app URL.
- When you add a check or gate, demonstrate once that it fails on the error it is meant to catch.

### 12 · ERP, accounting and porting a system from an upstream reference  ([chapter](12-erp-porting.md))

- When porting, the reference decides correctness. Order of evidence: running oracle, reference tests and fixtures, reference source, docs, your own assumptions. Say which one you used.
- Before porting a feature, grep the reference for its implementation, tests and live callers. If it does not exist upstream, do not build it; record why.
- Port the reference's own tests alongside each feature. If your test disagrees with an upstream test, upstream wins.
- Before trusting differential results, confirm the oracle runs the same source you read (hash the files). Report any version gap.
- If only the oracle shows extra stock, value or rows, check for leftover state in the oracle before changing the port.
- Never change the port to match a reference bug silently, and never diverge silently. Record each deliberate difference in docs/port/<feature>.md and in the commit message.
- Copy conditions, rounding points and aggregation order exactly from the reference; do not generalise a flag to a whole purpose or DocType.
- Every statutory rate, slab or threshold is dated data with a verified flag, never a constant in code. Mark figures you got from memory or the web as unverified.
- In formula and rule engines, an unknown identifier is an error at save time, never a default of 0.
- When adding a dimension to ledger rows or removing a guard, grep every aggregate reader and flip the guard's test.
- Cancel or delete derived rows by the owning voucher's id, never by columns other operations change.
- For any bulk destructive operation: one transaction, empty filters narrow instead of widen, and name the undo path.
- Do not loosen a test tolerance to make a money test pass; find where precision was lost.
- When you touch the oracle or another shared environment (temp files, data), say so in your report.

### 13 · Media and content pipelines: video, voice, YouTube  ([chapter](13-media-content.md))

- A video is not done until you have checked: ffprobe streams and duration, a full decode, audio vs video duration, ebur128 loudness and true peak, caption cue count, and a contact sheet of frames decoded from the final MP4.
- You cannot hear or watch output. In every completion report, list what you verified (with numbers) and what a human must still check (pronunciation, real playback). Never write "verified" for something you only inferred.
- Narration lines are authored in written form. Spoken forms come from the pronunciation table. Captions must never contain respellings.
- Narration is an API for scenes: after any script edit, grep T.word anchors on changed lines and import every chapter module to run its checks before rendering.
- Before any paid TTS run: proofread and fact-check the whole script, check the cache will be reused where nothing changed, and run the dry-run cost estimate. Do not change speed or voice without stating that it re-bills everything.
- After every voicing run, flag clips by duration ratio, transcribe flagged clips, confirm with a larger model, and only then re-voice. Fix tags in the script generator, not only in generated files.
- Keep TTS delivery tags short and delivery-only; never describe the scene inside a tag.
- Do not introduce a cheaper draft voice or other intermediate step the user did not ask for.
- Join videos with stream copy only after confirming identical stream parameters; re-encode only the new clip to match. Offset captions and chapters by measured ffprobe durations, never planned ones.
- Never run two jobs that write the same build folder. When stopping a pipeline, check for and kill orphaned ffmpeg children, and stop your own background watchers when done.
- Every number in narration, thumbnails and publish text must trace to a recording, a data file or a cited source; generate volatile values from recordings.
- Look up platform rules and policies on the day and quote the source. Never reuse another creator's footage, characters, music or real brand UI.
- When the user states a general preference, write it into the project's agent docs and memory.

### 14 · Systems: building an OS, VMs and low-level testing  ([chapter](14-systems-os-vm.md))

- Before building OS-level features, state whether you are changing the kernel or only userland, and wait for confirmation if it is not written down.
- After editing a kernel config fragment, grep the resolved `.config` for every option you added and report any that did not take effect.
- Never hand-pick firmware files; derive them from `modules.builtin.modinfo` and record every absent file with a reason.
- Read kernel or upstream tool source before you write behavioural claims (exit codes, file formats, name rules) into a spec.
- In VM tests, send each key press and release together, and wait for an observable guest state before each step. Never use fixed sleeps before an assertion.
- When many VM checks fail at once, first check host suspend (`journalctl -k | grep -i suspend`), load (`/proc/loadavg`), memory and disk, and report it before touching code.
- You may rerun a failed end-to-end suite once on a quiet host. If it fails again, treat it as a real regression. State this rule before rerunning.
- Do not commit a change while an intermittent test failure it might cause is unexplained; report what is still unknown.
- Do not loosen a test assertion to get a pass without saying that it is provisional and what it might hide.
- Never run a build target that rewrites artefacts a running test or VM is using; launch from existing artefacts instead.
- Do not run two QEMU suites or a full test build alongside a running VM on this host.
- Any change made by hand inside a VM must also go into the provisioning script.
- For one-off VM investigations, write a scratch probe that imports the test harness, and capture stderr and exit status with timestamps.
- Show every new test failing against the unfixed code before you trust it.
- Say "untested" for any hardware path you could not exercise, and name the likely failure point.

### 15 · Security and privacy  ([chapter](15-security-privacy.md))

- Never print secret values. Answer questions about secrets with key names, presence checks and SHA-256 match/no-match only.
- Do not read `.env` or credential files to discover configuration. Read the code and scripts that use it. If a permission check denies an action, choose a different legitimate route and do not work around it.
- Before the first push to any remote, or before changing a repo's visibility, grep the staged tree and the full history for the actual secret values and for personal data, then report counts and any remaining exposure (such as author emails).
- Pass secrets to processes through files with mode 0600 or environment variables, never through argv.
- Treat input from workspace settings, cloned repositories, uploaded files and admin-authored rules as untrusted. Validate, bound and canonicalise it before use.
- Never widen a dev server's file-serving root to the repository. After changing it, probe a secret path with curl and confirm a 403.
- Any CSRF token must come from the request body or a header. Session-less JSON endpoints must reject non-`application/json` content types.
- Authorisation and eligibility lookups must fail closed: an empty, unknown or errored result denies.
- Never run `npm install` (or another package manager's install) with lifecycle scripts on unvetted packages. Use `--ignore-scripts` and pin to a commit or exact version.
- Verify every downloaded binary, model or source tarball against the publisher's digest or an independent source before use, and use `curl -sSfL`.
- Report security and privacy findings to the user the moment you find them. Escalate design-level decisions (two-person rules, licence or exposure trade-offs) instead of deciding them yourself.
- For security reviews, use the `owasp` skill (`/owasp --diff` for a branch), report OWASP 2025 IDs, separate findings the branch introduced from pre-existing ones, and confirm suspected holes with real requests.

### 16 · Containers, infrastructure and performance  ([chapter](16-infra-docker-perf.md))

- Never run `docker system prune`, `docker volume prune`, `docker image prune` or similar daemon-wide cleanup. Remove only containers, volumes and networks you created, by name or by a label you set (`--label owner=agent-test`), and never send a destructive command's output to `/dev/null`.
- Write Dockerfiles with exec-form `ENTRYPOINT`, a non-root user, and a server that handles SIGTERM by draining work within a deadline. Verify by timing `docker stop` and checking the exit code is 0.
- Do not claim an image or deployment works until it has passed the end-to-end suite as built, and once through the production reverse proxy on HTTPS.
- Behind a reverse proxy, derive the public origin from trusted `X-Forwarded-Proto`/`X-Forwarded-Host` or a configured `APP_URL`. Do not add CSRF trusted-origin exceptions to make tests pass.
- After a production build, grep the client bundle for server-only modules and secret names, and report the result.
- Before a containerised build step, list the files it reads and make sure none are symlinks pointing outside the mount.
- Wait for database containers with the real query, retried until it succeeds twice, not with container status.
- When stacking VMs, containers and VPNs, list each network's subnet and keep them disjoint.
- Before attributing a slowdown to code, rerun it, time each component separately, and check machine load; report noise as noise.
- Before proposing a performance rewrite, measure a scaling sweep (several input sizes) and name the step that grows. Encode the agreed budget as a test.
- Measure browser performance only in a foreground tab, with paired runs on one fresh page.
- State the evidence level for every claim: planned, compiled, ran locally, ran in the image, ran behind the proxy.

### 17 · General engineering craft  ([chapter](17-engineering-craft.md))

- Before trusting any new test, lint rule, gate or grader, show it failing on a planted fault or with the fix reverted, and report that you did.
- Judge typecheck, lint and test results by exit code, never by counting matched lines.
- Never change correct content to get past a checker; fix the checker narrowly, add a test case, and tell the user.
- Before writing a new utility or feature, grep for an existing implementation and for the closest feature with the same lifecycle; reuse or extend it.
- Make multi-file scripted edits all-or-nothing: verify every anchor before writing any file, and run `git status` and `git diff` after any aborted script.
- After a merge or conflict resolution, check for duplicate object keys and duplicate list entries before building.
- When you change what a shared function or parameter means, list every caller and convert or retest each one.
- Regenerate committed derived artefacts (prerendered docs, generated files) after the build, and grep them for a string from your change before committing.
- Do not use fixed sleeps in UI tests; use retrying queries, and reproduce suspected flakes under artificial CPU load.
- For facts about libraries released after your training data, check the installed package's type definitions or run a probe; do not rely on blog posts or memory.
- Verify statutory codes and rates on the web, store them as configurable data, and mark them "verify".
- Do not tick a checklist item until you have evidence the work is done.
- Never run sudo; give the user the smallest exact command plus a fallback.
- Keep real secrets out of project files; examples use placeholders and secrets go in user-level config.
- After a disconnect or context loss, rebuild state from git and the test output, and report it with a plan before changing anything.
