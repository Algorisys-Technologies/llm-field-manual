# 02 · Verification and testing: proving it works

> This chapter is about evidence. An LLM coding agent writes code fast and reports "tests pass" just as fast. Neither the code nor the report is proof.
>
> The lessons below come from about 390 real incidents across erp-port (a Go port of ERPNext), paint-app, zen-ui, vector-editor, browser-tools, web-framework-port, hobby-os, nl-to-sql, the video pipelines and several client projects. They show the same pattern again and again:
>
> - a green result that meant nothing
> - a red result blamed on "flakiness" that was a real bug
> - a real bug that only a different layer of testing could see
>
> The goal is that you can look at a "done" claim, from yourself or from the model, and ask the right question: **what exactly ran, could it have failed, and what is still unverified?**

## Mental models

### 1. A green result is a claim with a hidden denominator

"Passed" means "nothing that ran failed". It says nothing about *how much* ran. Many tools report success when zero things were checked:

```
go test -run 'TestTaxRule$'      -> ok   (pattern matched nothing)
go test ./modules (no DB URL)    -> ok   (every test called t.Skip)
zig build test                   -> ok   (cached: binary not re-run)
tsc --noEmit -p .                -> 0    (root tsconfig has "files": [])
cmd | tail; echo $?              -> 0    (exit code of tail, not cmd)
probe "radios are aligned"       -> PASS (examined 0 radios)
```

Every one of these happened in these projects. The fix is the same each time: print the denominator. Count the tests, cases, assertions, rows, rounds or files that were really examined, and treat zero (or a suspiciously small number) as a failure. A run that finishes in milliseconds, or where every test fails in 0.00 s, is a harness event, not a result about your code.

### 2. A test is evidence only if it can fail

A test written after the code, by the same author (human or model), shares the author's assumptions. It can pass because it checks something that was always true, because it selects the wrong element, because it catches its own `TypeError`, or because it compares the code's output with itself. The only proof that a test is connected to the behaviour it names is to watch it fail when that behaviour is removed.

```
         fix applied          fix removed
test:    PASS                 FAIL      -> the test guards the fix
test:    PASS                 PASS      -> the test proves nothing
```

There are cheap ways to get the right-hand column: run the new test against the old commit in a `git worktree`, `git stash push` only the implementation file, `sed` out the guarded line and restore it, or perturb a golden fixture. This is manual mutation testing. A mutant must change *behaviour*. A mutant that breaks compilation proves nothing, and a `sed` that silently matched nothing proves nothing either.

### 3. An oracle must be independent of the thing it judges

An oracle is whatever tells you the right answer. The strongest oracles here were: the reference implementation running live (ERPNext in Docker for erp-port, upstream Laravel fixtures for web-framework-port, Rust `regex` test data for zig-regex, the old Rust binary for a Zig port), an independent reader (`pdfinfo`, `ffprobe`, `xkbcomp`, Python `zlib`), and domain identities (assets = equity + liabilities, GST return totals = ledger totals). The failures came when the oracle shared machinery with the code under test: a "reference render" that read the same caches as the optimised render, a PDF parser written by the same author as the PDF writer, a test that mirrored the production function inside the test file. If the oracle and the code share a mechanism, a bug in that mechanism makes both agree.

### 4. Every failure belongs to exactly one of four bins, and you must decide which before you edit code

```
              reproduces on the base commit?
                   yes                 no
 reproduces    +----------------+-----------------------+
 alone,        | pre-existing   | REGRESSION (yours)    |
 every time?   | (report it)    |                       |
               +----------------+-----------------------+
 only under    | environment /  | race or load-sensitive|
 load / once   | harness noise  | code you touched      |
               +----------------+-----------------------+
```

The tools for placing a failure in a bin are: rerun alone with repeats, run the same test on the base commit (a worktree keeps your tree intact), alternate old/new runs in both orders under the same load, and read *where* the failure happened (setup, the reference side, a build cache, or an assertion). "Flaky" is a conclusion that needs this evidence, not a label for "I do not want to look". In these sessions, "flaky under load" was several times a real bug: a data race in a test fake, a crash-looping Docker stack, a random control in a visual test, a quadratic test.

### 5. Two kinds of time: domain time and elapsed time

Tests need to control time, so code gets an injectable clock. But there are two different questions code asks of a clock. *Domain time*: "what date is it?", "has this TTL expired?", "is this ticket overdue?". That should go through the fake clock so tests can travel. *Elapsed time*: "how long have I waited for this lock or this long-poll?". That must use a real monotonic clock. When both use the same fake clock, a frozen test clock freezes the network: a lock wait loops forever (web-framework-port) and a long-poll never reaches its deadline (a C# orchestrator). Similarly, a fake clock cannot move an external server's clock: Redis expires keys on its own time, so you assert on the TTL Redis reports.

The same split applies to waits in end-to-end tests. A `sleep` is a guess about machine speed. A wait for a *specific, complete, observable state* (the save status is "saved", the whole serial line has arrived, the login form has detached) has no timing assumption.

### 6. Shared state is the usual reason "it passes alone and fails in the suite"

State that outlives one test leaks into the next: module globals (password defaults, rate-limiter buckets), a persistent test database (fixed record names, a stale fiscal year, a "0" written into a link field), the real mouse pointer in a browser test runner, globals stubbed in a Bun test file (Bun runs all files in one process), the shared `~/.cache/ms-playwright`, a shared Vite dependency cache, a shared Postgres container that a dev-stop script also stops, and the machine's CPU itself. When a test passes alone and fails in a suite, list the shared state before reading the test logic.

### 7. Each verification layer sees different bugs; say which layers you did not run

Unit tests with fakes, API tests, differential tests against an oracle, a real browser, a real device and a human looking at pixels each catch bugs the others cannot. In erp-port, six screens passed the Go suite, 360 oracle cases and a leak check, and the very first browser pass found a picker grid that made a whole feature unusable. In nl-to-sql, only an end-to-end run of the real binaries saw a zero `created_at`. In hobby-os, QEMU has no backlight or battery, so "the screen dims at 5 %" stayed unverified until real hardware. A good report lists the layers that ran and names the ones that did not ("not opened in a browser", "not seen on real hardware").

## Lessons

### Did the check actually run?

#### A pass with zero, or too few, checks is a failure

**Seen in:** erp-port, zen-ui, a client Go/React project, zig-regex, vector-editor, a client project (many times, across projects)

**What happened:** A new Go test passed "in 5 s on the first try"; the `-run` pattern matched nothing. A Vitest run collected no tests because a shared fixture outside the Vite root could not be read. A zen-ui radio-alignment probe "passed" after examining 0 radios. Leak checks "passed" over 0 of 7 rounds because the seeded document had no connections. A randomized differential test in zig-regex reported no mismatches but had silently skipped most generated patterns through `catch continue`. A DOM check printed "NOT PORTED ... 0 assertions run" and exited 0.

**What's beneath:** Test runners and custom harnesses report the absence of failures. Skips, empty filters, setup errors swallowed by `catch`, and early returns all look identical to success unless something counts what ran. In Go, `ok` without `-v` hides "no tests to run" and every `t.Skip`. In a generator loop, `catch continue` turns every setup error into a silent skip, so a broken generator gives a green test that checks almost nothing.

**Fix:** Make every check print and assert its denominator.
```zig
// zig-regex differential test
try testing.expect(checked > 5000); // floor on real comparisons
if (checked < 200) std.debug.print("skip: {s}\n", .{@errorName(err)}); // temporary: why cases drop
```
For Go, rerun with `-v` and grep `=== RUN <name>` and `--- SKIP`. For harnesses, report `ran N of M` and exit 1 when N is 0.

**Rule:** Every pass prints its count; zero examined is a failure, and a count far below expectation is a bug in the harness.

**Working with the LLM:** Claude often caught this itself ("all pass on the first run. That's suspicious enough to confirm with -v"). Ask for an explicit floor whenever the model writes property, table-driven or sweep tests.

#### A result that arrives too fast, or too uniform, is about the harness

**Seen in:** a client Go project, a client Go/React project, nl-to-sql, browser-tools (several times)

**What happened:** Every new red test failed in 0.00 s. A targeted test "failed" in 0.015 s after three earlier "passes". Every Firefox test failed in 2-7 ms while Chromium failures took 700 ms. A reviewer's test reported FAIL in 0.003 s.

**What's beneath:** Real assertions take real time and fail for varied reasons. Identical, instant failures mean the process never reached the code: the `.env` file did not exist (and `2>/dev/null` hid the error from `source`), the test was run directly instead of through the Makefile that sets the database URL, Firefox was not installed, or the package did not compile. The earlier "passes" were equally meaningless: they had skipped.

**Fix:** Read durations as data. Group failure messages (`grep _test.go:[0-9]+: | sort | uniq`) and confirm each one names the missing behaviour. Run focused tests through the same entry point the project uses (`make test-x`), so they get the same environment.

**Rule:** Uniformly instant results are infrastructure; read why before you count them.

#### Exit codes lie through pipes, caches and timeouts

**Seen in:** zen-ui, olap-engine, course-videos, erp-port, paint-app (several times)

**What happened:** `npx tsc -p ... | tail; echo tsc=$?` printed `tsc=0`, which was the exit code of `tail`. `zig build test 2>&1 | tail -15; echo $?` did the same. `timeout 300 node smoke.mjs | cut -c1-400 | head` printed nothing because the killed pipeline lost its buffered output. A leak check under `timeout 600` ended partway and its partial log looked fine.

**What's beneath:** In a shell pipeline, `$?` is the status of the last command. `set -o pipefail` or `${PIPESTATUS[0]}` gives the first one. Tools like `head`, `cut` and `tail` buffer, so when `timeout` kills the pipeline their buffered text is lost. A killed run (exit 124 for `timeout`, 143 for SIGTERM) is not a pass; it is no result at all.

**Fix:** Redirect to a file and read the status of the tool itself.
```bash
npx tsc -p tsconfig.app.json > out.txt 2>&1; echo "tsc=$? errors=$(grep -c 'error TS' out.txt)"
(cmd > run.log 2>&1; echo "EXIT $?" >> run.log)   # background runs: always leave an exit marker
```

**Rule:** Never read `$?` after a pipe; capture to a file, then grep; record the exit code so a killed run cannot pass for a green one.

**Working with the LLM:** Claude self-corrected ("That tsc=0 is the pipe's exit code, not tsc's"). It also once hid a failing line with its own grep filter; always check the summary line as well as filtered output.

#### Build systems cache test results; prove the new tests executed

**Seen in:** web-framework-port, olap-engine (several times)

**What happened:** After adding tests, `zig build test` reported success instantly. It was not clear the new tests ran.

**What's beneath:** Zig's build system caches the run step of a test binary by input hash. If nothing it hashes changed, it replays the cached result. Separately, a new Zig test file only runs if the root test block references it, because Zig analyses lazily.

**Fix:** Touch the test file (`echo "" >> tests/x_test.zig`) and run `zig build test --summary all`. Check that the test count went up (127, 14 new). When a gated test is enabled, compare passed and skipped counts before and after (skipped stayed at 39 while total rose by one).

**Rule:** After adding tests, confirm the reported count increased; a green cached run is not evidence.

**Working with the LLM:** Claude did not claim "tests pass" until the count proved the new tests ran. Make that a standing rule.

#### Environment-gated tests skip silently and look green

**Seen in:** erp-port, web-framework-port, olap-engine (several times)

**What happened:** `go test ./modules -run 'Tax|Totals'` passed, but most tests call `t.Skip` when the test-database URL variable is unset, and the DB container was stopped. Redis and pgvector tests in web-framework-port skip when their URL variable is unset.

**What's beneath:** Gating integration tests on an environment variable keeps the suite portable, but a skip is reported like a pass in the summary.

**Fix:** Start the dependency and wait for readiness (`pg_isready`), run through the project script that sets the URL, and rerun with `-v`, grepping for `--- PASS` and `--- SKIP`.

**Rule:** After enabling or writing a gated test, prove it ran by name or by the skipped count.

#### A type checker can be green because your file was never in the program

**Seen in:** zen-ui, vector-editor, course-videos (several times)

**What happened:** A deliberately wrong route (`paths.trip("ooty")`) produced no TypeScript error: the folder was excluded by the tsconfig. In vector-editor, `npx tsc --noEmit -p .` exits 0 on any input because the root `tsconfig.json` is a solution file (`"files": []` plus `references`).

**What's beneath:** `tsc` checks exactly the files its config includes. A solution-style root config includes nothing; only `tsc -b` or the leaf config checks code. "0 errors" is a statement about the program, not your file.

**Fix:** `tsc -p tsconfig.app.json --listFiles | grep -c <edited file>` to prove inclusion. Give special folders their own config that extends the main one.

**Rule:** Before concluding "the checker allows it" or "it type-checks", confirm the file is in the compilation.

#### Zig analyses lazily: tests passing does not mean the program compiles

**Seen in:** hobby-os-zig, web-framework-port (several times)

**What happened:** All unit tests passed, then `zig build` found errors in the programs: non-`pub` fields, error-set mismatches, wrong pointer types.

**What's beneath:** Zig only analyses declarations reachable from a root. A test build's roots are the `test` blocks, so `main` and anything only `main` calls is never type-checked. `std.testing.refAllDecls(@This())` helps but reaches only public declarations, one level deep. The same laziness means a new module "compiles" until something imports it.

**Fix:** Run both `zig build test` and `zig build` before calling work green. For a new subsystem, use a temporary scratch root (`test { _ = @import("workflow/store_contract.zig"); }`) and delete it before committing.

**Rule:** In Zig, build every artifact as well as the tests.

#### A guard that nothing invokes is not a guard

**Seen in:** vector-editor, paint-app

**What happened:** A new `scripts/build-memory.test.mjs` was outside the directory the habitual `bun test frontend` covered, and there was no `npm test`. In paint-app, nine-plus Playwright workflow scripts lived under `docs/testing/` and ran only when someone remembered; two had gone stale.

**What's beneath:** A test file's existence proves nothing about its execution. Checks that are not on the release path rot silently.

**Fix:** One canonical entry point (`"test": "bun test frontend scripts"`, `bun run test:browser` with a runner that retries once and exits non-zero), named in CLAUDE.md's ship steps.

**Rule:** After adding a test, run the command the project's release flow uses and confirm the count went up.

### Proving a test can fail

#### Watch every regression test fail without the fix

**Seen in:** paint-app, paint-native, zen-ui, hobby-os, vector-editor, collab-notes, browser-tools, erp-port, client projects (across projects, many times)

**What happened:** New tests, e2e specs, a 329-command sweep and a Rust authz test all passed on their first run. Nobody knew whether they depended on the fix. When checked: one paint-app test failed on old code and exposed a *shipped* bug (a feathered mask exported wrongly in several releases); a baseline run exposed a test that was not measuring concurrency the way intended; a browser-tools language-switcher test failed 2 checks before the fix, as it should.

**What's beneath:** A test that passes with and without the fix is not load-bearing. Tests written after the fix are especially at risk, because they are shaped by the code that already exists.

**Fix:** Three cheap ways to get a red run:
```bash
# (a) old code in a separate checkout, working tree untouched
git worktree add --detach $SCRATCH/wt-base HEAD     # or the last shipped sha
ln -s $PWD/frontend/node_modules $SCRATCH/wt-base/frontend/node_modules
# start a dev server there on another port, run the same test, then:
git worktree remove --force $SCRATCH/wt-base
# (b) stash only the implementation, keep the new test
git stash push -- src/tickets/Tickets.tsx && npx vitest run -t "primary button"; git stash pop
# (c) temporarily revert the fix line with a marker, run, restore, grep the marker is gone
```

**Rule:** Every bug fix lands with a test that was seen to fail without the fix, and the report says so.

**Working with the LLM:** Claude did this unprompted in several projects and it is the single strongest guard against the usual "tests pass" overclaim. Write it into CLAUDE.md so it happens every time.

#### Mutation checks must change behaviour, and must actually land

**Seen in:** paint-native, a client project, zen-ui, nl-to-sql (several times)

**What happened:** In paint-native, Claude reverted a fix with `sed -i '176s/.../.../'` to check the new test, and the test still passed: an earlier edit had shifted line numbers, so the `sed` matched nothing. In another case, `git stash` put back the old version of the *test* too, so the "red" run tested old code with an old test. In zen-ui, an `if (false && ...)` mutation broke the test build; with no summary line, it proved nothing. A `grep -l BadgeProps` matched no file, so the first prop probe "passed" without any edit.

**What's beneath:** `sed 'Ns/old/new/'` silently does nothing when line N no longer contains `old`. A stash without a pathspec stashes everything. A compile error is not a failing assertion.

**Fix:** Edit by unique pattern (a Python `str.replace` with an assertion that the snippet occurs exactly once), then `git diff` to confirm the change landed. Pathspec the stash and check `git status --short` shows the test still modified. Mutate by removing a behavioural call (`this.openAt(...)`), and confirm exactly the expected tests fail (1 failed, 8 passed).

**Rule:** Confirm the mutation applied and compiled before trusting what it shows.

#### Keep a tiny scripted mutation tester and run it over boundary constants

**Seen in:** nl-to-sql, a client project, course-site (many)

**What happened:** Claude wanted proof that every limit in a gateway client and prompt builder had a test.

**What's beneath:** Hand mutation testing scales if it is a script. Boundary constants and conditions are where tests are thinnest.

**Fix:** `mutate.py file old new pkg`: check the target text exists, swap it, run `go test pkg`, print CAUGHT or SURVIVED, always restore. Run it over `maxAttempts = 2`, `40 -> 41`, `if picked[ref]` -> `if false`. One survivor led to a new test.

**Rule:** A surviving mutant is a missing test.

#### Negative controls show when a test passes for the wrong reason

**Seen in:** zen-ui, nl-to-sql, a client project, erp-port (several times)

**What happened:** Removing the disabled-row filter from a dropdown engine did not fail "typeahead skips disabled rows": the test typed "b" within the 1 s typeahead window, so the buffer was "ssb" and matched nothing at all. A read-only database check counted *any* error on a write as success, so a failed login ("role does not exist") also passed. A 404 test passed in the red step only because the route did not exist yet. A differential case "passed" because both systems refused an incomplete fixture before reaching the behaviour under test.

**What's beneath:** A negative test (expect refusal, expect nothing) is satisfied by every failure mode, including the ones you did not mean. It needs to assert *which* refusal happened.

**Fix:** Let the typeahead buffer expire (`settle(1100)`) before typing. Count only a real permission error as "cannot write"; anything else fails with "write failed for another reason". Assert a body detail a generic 404 would not have. For differential cases meant to succeed, first assert both sides returned `ok`.

**Rule:** Every negative assertion names the specific error it expects, and is run once against a broken setup to prove it fails.

#### Never copy the code under test into the test

**Seen in:** crm-saas, zen-ui (once each, high value)

**What happened:** `kanban-auto-scroll.test.mjs` began with `// Logic mirrored from use-drag-auto-scroll.ts` and re-implemented the functions it tested. An Icon test compared the rendered markup with itself.

**What's beneath:** A test of a copy tests only the copy. An expected value derived from the code under test is circular: it always matches.

**Fix:** Import the real module (Node could load the `.ts` directly with type stripping), then mutate the real hook once (`return 0;`) to see 2 tests fail. Derive expected values independently (parse the reference SVG with `DOMParser` and compare `[localName, ...sorted attributes]`, not serialised strings, since `<circle/>` serialises as `<circle></circle>`).

**Rule:** Expected values come from an independent source; tests import production code, never duplicate it.

#### A vacuous catch hides a missing feature

**Seen in:** vector-editor, collab-notes

**What happened:** A "rollback on throw" test wrapped `Y.command(...)` in `try/catch`. Without the feature, `Y.command` was undefined; the `TypeError` was caught by the same `catch`, and the "nothing changed" assertions held. A 329-command sweep was green because most commands refused for lack of a selection.

**What's beneath:** A `catch` that accepts any error turns a broken test into a passing one. A sweep that mostly hits refusal paths tests the refusal code, not the commands.

**Fix:** Assert the feature exists (`typeof Y.command === 'function'`) and that the caught error is the deliberate one. Report how many sweep cases really executed (299 of 329). Add a self-test that corrupts state on purpose (`updateElement(id, {x: NaN})`) and asserts the integrity check fires; that self-test found a real bug (non-finite numbers accepted).

**Rule:** Throw-expecting tests check the error's identity; sweeps report how many cases exercised the code.

#### Red for the right reason: fix the test's own mistakes before committing red

**Seen in:** a client project (many times), erp-port

**What happened:** Freshly written tests failed for reasons unrelated to the missing feature: a wrong fixture area, `version_conflict` instead of `stale_version`, `"system"` vs `"System"`, a guessed button label ("Sign a worker in" vs "Sign in a worker"), a guessed dialog label, a permission the spec forbids. Another red commit failed on a missing `go.sum`.

**What's beneath:** In spec-first TDD the red step is a claim: "each test fails because the behaviour is missing". A test that fails on setup or on an invented name proves nothing and will keep lying after implementation.

**Fix:** Read every failure. For any that is not "feature missing", look up the real name in code (grep `<Label for=`, the error-code constants, the shared test helpers) and fix the test. Commit red only when every failure names the missing behaviour, and list them in the commit message. A red commit that does not compile is acceptable if the message quotes the compile error.

**Rule:** "Red for the right reason" is a checked step, not an assumption.

**Working with the LLM:** LLM-written tests invent plausible labels, constants and enum values. Make "grep the name before asserting on it" a standing instruction.

#### Prove a new gate or verifier with planted failures before relying on it

**Seen in:** zen-ui, course-site, a client project, nl-to-sql (several times)

**What happened:** Rewritten release checks went green, which says nothing. A tutorial verifier (build each example, render it headless, compare page text) needed to be trusted before writer agents used it.

**What's beneath:** A check that never fails is indistinguishable from one that checks nothing. The first negative runs of the zen-ui port-queue gate found real logic bugs in the gate itself.

**Fix:** For each rule, make a temporary change that must trip it and revert with git: bump one binding's version alone (5 FAIL lines expected); add a probe export to one binding only. For the verifier, a `zz-selftest.md` with planted failures (unformatted file, wrong expected text, an unclaimed `console.warn`, a claimed TS error). Each new assertion type (hover, visit, url, back) got its own deliberately failing claim, checked, then removed.

**Rule:** A checker is trusted only after you have watched it fail for each kind of claim it makes.

#### Placeholder assertions must flip when the feature lands

**Seen in:** a client project (twice)

**What happened:** A test asserted that `clear` was refused with `422 unknown action` because the step was deferred. Once induction shipped, that assertion would have kept passing for the wrong reason.

**What's beneath:** "Not supported yet" tests encode a temporary state. They go stale silently.

**Fix:** Tag such tests with the rule ID. When the feature lands, grep for the ID and the action name and rewrite each (now: refused because the site induction is missing).

**Rule:** Every placeholder test carries a rule ID you can grep when the feature ships.

#### Deleting a test is deleting a requirement

**Seen in:** a client project, browser-tools, paint-app (several times)

**What happened:** Replacing a screen broke its old tests at typecheck. A redesign from 6 to 13 categories broke "every category has a page in every locale". A stricter eligibility rule conflicted with two older rules' tests.

**What's beneath:** Old tests encode requirements. Some are obsolete; some still hold under a new shape.

**Fix:** Before `git rm`, list the old `describe`/`it` names and map each to its new home. Rewrite tests to state the new rule ("a locale gets no hub for a category with no tools") rather than deleting them. When a precondition gets stricter, upgrade the shared fixture helper once (an `eligibleWorker` helper), then make an explicit rewrite-or-retire decision for each conflicting test.

**Rule:** Map every old assertion to a new one or a documented retirement before deleting it.

### Oracles and differential testing

#### When porting, the reference implementation is the spec: run it, don't remember it

**Seen in:** erp-port, web-framework-port, zig-regex, erp-port, paint-native (across projects)

**What happened:** erp-port runs real ERPNext in Docker as an "oracle" and a `difftest` harness creates the same document on both sides and diffs fields, totals and GL entries. web-framework-port copied ~1,000 upstream validation fixtures generated by PHP Laravel. zig-regex imported Rust `regex`'s ~1,200 TOML cases and ran every engine through one adapter (pass, fail, skip). Ambiguous semantics (fractional `add_days(30.25)`, `insert_after` field ordering) were settled by executing the reference inside its container.

**What's beneath:** Unit tests written by the porter encode the porter's understanding. The reference encodes the truth, including edge cases nobody would think of (numbers past 2^53, cron day-of-month/day-of-week union, empty regex matches in UTF-8). Hand-written expectations are guesses; even a Punycode expectation in web-framework-port was wrong until computed with Python's `encode('idna')`.

**Fix:**
```bash
docker exec erpnext-backend-1 sh -c 'cd /home/frappe/frappe-bench && ./env/bin/python -c "..."'
docker exec erpnext-backend-1 cat apps/frappe/.../file.py | diff - local/file.py   # rule out version drift
```
Then freeze the answer as a permanent golden test. Order of truth when sources conflict: reference source, then upstream tests, then docs, then memory.

**Rule:** For a port, every behaviour lands with a case checked against the running reference or its generated fixtures.

**Working with the LLM:** zig-regex's 3,507 checks passed first run because Claude read the actual Rust sources with `sed -n` before writing each module. Reading the reference prevents plausible-but-wrong reimplementations; instruct the model to do it.

#### Make the differential harness rule out environment differences

**Seen in:** erp-port, erp-port (several times)

**What happened:** Failures came in waves that were not behaviour gaps: a backend binary older than the source, leftovers in the oracle database, columns ERPNext orders nondeterministically, a MariaDB deadlock on the oracle side before any comparison.

**What's beneath:** A differential test compares two systems *and their environments*. Every difference between environments shows up as a fake "gap" unless the harness excludes it.

**Fix:** Guards that turned noise into signal: a stale-binary check (refuse to run if any source or metadata file is newer than the backend build; exit 2 with a message; an explicit `-skip-stale-check` flag whose help says results cannot be trusted); known baseline failures listed by name, not count; relaxing a case (dropping a nondeterministic column) only with a written reason; reading *which side* and *which step* failed before debugging (an oracle-side deadlock before compare carries no parity information; rerun with `-only <case>`).

**Rule:** In any oracle test, guard build freshness, track known failures by name, and never loosen a case silently.

#### Compare refusals by meaning, and remember the classifier is a decision list

**Seen in:** erp-port (several times)

**What happened:** Both systems refused with the same text and the case still failed. ERPNext's messages carry HTML links, exception class prefixes (`erpnext.exceptions.BatchExpiredError:`) and truncation. Adding an `over-limit` class did not help until it was moved into the switch the *submit* path used, ahead of a generic match.

**What's beneath:** `sameRejection` maps each message to a kind (`mandatory`, `bad-link`, `over-limit`, ...) by `strings.Contains`, and the first match wins. "Please set Shelf Life" falls into `mandatory` unless the specific kind comes first. The harness had several call sites (create-time, submit-time).

**Fix:** Add one kind per real refusal in the same change that ports the validation; order specific before generic; attach Frappe's `exc_type` to the message. When "same error, still FAIL" appears, read the comparator before adding patterns.

**Rule:** Add the refusal kind with the validation; specific patterns before generic ones.

**Working with the LLM:** Claude's first patch was a guess placed next to similar classes. Ask it to show the function that compares this phase's errors before it patches.

#### "Ours accepted, oracle refused" is a free bug report

**Seen in:** erp-port (several times)

**What happened:** A report case's Sales Order with one salesperson at 60 % was refused by ERPNext ("Total allocated percentage for sales team should be 100") and accepted by the port. Customer group nodes, missing fiscal years and minimum order quantities showed the same pattern. In the other direction, Go fixtures with 3.5 "Nos" passed only because the port lacked ERPNext's whole-number UOM rule.

**What's beneath:** The reference validated input the port never checked. Changing the fixture to valid data would hide the missing rule.

**Fix:** Port the rule first, then fix the fixture, then add oracle cases for the rule itself (valid split and refusal). When a new rule breaks old fixtures that the reference also refuses, fix the fixtures, not the rule.

**Rule:** Never resolve an oracle mismatch only by editing the fixture.

#### A passing comparison can be trivially passing: look at the compared values once

**Seen in:** erp-port (several times)

**What happened:** A Chart of Accounts balance case passed with "ours 3 | oracle 3". A Work Order case would pass if both sides had empty default warehouses.

**What's beneath:** An equality check cannot tell "both correct" from "both empty".

**Fix:** Temporarily print the rows in the comparator (back up, add a `fmt.Println`, run, restore) and check they are non-trivial (620 / 500 / 120 USD). Read the oracle's precondition through its REST API before counting the case.

**Rule:** For every new comparison, confirm once that compared values are non-empty, or assert a known non-zero value.

#### Green totals only cover the paths the cases drive

**Seen in:** erp-port

**What happened:** With more than 400 green differential cases, Stock Reconciliation had none. The port always booked the difference to Stock Adjustment; ERPNext uses the document's own Difference Account. Unnoticed until a new case was written.

**What's beneath:** An oracle can only disagree on paths a case exercises. Large green numbers create false confidence.

**Fix:** Port the rule, add cases, rerun everything (it affects every reconciliation). Track oracle coverage per DocType.

**Rule:** Treat "no case for this DocType" as unverified, however green the totals look.

#### Differential cases must script every piece of state they depend on

**Seen in:** erp-port (several times)

**What happened:** The oracle's database volume disappeared. After rebuilding from the README, 5 previously passing cases failed: they had relied on fiscal years and UOM settings someone once set by hand. Leftover pricing rules from `-keep` runs made both sides return "no price"; leftover invoices changed a daily digest's counts; submitted vouchers cannot be deleted, only cancelled.

**What's beneath:** A test that passes only on "the" environment is not a test. Shared mutable fixtures break the "both start equal" assumption that differential testing depends on.

**Fix:** Move every dependency into the case's `ensure` step or a bootstrap script. Give cases per-run names via harness placeholders (`$today`, `$now`, `$run`). Keep a cleanup script that cancels leftovers in reverse dependency order inside the oracle container, and make cleanup failures loud. Let the harness express per-side setup (`"only": "oracle"`) when the reference's chart names roots differently, while the asserted behaviour stays shared.

**Rule:** Rebuild the reference environment from scratch occasionally to flush out hand-set state.

#### When the harness cannot express a feature, write a one-off differential script and roll back

**Seen in:** erp-port

**What happened:** The bank statement importer reads uploaded files, which the harness cannot attach.

**Fix:** A Python script inside the oracle container (`frappe.init(...); frappe.connect()`) created each import log, read the detected fields, then `frappe.db.rollback()`. The same inputs went through the port's API and the JSON outputs were diffed field by field. ERPNext's own sample statements were ported by parsing its test file with `ast`.

**Rule:** Out-of-harness features still get compared against the reference, and the report says they are not in the regular suite.

#### Use an existing corpus as an invariant check for a new feature

**Seen in:** erp-port

**What happened:** A "simulate submit" preview needed to be right. Two spot checks could not show that.

**Fix:** A `-simulate` harness mode: before each real submit, simulate it and compare verdict, refusal text, GL per account, stock per warehouse and fields with what the real submit wrote. First run: 472 submits, 0 GL differences, 128 formatting mismatches (all real display flaws). A test that would skip for lack of fixtures was rejected: "a skip proves nothing".

**Rule:** If you have a large behavioural corpus, add new features as invariants across it ("preview == actual").

#### Validate against the real consumer or an independent reader, not your own parser

**Seen in:** paint-app, browser-tools, hobby-os, hobby-os-zig, collab-notes (several times)

**What happened:** A hand-written PDF writer was checked with `pdfinfo` and rendered with `pdftoppm`. A generated xkb keymap is fed to `xkbcomp` in a unit test (skipped with `error.SkipZigTest` when the tool is missing). A PNG/zlib decoder was tested with vectors from Python's `zlib.compress`, including skewed text to force dynamic Huffman blocks, plus damaged input. A Rust server and a hand-written TypeScript protobuf codec share a golden hex fixture.

**What's beneath:** A writer and a parser by the same author share the same misunderstanding. Only an independent implementation can disagree.

**Fix:** Official test vectors (AWS SigV4, RFC 8032 Ed25519), the canonical encoder for decoder tests, the real consumer tool for generated formats, and committed golden bytes for cross-language protocols.

**Rule:** Every codec or generator is checked against an implementation you did not write.

#### When rewriting a tool, diff its output byte for byte against the old binary

**Seen in:** hobby-os-zig, erp-port (payroll engine)

**What happened:** Porting `hos-sign` from Rust to Zig: both signed the same bundle, sparse image and app archive in the scratchpad, and `cmp` showed identical bytes. For a payroll engine swap, the real salary structure was frozen as a fixture with the reference engine's outputs.

**What's beneath:** Ed25519 signatures are deterministic (no random nonce), so identical inputs must give identical bytes; any difference is a format change. The old program is a complete oracle for everything nobody wrote a test for.

**Rule:** Before replacing a tool that writes files, diff its output against the old tool on the same inputs, and document intended divergences.

#### An oracle that shares caches with the code under test cannot catch cache bugs

**Seen in:** paint-app (once, high value)

**What happened:** Partial-composite tests compared the optimised frame with a full composite and passed, yet a feathered-mask bug shipped in several releases. The reference render reused the same filter and mask caches. The bug was in how a cache was built: inside a scissored partial frame, so only part of the blurred mask existed. Both sides read the same bad cache.

**What's beneath:** An oracle must be independent of the mechanism under test. For a cache, the ground truth is a fresh rebuild.

**Fix:** The reference first invalidates every cache, then renders. An export fingerprint check compares "caches as left" with "rebuilt from scratch". The product fix: never build a cache inside a partial frame.

**Rule:** When testing an optimisation, make the reference path bypass everything the optimisation could poison.

#### Incremental and cached render paths need bit-exact comparison with the slow path

**Seen in:** paint-app (several times)

**What happened:** Damage-rect redraws met their speed targets at once, but "region drag equals a full redraw" failed on hundreds of anti-aliased edge pixels (alpha 254 vs 237).

**What's beneath:** Anti-aliasing and blending depend on where and how a region is drawn: a separate small canvas, a different origin, a clip without margin, or bounds that ignore stroke width all shift edge coverage. Browsers also rasterise very small canvases differently.

**Fix:** Redraw regions on the same shared document-coordinate canvas, clip with a margin, include stroke margins in bounds. The test drags 1 and 20 shapes on 8-bit and float drawings and requires identical output. A GPU-cost regression test asserts a ratio of pixels filled (`partial < full/20`) *and* pixel identity with the optimisation on and off.

**Rule:** Equality with the full render is the invariant; a small visual tolerance hides accumulating drift.

#### Use domain identities as oracles in seed data and reports

**Seen in:** erp-port

**What happened:** A realistic seed year runs 63 named checks after seeding: trial balance, opening and closing, GST, control accounts, "assets = equity + liabilities, difference 0.00". Running statutory returns on that data found two filing bugs: registered customers reported as B2C because invoices did not copy the GSTIN, and opening invoices included in a return.

**What's beneath:** Accounting identities hold regardless of implementation. A report that does not reconcile with the ledger on a realistic year is wrong even if its unit tests pass.

**Rule:** Give realistic seed data self-checks of domain invariants and extend them with every new report.

### Attribution: is this failure mine?

#### Never call a failure "pre-existing" or "unrelated" without running it on the base commit

**Seen in:** browser-tools, vector-editor, paint-app, erp-port, zen-ui (across projects, many times)

**What happened:** A Chromium e2e run had 2 failures in the Mermaid editor, which the work did not touch; a rerun failed the same way, and a detached worktree of HEAD failed too, so they were pre-existing. A vector-editor run had 21 failures in 1,342 tests; an A/B worktree of `origin/dev` showed which were pre-existing, which were load flakes and which were regressions. A "6 rows, 0 blocks" calendar result after a migration also showed 0 on the pre-migration build: the seed wrote `startDate` while the API filtered on `startdate`.

**What's beneath:** A failure on a branch can be (a) a regression, (b) pre-existing on the base, (c) a load flake, or (d) a test that silently skips in one environment. Only running the same test on both versions, with the same environment, separates them. A worktree leaves your uncommitted work and dev server untouched; `git stash` mutates a tree other processes may share.

**Fix:**
```bash
git worktree add --detach $W origin/dev
ln -s $PWD/node_modules $W/node_modules          # untracked deps are not in the worktree
(cd $W && npx vite --port 5194 --strictPort &)    # separate port
PW_WORKERS=1 npx playwright test failing.spec.ts  # against both servers
git worktree remove --force $W && git worktree prune
```
Classify: fails on both = pre-existing; passes alone on branch = flake; fails only on branch = regression. Watch for skips: a test "passed" on dev only because dev had no `dist/` and `test.skip` fired. For dependency upgrades, revert only the changed dependency (rebuild the old submodule) and rerun.

**Rule:** "Pre-existing" needs a run on the base commit; "flaky" needs isolated repeats.

**Working with the LLM:** "Pre-existing" and "unrelated" are common LLM dodges. Demand the A/B. Claude did it well when asked, and reported pre-existing failures in the summary and `todo.md` rather than silently fixing or hiding them.

#### Alternate old and new runs in both orders under the same conditions

**Seen in:** paint-app, a client React/Go project (several times)

**What happened:** Three scripts failed twice on a release candidate. Running old and new versions alternately (new, old, old, new) showed that whichever version ran *second* failed, so the cause was environmental. In another round, pass/fail counts suggested a regression (dev 4/4, branch 2/5); measuring the actual step durations (56-59 ms vs 52-57 ms, limit 300 ms) showed none.

**What's beneath:** Time-varying conditions (load, thermal state, caches) affect whichever run happens to be exposed. Swapping the order separates the effect of the code from the effect of time. Pass/fail counts under load are weak evidence; the underlying quantity is strong evidence.

**Rule:** A/B a timing failure in interleaved, order-swapped runs and measure the real quantity before tuning any limit.

#### Isolate the trigger: bisect the failing sequence, not just the commit

**Seen in:** erp-port, vector-editor

**What happened:** A leak check timed out on a click only after visiting certain pages in order. A smoke sweep froze at "Puzzle Piece", which was fine alone.

**What's beneath:** The bug lived in state carried between steps. In erp-port, a reused Solid component kept its previous resource value while reloading, so the list for Item Group briefly used Account's metadata and sent a tree request that returned 400; reading an errored resource in JSX throws. In vector-editor, a rotated, sketch-style, empty chart produced NaN coordinates, and RoughJS's hachure fill looped on NaN bounds until the tab crashed.

**Fix:** `git stash push -- frontend/src` to split which half of the change triggers it; a scratch script that visits a configurable sequence and bisects combinations; `page.on('pageerror')`, `page.on('console')` and `page.on('crash')` to turn a vague timeout into an exception. Before claiming a guard fixes it, remove the guard and confirm the hang reproduces with the right timing.

**Rule:** When a failure depends on what ran before, reduce the sequence to a minimal one and capture page errors.

**Working with the LLM:** The leak check, a broad smoke run, caught a bug targeted checks missed. Claude told the owner plainly; reinforce that.

#### Before debugging a failure, check whether you edited its inputs during the run

**Seen in:** erp-port, erp-port, vector-editor (several times)

**What happened:** A metadata test failed because it ran after a DocType's JSON was copied but before its child tables were. An API test failed on a route added *during* the run. A vector-editor sweep produced 122 spurious "reading 'clear'" errors from Vite HMR reloads while files were edited.

**What's beneath:** `go test ./...` compiles each package when it reaches it, and some tests read files at runtime, so mid-run edits leak into a run meant to verify earlier code. A dev server with HMR reloads pages under a running test.

**Fix:** Rerun the single package on the finished tree. Edit in a separate worktree while a long suite runs on the main tree. Use the waiting time for reading, not writing.

**Rule:** Treat the source tree as frozen while a suite runs; do the final clean run on the exact commit content.

#### Separate logic bugs from data differences with a unit test

**Seen in:** erp-port (several times)

**What happened:** An auto-insert Item Price case failed: ours inserted nothing. The Go test passed; the dev site's "Standard Selling" price list had a different currency from the oracle's, so the insert path was skipped. A later "Customer not found" error was a consequence of an earlier failed create (ERPNext refuses group nodes on a customer).

**What's beneath:** The first failing step in a chain is the cause; later errors are consequences. Shared master data differs between two systems.

**Fix:** "Rather than guess, write the Go test and debug through it." Then make the case self-contained (`ensure` a dedicated price list on both sides). When a later step says "not found", read the create step's response.

**Rule:** Find the first failing step; make cases create the masters they depend on.

#### Read the comparator, the harness and the test's assumptions before changing product code

**Seen in:** erp-port, a client project, vector-editor, paint-native, paint-app (many times)

**What happened:** A notification test used Jinja syntax the port does not use. A Go fixture left `Sequence` at its zero value, which the code treats as "a transaction". A test hand-computed align/distribute positions in the wrong order (distribute sorts by axis position). A round-trip test compared mirrored corners by index. A Testing Library error ("element is non-labellable") was blamed on markup when the test acted after the dialog closed. A test fixture value 0.5001 collapses to 0.5 in half-float.

**What's beneath:** When a new test fails, the test is often wrong: a syntax convention, a zero value, a sort order, a timing assumption, a precision limit. Changing product code to satisfy a wrong test introduces a bug.

**Fix:** Copy the conventions of the nearest passing test. Dump the DOM at the failing moment. For floats, use the next representable value per format (`0.50048828125` for f16). For geometry, compare as a set of points.

**Rule:** Do not "fix" code to satisfy a test until you have checked the test's assumption.

**Working with the LLM:** Claude correctly said "the behaviour is right and my test was wrong" several times, but repeated the same expectation error; a comment in the test ("order by x is ...") stops the repeat.

#### A stale test after an intended change is not a regression, but verify the feature first

**Seen in:** paint-app, vector-editor, browser-tools (several times)

**What happened:** Old paint-app scripts failed after a format change (`heightPng` became `heightTiles`) and after a new rule (a drawing is edited in one tab at a time). Six vector-editor specs went red after panels moved to the dock. A legacy Pen test checked a raster mask, but the feature had become a true vector mask (found in `whats-new.ts`).

**What's beneath:** Tests encode an old contract. You can only tell "stale" from "regression" by reading the failing assertion and the release notes, and by checking the feature by hand.

**Fix:** After changing a shared loader or save path, rerun *all* earlier browser scripts. For each failure, read the assertion, check the changelog, probe the feature manually, then update the test to the current contract while keeping what it tested.

**Rule:** Decide "stale contract" vs "real regression" from evidence before editing either side.

#### Run the full suite before merging; targeted tests miss global golden tests

**Seen in:** erp-port, paint-native, browser-tools (several times)

**What happened:** Before a merge, Claude ran only the tests around the change. A pinned list of system-written DocTypes lived in another package and failed on `main`. A renamed panel label broke a test that found the close button by its derived label (`Close Align`), caught only by the full run at 181/182. A new global aria-label broke seven unrelated e2e specs.

**What's beneath:** Some tests are global: pinned lists, route inventories, label lookups, strict locators. Any change can touch them.

**Fix:** Fast targeted gate first, full suite before merge. Grep tests for old labels and selectors after renames.

**Rule:** Full suite before any merge to main.

**Working with the LLM:** Claude told the user plainly: "main currently has a failing test ... I missed it because I ran targeted tests before that merge." That disclosure is the behaviour to keep.

### Flakes, load and timeouts

#### "Flaky" is a hypothesis: a flake in the area you touched is guilty until a code-level argument clears it

**Seen in:** paint-app, web-framework-port, vector-editor, collab-notes, word-processor (several times)

**What happened:** A GPU-context-reset test failed once, then passed on retry, right after a change to stage-validity state. A `zig build test` run failed once and passed three reruns; the second time it happened, Claude went after it and found a real `Io.Group` cancel bug in the scheduler, not in the module being edited. In vector-editor and collab-notes, failures were dismissed as "likely a timing flake" after green reruns, without naming the test.

**What's beneath:** Retries prove nothing about a race your change may have introduced. A failure that reproduces 2 times in 10 is a real bug with a low hit rate.

**Fix:** Run the test alone several times with full output (not filtered). Audit the code path. In Zig, loop the exact `failed command:` line with varied seeds (`--seed=$RANDOM`): `zig build test` passes a random seed that changes scheduling, so a loop with the default seed may never reproduce it. Before the fix, 2 of 10 seeded runs panicked; after, 21 in a row passed. Commit the concurrency fix separately. Record the seed of any failing run.

**Rule:** Never write "flake" without naming the test, the evidence and the reason; record unexplained flakes in the handoff instead of hiding them.

#### An intermittent leak or crash in concurrent code is a race until proven otherwise

**Seen in:** web-framework-port, word-processor

**What happened:** A scheduler test sometimes reported `leaked 1 allocations`. Concurrent tasks dispatched to a queue *fake* at once; unsynchronised `ArrayList.append` calls raced, one growing the buffer while another wrote, losing an allocation. In word-processor, a double-click's first release, handled late by async code, consumed a flag meant for the second press.

**What's beneath:** Test fakes and recorders become shared state the moment the app runs anything concurrently. Async continuations of input events outlive their gesture.

**Fix:** Guard the fake's appends with a mutex; verify over eight seeded runs. For input, tag each release with a press counter and act only if no newer press has started. After fixing one interaction test, rerun the suites of neighbouring interactions.

**Rule:** Test fakes must be thread-safe; async input handlers carry a generation number.

#### A timeout is a hang guard, not a performance budget

**Seen in:** erp-port, anim-engine, vector-editor, collab-notes, browser-tools, zen-ui (across projects, many times)

**What happened:** `TestAppsInstallUninstall ... timeout error 1000ms` and a nil-pointer panic, only while a 370-case difftest hit the same Postgres. `panic: test timed out after 30m0s` in a package whose runtime grew over a session from 941 s to 1,685 s. Eight anim-engine tests failed `Test timed out in 5000ms` three releases in a row while a memory note said "machine load, wait until load < 4". A deploy step under `timeout 300` had grown to 650 s.

**What's beneath:** Fiber's `app.Test(req)` has a default 1,000 ms timeout, and the nil-pointer panic was a *consequence* of the nil response. `go test -timeout` applies to the whole package binary; the test named in the panic is only what was running when the alarm fired. Vitest's default `testTimeout` is 5 s, and render-heavy tests had grown to about 5 s on a quiet machine: same tests, same timeout, every run, which is deterministic slowness, not load. Tests inserting into a never-cleaned test database get slower every run.

**Fix:** Classify first (`grep -c "Test timed out" log` vs assertion failures). Rerun the package alone with a longer limit to prove "slow, not hung" (check the panic dump's running-tests list). Then give heavy tests real limits (`app.Test(req, -1)`, `testTimeout: 60_000`) with a comment stating the measured duration. Tee every gating run to a log; for a disappearing failure, `bun test -t name --rerun-each 10`. Recreate the test DB periodically and track per-package durations.

**Rule:** Raise a timeout only after proving the code passes given more time, and record the measured duration next to the new limit.

**Working with the LLM:** Claude followed a stale memory note for two releases until the user pasted the failure. Memory notes are hypotheses; re-check them when their advice stops working.

#### A test that times out only in the full run may be quadratic; fix the algorithm, keep the assertion

**Seen in:** browser-tools, a client project (576 checkboxes)

**What happened:** "Hub lists exactly the tools in the category" passed alone and took 6.4 s in the full suite: 13 hubs × 443 tools, each a substring search of HTML. A permissions-matrix screen test timed out because it rendered 48 × 12 = 576 interactive checkboxes at once.

**What's beneath:** Test cost grows with data. A slow render in jsdom is also a real-browser performance signal.

**Fix:** Collect hrefs once into a `Set` and compare sets: 1,760 ms to 82 ms, same check. Put the matrix in tabs so one group renders: 7 s to under 1 s.

**Rule:** A test that outgrows its timeout is a performance bug report, for the test or for the product.

#### Budget-style checks (memory, timing, perf) give false failures next to a heavy job

**Seen in:** erp-port, erp-port, paint-app, hobby-os, a client Go project (recurring)

**What happened:** A browser leak check failed ("grows with visits: +1143 objects") while the full Go suite ran on the same machine; the starved backend failed a request and the page held its error state. A QEMU pixel check reported 200 changed pixels at load average 11. A Postgres container crashed into recovery mode under parallel test databases.

**What's beneath:** Contention slows GC, delays frames and starves servers. Heap growth and timing then look like leaks and regressions.

**Fix:** Sequence budget checks after heavy suites, never in parallel. A failure under contention earns one isolated rerun; a failure alone is real. Check `uptime` and `ps --sort=-pcpu` when everything is 2x slower.

**Rule:** Run memory and timing gates on a quiet machine; never loosen a threshold to hide contention.

#### Make performance tests count work, not milliseconds

**Seen in:** paint-app (several times), zig-regex

**What happened:** A "5.5× less fill, need 20×" check and a "longest task 216 ms > 90" check failed whenever another project loaded the machine. A profiler table was dominated by `getError` and `readPixels`, hiding the caller.

**What's beneath:** Under load the browser coalesces frames, so per-frame ratios shift. `gl.getError` and `readPixels` force a CPU/GPU sync and absorb the wait for all queued GPU work, so their self-time means "the GPU is behind", not "this call is slow". Part of the 20× expectation was also simply wrong.

**Fix:** Wrap `WebGL2RenderingContext.prototype.drawArrays/readPixels` in the page to count pixels filled per *operation* (`docs/composite`, not `docs/frame`). Use in-run baselines (limit = max(fixed, 2× painting-alone in the same run)). Reproduce load flakes deterministically with CDP CPU throttling:
```js
const cdp = await page.context().newCDPSession(page);
await cdp.send('Emulation.setCPUThrottlingRate', { rate: 6 });
```
For benchmarks, build both binaries and run them alternately with best-of-N; keep the simpler code if there is no clear win.

**Rule:** Assert on work done per operation (pixels, draws, bytes), not on wall time.

#### Remove time-derived behaviour from synthetic input

**Seen in:** paint-app

**What happened:** A visual test failed 3 of 4 runs even on shipped code. The flat-paint *control* strokes varied: the test fired a stroke's pointer events microseconds apart, a mouse has no pressure so the app synthesised it from speed (which depended on load), the stabiliser's catch-up was time-based, and the cursor ring sat inside the measurement box.

**What's beneath:** When the control is random, the comparison is meaningless. Synthetic input that triggers time-based behaviour makes pixels a function of machine load.

**Fix:** Send strokes as a pen with fixed pressure, turn off smoothing and the stabiliser after every preset change, move the cursor away before measuring. Eight back-to-back runs gave identical numbers; the full suite passed 18/18.

**Rule:** Verify determinism with N identical runs; look at the failing screenshots before theorising.

**Working with the LLM:** Claude first accepted "flaky under load". Only the user's push ("fix the flaky test") led to the root cause. Push for the cause the first time.

#### A retry that passes is evidence to explain, not a pass

**Seen in:** paint-app, browser-tools, erp-port (several times)

**What happened:** The first script of a browser suite failed with "Execution context was destroyed" or a 60 s selector timeout and passed on retry, in different scripts on different days. Nine isolation probes could not reproduce it; the honest write-up said "root cause not found" and listed what was ruled out.

**What's beneath:** A retry hides the first failure's message. If the failure is near your change, the retry may be masking a real race.

**Fix:** Read the first failure. If it is a navigation or infrastructure error in an unrelated area, ship with a note ("two scripts needed a retry; neither concerned saving"). Confirm the retry passed with the full check count. When nothing is found, say "unconfirmed" and add a workaround (warm-up, logging the dev server's output during each script) rather than raising timeouts.

**Rule:** Never ship a gate result you cannot explain; report every retry in the summary.

#### Failures that appear once, differ per browser, and are new: prove the load signature

**Seen in:** browser-tools, erp-port (several times)

**What happened:** A four-browser run gave 996 passed and 3 failed, each in a different test and browser. After a dependency bump, an accounting e2e failed once.

**Fix:** Rerun each failure alone with `--repeat-each=3` (all 9 passed). For e2e on shared data, keep the run's data on failure and print the cleanup command, clean up, rerun twice with screenshots. Record the result in `todo.md`. A deterministic regression fails on every repeat.

**Rule:** Isolated repeats separate races from regressions; record the outcome either way.

#### Infrastructure failures look like test failures: read server logs and check the disk first

**Seen in:** web-framework-port, a client Go project, erp-port, paint-app (several times)

**What happened:** A whole suite failed in unrelated places (schema dump, large mail attachments, storage writes); the disk had 624 KB free because the Zig cache had grown to 48 GB. Mid-suite `FATAL: the database system is in recovery mode` twice; the second time Claude dug in ("this time I'll find out why rather than rerun") and found the disk 99 % full. Go tests failed with `could not import html/template (open ~/.cache/go-build/...: no such file)` because a concurrent `go run` touched the shared build cache.

**What's beneath:** When a Postgres backend process dies, the postmaster kills every session to protect shared memory, and tests see `unexpected EOF`. Failures spread across unrelated I/O paths point to the environment, not the code.

**Fix:** `df -h`, `docker compose logs postgres | grep -E 'FATAL|PANIC|terminated|out of memory|No space'`, `free`. Clear a build cache as a whole unit (deleting Zig's outputs while leaving manifests in `h/` broke the next build). Give side work its own `GOCACHE`. Ask before deleting anything to free space.

**Rule:** When a test fails on a connection or many unrelated I/O paths, read the server log and `df -h` before touching code; dig to the cause the second time.

#### Crash-looping containers on the host can break browser tests

**Seen in:** paint-app (several times)

**What happened:** About 12 browser scripts timed out on the first editor load and passed on retry; it got worse during the day and both old and new versions failed. It had been called "machine load" for a long time.

**What's beneath:** An unrelated Docker Compose stack was crash-looping (about 500 restarts per container). Each restart added and removed a veth interface. Chromium treats that as a network change and cancels in-flight requests (`net::ERR_NETWORK_CHANGED`). Vite dev mode loads hundreds of separate modules, so a cancellation during load was likely, followed by reloads from the app's chunk-failure handler and Vite's HMR reconnect.

**Fix:** A cold-load probe recording in-flight and failed requests during a hang; `ip monitor link` showed the churn; `docker ps --filter status=restarting` found the culprit; `docker compose -p <name> stop`. Harden the suite: run Vite with `server: { hmr: false, ws: false }` under the test runner (in Vite 6, `hmr: false` alone still connected) and warn at start-up about restarting containers.

**Rule:** When timeouts persist, capture failed requests during a hang before blaming load; check host-level noise.

**Working with the LLM:** Investigate the first time, not the tenth. The user's question "how to fix the slow load?" was what triggered measurement.

### Time and clocks

#### Inject a clock for domain time; measure waits and timeouts on a real monotonic clock

**Seen in:** web-framework-port, a C# RPA orchestrator, a client Go project (several times)

**What happened:** A cache lock's `block(timeout)` measured its wait on the app clock, which tests freeze, so a contended lock could loop forever. An orchestrator's long-poll endpoint computed its deadline from an injected fake `TimeProvider`; the fake never advanced, so the request hung until the HTTP client gave up after 90 s.

**What's beneath:** Domain time (TTLs, expiry, schedules, timestamps) should be controllable by tests. Elapsed time (how long have I waited, a connection deadline) is a property of the real world. Mixing them lets a frozen test clock freeze I/O.

**Fix:** Keep TTL expiry and cron on the injectable clock so `travel()` works; measure lock waits, sleeps and poll deadlines with a monotonic clock (`Stopwatch`, `Clock.awake`). In Go, inject `now func() time.Time` and expose sweeps as plain functions (`Sweep(ctx, pool, now)`) that tests call directly.

**Rule:** Ask of every time read: "domain time or elapsed time?" Only domain time goes through the fake clock.

#### A fake clock cannot move an external server's clock

**Seen in:** web-framework-port

**What happened:** Shared store-contract tests check expiry with `travel()`. Redis expires keys on its own clock, so time travel in the app expires nothing.

**Fix:** Port upstream's Redis-specific contract, which reads `PTTL` after writes. Run live tests against a disposable DB index and skip cleanly when the URL is unset.

**Rule:** For backends that own expiry (Redis, DB `NOW()`, S3 lifecycle), assert on the TTL the backend reports.

#### Client-side timeouts do not stop server-side work

**Seen in:** nl-to-sql

**What happened:** "Timeout cancels the query on the server" failed on MySQL (no error came back) and SQL Server (the slow-query fixture overflowed instead of running long). Leftover queries from failed runs kept running.

**Fix:** A per-dialect slow-query fixture, MySQL's `MAX_EXECUTION_TIME` hint, tagging test queries (`ttd-slow-query`), and asserting in `information_schema.PROCESSLIST` that the query is gone (`KILL QUERY` leftovers).

**Rule:** Assert cancellation in the database itself; tag test queries so you can find them.

#### Make time-dependent output deterministic with an override, and test the real clock separately

**Seen in:** hobby-os, paint-app, course-videos

**What happened:** A panel clock would make README screenshots differ on every run. A tutorial's recorded test output included timing lines that change every run.

**Fix:** A `hos.clock=<epoch>` boot parameter for screenshot runs, while the disk test boots with the real clock and checks it matches `date -u`. Date conversion test instants were cross-checked against Python's `calendar`. Strip timings from recorded output (`--test-reporter=tap`).

**Rule:** Every time source a UI or recording shows needs a test override; test "is it correct now" in a separate check.

#### Test date code under several time zones, including ones that change clocks at midnight

**Seen in:** zen-ui, browser-tools (several times)

**What happened:** Calendar tests passed locally and failed under `TZ=Asia/Beirut`: "a clock-change day still runs midnight to midnight got 01:00 want 00:00". An EXIF "Taken" time shifted by the machine's offset. `Date.UTC(50, 0, 1)` produced 1950. A date-only calendar item stretched when moved by hours.

**What's beneath:** Some zones (Beirut, Santiago, Lord_Howe) move clocks *at* midnight, so local midnight does not exist that day; adding `24*3600*1000` per day breaks on 23- and 25-hour days. EXIF DateTimeOriginal has no zone, so round-tripping it through `toISOString()` converts local to UTC. `Date.UTC` maps years 0-99 to 1900+y. `Intl` leading-zero output depends on the ICU build.

**Fix:**
```bash
for z in "" Europe/London America/Santiago Asia/Beirut Australia/Lord_Howe; do TZ=$z bun run check:event-calendar; done
```
Compute days with calendar fields (`new Date(y, m, d + n)`). Build early years with `Date.UTC(2000, m, d)` then `setUTCFullYear(y)`. Assert the contract (`/^0?9:00$/`), not an exact locale string.

**Rule:** Any date code runs its tests under 4-5 TZ values, including a midnight-transition zone; fixed fixture dates must be explicit or relative to the transaction date.

#### Fixed fixture dates rot

**Seen in:** erp-port

**What happened:** One of 256 oracle cases started failing: a fixed `schedule_date` of 2026-11-10 was now before "today", which the transaction date defaulted to.

**Rule:** In fixtures, set every date explicitly or relative to the transaction date; never mix fixed dates with a defaulted "today".

### Test isolation and shared state

#### Every global a test configures needs a reset; better, move the state onto an instance

**Seen in:** web-framework-port, course-videos Go API, vector-editor, zen-ui (several times)

**What happened:** `withPasswordRule` stored app-wide defaults in a module global, so one test's configuration leaked into later ones. Package-level rate-limiter buckets carried used-up tokens between test servers. In Bun, a test stubbed `globalThis.acquireVsCodeApi` and later files thought they ran inside VS Code; a detector also cached the API object. In Vitest browser mode, the real mouse stayed where the previous spec file left it, so a button rendered under it opened the wrong tooltip.

**What's beneath:** `bun test` loads every file into one process and global scope. A real-browser test runner keeps real input state (pointer, focus) between files. Anything stateful at module level is shared by every test.

**Fix:** Put limiters, caches and stores on the app struct built per test server. Reset each `configure`/`with*` global in teardown, and add a test that checks the default after an app is gone. Restore every stubbed global in `afterAll`; make detectors read only the live global. Move the pointer to a neutral corner in `beforeEach`.

**Rule:** "Passes alone, fails in the suite" points to shared state; list it before reading the test logic.

#### A shared, persistent test database needs unique names and tests that assert only what they own

**Seen in:** erp-port (many times), code-agent

**What happened:** `duplicate key value violates unique constraint "tabAccount_pkey"` from fixed names. A Ledger Merge test collided with its own earlier run (the record name came from inputs and the test clock is fixed). A unique id truncated with `uniq("OC")[:6]` kept only the constant prefix, collided, skipped a sub-check, and still reported success. A permissions test broke when another app's patch added rows. A fiscal-year helper found a stale calendar-year record from a previous run first. `#[sqlx::test]` gives one database per test *function*, so a helper called twice collided.

**What's beneath:** Document names are primary keys. Lookup-or-create helpers return whatever already exists. The varying part of a time-based unique id is at the end. A shared DB accumulates state from every run and every app.

**Fix:** `uniq("Scorecard Rejects")` for every created master; keep the high-entropy end when truncating (`"OC" + u[len(u)-5:]`); assert relative changes made by the test, not absolute global state; when a helper changes shape, delete the old shape from the test DB; one DB-backed scenario per test function.

**Rule:** In a shared test database, every created record gets a per-run unique name, and new tests are run twice in a row.

**Working with the LLM:** Claude wrote fixed names first and fixed them after the failure. A CLAUDE.md rule ("always uniq() test masters") avoids the round trip.

#### Run new tests twice: the second run catches state the first one left behind

**Seen in:** erp-port (several times)

**What happened:** An Inventory Dimension test passed on its first run and failed on the second: creating the dimension applies its custom fields, but on the second run it already existed, creation was skipped, and a fresh test service loaded only shipped metadata. A reset helper restored "empty" Single fields with `if v == nil { v = 0 }`, writing the string "0" into a Link field, which then stamped "company 0" onto new documents in later tests.

**What's beneath:** The real server replays stored customizations at boot (`RecustomizeAll()`); a test that builds its own service must replay that boot step. Nil, empty string and 0 mean different things to typed fields.

**Fix:** Call the boot step in test setup. Restore by field type (Link to NULL, number to 0). Repair polluted rows. Run the test twice.

**Rule:** Test setup replays every boot step the server runs; "run twice" is standard for tests that create schema or settings.

#### Know which processes share a container before restarting it

**Seen in:** erp-port (several times)

**What happened:** Test runs failed or hung after `./dev-stop.sh && ./dev-start.sh` mid-run: the test database lives in the same Postgres container as the dev database.

**Rule:** Never restart shared infrastructure while a suite runs; batch all edits (including version bumps) before one restart, then leave the stack alone.

#### Tests must not write to tracked files; account for every dirty file before committing

**Seen in:** paint-app, vector-editor (several times)

**What happened:** After a suite, `git status` showed a committed screenshot and `data/*.json` fixtures modified, though nobody had edited them.

**Fix:** Grep the tests for the writer, `git checkout -- data/`, stage explicit paths, compare `git status` with the session-start snapshot. Point test output at scratch or ignored paths. Gitignore tool output folders (`.playwright-mcp/`, `.vitest` failure screenshots, which once slipped into a commit).

**Rule:** Run `git status` after test runs and before every commit.

#### Shared machine caches are shared state too

**Seen in:** paint-app, crm-saas, zen-ui, vector-editor, tutorial-channel (several times)

**What happened:** "Executable doesn't exist at ~/.cache/ms-playwright/chromium_headless_shell-1223" a few hours after a green run. Another project had installed a newer Playwright and garbage-collected the build this repo needed. A cleanup had deleted the whole cache while an overnight render queue depended on it. A second Vite server shared `node_modules/.vite` with the suite and broke its retry.

**What's beneath:** Each Playwright version pins one browser build. `~/.cache/ms-playwright` is per user, and Playwright keeps a `.links` registry of projects using each build; an install in any project deletes builds no registered project references. Headless runs use `chromium_headless_shell-<rev>`; headed runs need the full `chromium-<rev>`.

**Fix:** `npx playwright install chromium-headless-shell` (or `node node_modules/playwright/cli.js install ...`) from *this* repo, which also registers it. Or point at system Chrome: `chromium.launch({ executablePath: '/opt/google/chrome/chrome' })`. Consider a per-project `PLAYWRIGHT_BROWSERS_PATH`. Never delete a tool's runtime caches while jobs depend on them.

**Rule:** "Executable doesn't exist" after it worked earlier means cache churn, not a code regression.

### Fixtures and test data

#### Fixtures must contain the real-world data that new rules assume

**Seen in:** erp-port (several times)

**What happened:** Adding ERPNext's fiscal-year check to Sales Orders broke 39 Go tests. Porting Warehouse Type broke ten unrelated tests ("Warehouse Type Transit does not exist"). A fresh database lacked the Country "India" that shipped statutory rates link to. Settings validations broke tests that freely toggled features.

**What's beneath:** The new rule was right; the fixtures were incomplete. Loading a DocType activates link validation for it, so its standard install records must exist. Validations encode invariants, and test teardown must respect them or bypass them explicitly.

**Fix:** A seed flag that creates fiscal years 2010-2049 for the test DB; copy the reference installer's standard records (`grep "Warehouse Type" install_fixtures.py`); loaders ensure their link targets exist; run seeds against an empty DB. When many unrelated tests fail after a new rule, ask "what real-world data does this rule assume exists?"

**Rule:** Fix prerequisites once at the source (seed, installer), never by weakening the rule or patching each test.

#### Fixtures should create or look up what they need, never assume site configuration

**Seen in:** erp-port (several times)

**What happened:** A test assumed fiscal year "2026"; the seed company is Indian with an April-March year. An oracle case used an expense account that existed only on the oracle's chart. Saving a Company already created a "Main" cost centre, so the fixture's insert hit a duplicate key. A test helper applied only field mapping and skipped the controller's post-mapping step the API runs.

**Fix:** `fiscalYearOf(svc, date, company)`; create the fixture's own account under a shared parent; reuse what parent hooks create; call the same entry point the API uses (`RunAfterMap`).

**Rule:** Test helpers follow the production creation path and create their own dependencies with per-run names.

#### Create demo and test data through the application, not raw SQL or guessed values

**Seen in:** a client Go/Solid project, crm-saas (several times)

**What happened:** Smoke tickets inserted with SQL had no activation transition, so the board showed "overdue since 01 Jan 06:30" from a zero timestamp. A seed wrote `{"name": n}` while a custom `UnmarshalBSON` read only the legacy `title`, so project cards had empty titles and zero-width links nobody could click. An API call failed with `422 id_type is not an accepted document` because the enum value was guessed.

**What's beneath:** Direct inserts skip the invariants the code relies on. A decoder that normalises legacy fields defines the real schema, not the seed author's memory.

**Fix:** Drive data through the API or the real UI (which tests the screen at the same time), read enum constants and response shapes from code, and seed through the same domain types. When a UI element "can't be clicked", check whether it rendered with empty content. A zero time in UI text is a red flag for missing data.

**Rule:** Seed through the application's own operations.

#### Constructor defaults are hidden fixture content

**Seen in:** paint-native, erp-port (several times)

**What happened:** Four new Rust format tests failed: `Document::new` always adds "Layer 1"; the default depth was 16-bit so colour tiles were floats, not PNGs; a deep-nesting fixture hit serde_json's own 128-level recursion limit before the app's limit; a tile key mapped off the canvas. A save test compared byte lengths that differed by manifest timestamps.

**Fix:** Clear the root in fixtures, pass the depth explicitly, compute tile coordinates from the key packing, compare chunks instead of whole-file lengths, read counts at runtime instead of hard-coding them.

**Rule:** Tests state their own preconditions and assert the property, not an incidental number.

#### Make expensive security primitives cheap in tests

**Seen in:** a client Go project, web-framework-port

**What happened:** Auth tests failed with `503 timeout` and `context deadline exceeded`; the suite took over 2 minutes. A ported "rehash on login" test failed because the test app used 12 bcrypt rounds while upstream's test harness uses 4.

**What's beneath:** bcrypt is deliberately slow; dozens of parallel tests hashing at cost 12 starve the CPU and per-request deadlines expire. The timeouts were a symptom, not a logic bug.

**Fix:** An injectable `hashCost`; tests use `bcrypt.MinCost`. Suite: 13 s, passing under `-race`. When a ported test fails, compare harness defaults (rounds, debug mode, clock, env) with upstream's before touching production code.

**Rule:** Any deliberately expensive primitive (bcrypt, argon2, scrypt, PBKDF2) gets an injectable cost.

#### Boundary tests come in pairs built from the named constant

**Seen in:** a client Go project

**What happened:** A "too long" code test expected 422 and got 201: the hand-typed string was exactly 40 characters, which the spec allows.

**Fix:** `strings.Repeat("a", max)` accepted and `strings.Repeat("a", max+1)` refused.

**Rule:** Derive boundary inputs from the constant; never hand-type long literals.

**Working with the LLM:** Model-typed long literals are error-prone; ask for generated lengths.

#### Assert the property, not the incidental error text or representation

**Seen in:** a client Go project, erp-port, paint-native, a client Solid project

**What happened:** "TRUNCATE signatures fails with append-only" broke when new foreign keys made Postgres refuse earlier with a different error. An invoice test compared an in-memory object with one read back from Postgres and failed on representation. A class-based style test compared every class from an unmerged variant string, but the component runs a tailwind-merge step that drops conflicts. An ingested refusal could happen at insert or at submit depending on extensions that still run under `ignore_validation`.

**Fix:** Assert "TRUNCATE is refused"; reload both sides through the store before comparing; assert the few classes that carry meaning; accept the refusal at any lifecycle step unless the step matters.

**Rule:** Assert the security or business property, and normalise both sides through the same path.

### Readiness and the system under test

#### Readiness means the real API answers on the new build

**Seen in:** erp-port, site-rebuild (across projects, every restart)

**What happened:** `the database system is starting up (SQLSTATE 57P03)` right after `docker compose up -d`. A backend logged `database unavailable ... running without persistence` and kept listening, so `/health` returned 200 while every resource route returned 404. A leftover process from the old build answered `/health`, so tests ran against stale code. A leftover mock kept its port, so an "API is down" test still got answers. Claude sent SIGQUIT to a server that was simply syncing 493 table schemas for 47 s.

**What's beneath:** `compose up -d` returns when the container starts, not when Postgres finishes recovery. A "degrade gracefully" backend turns a hard failure into an invisible partial outage. `/health` proves only that *some* process on the port is alive. Pidfiles are notes; the kernel's socket table is the truth. SIGQUIT dumps goroutines *and exits*.

**Fix:**
```bash
docker compose up -d --wait
for i in $(seq 1 60); do
  c=$(curl -s -o /dev/null -w '%{http_code}' localhost:9080/api/resource/Accounts%20Settings/Accounts%20Settings)
  [ "$c" = 200 ] && break; sleep 2
done
ss -ltnp | grep ':8202 '    # who really owns the port
```
Make the harness refuse a server older than the newest source file. Size waits from measured startup; check `ps -o etime,pcpu` before calling a process hung.

**Rule:** Gate on a real query through the database on the new binary, never on `/health`, a pidfile or a script's exit code.

**Working with the LLM:** Claude wrote `suite-running-pitfalls.md` to memory after restarting the stack just as a suite started; memory notes like this stopped repeats.

#### Always rebuild and reload before re-testing; stale artifacts make fixes look broken

**Seen in:** browser-tools, presentations demos, paint-app (several times)

**What happened:** A preview server served a stale build twice, so fixes looked like they had failed. Screenshots after `page.goto('.../Deck.html#2.5')` did not show the rebuilt deck. In paint-app, a first run of a fix "still failed" because the dev server was stale.

**What's beneath:** A URL that differs only in the fragment is same-document navigation: the browser fires `hashchange` but does not refetch or re-run scripts.

**Fix:** Rebuild after every fix; `page.goto(url); page.reload()` or a cache-busting query (`Deck.html?r=3#4.2`). Check what the server is serving before interpreting results.

**Rule:** Every rebuild gets a full reload; never trust screenshots taken after a hash-only navigation.

**Working with the LLM:** Claude caught it ("Those last shots came from the stale page") before reporting. A less careful run would report fixes verified from old pixels.

#### Make sure the probe hit its target before trusting its status

**Seen in:** course-videos, erp-port, browser-tools (several times)

**What happened:** A CSRF probe returned 200/200 because the endpoint variable was empty and the SPA catch-all answered. Most e2e steps failed because `form button[type=submit]` matched the top-bar Log out form first. A report screenshot showed empty filters because the page ignores URL query parameters. A list API returned exactly 20 rows for two different tables: the port reads `limit`, not Frappe's `limit_page_length`, so the default page came back. Post-deploy checks used guessed slugs and a `/tools/` prefix the site does not use.

**What's beneath:** An unknown query parameter is usually ignored, not rejected. Unscoped selectors match the first element in document order, often in layout chrome. A suspiciously round count equal to a page size is a pagination artifact.

**Fix:** Echo the resolved URL before probing and check the response body, not only the status. Scope selectors (`main form button[type=submit]`). Drive inputs as a user would. Derive check URLs from the registry or route table. After a deploy, wait for edge propagation and check every new route, not a sample.

**Rule:** A test that passes or fails for a reason you did not intend is worse than no test; echo inputs and check bodies.

#### An empty result is a claim to test

**Seen in:** erp-port

**What happened:** Two new reports returned `[]` for customers on the dev books.

**Fix:** Vary one input: with `party_type=Supplier` the report returned rows (32 days overdue, interest 2,448.39), so the code path works. Then query the underlying report to confirm no customer invoice is actually overdue.

**Rule:** Find a slice of the data where rows must appear before accepting "no rows".

#### Know the normal magnitude of a metric; an absurd pass is a failed run

**Seen in:** erp-port (several times)

**What happened:** A frontend leak check "passed" with 0.82 MB and 23 DOM nodes. A normal run shows about 38 MB and 23,500 nodes. The pages had never rendered.

**Fix:** Treat implausible baselines as invalid: curl the frontend, read its log, rerun. Record the expected magnitude in a memory note.

**Rule:** A check that cannot fail when the system is broken is not evidence; sanity-check its numbers.

**Working with the LLM:** Claude flagged it because a memory note described the failure mode. Without it, a "PASS" line would have been reported.

### Browser testing with Playwright

#### Wait for the state the next step needs, never for a fixed time

**Seen in:** paint-app, hobby-os, a client project, collab-notes, RPA review (many times)

**What happened:** A save-and-reopen test navigated after a fixed wait and sometimes the autosave had not finished. A test slept 1.5 s after reload and then branched on what it saw; on a slow server the editor needed longer, so it took the wrong branch. A post-login wait looked for "Work ticket", which the sign-in page also shows. A VM test stopped polling when the marker prefix appeared, before the value after `=` was written; `time.sleep(1.0)` raced a shell prompt; an "at prompt" check also matched the instant between output and the next prompt.

**What's beneath:** A wait condition must be false before the transition and true after it, and must observe the exact, complete state the next step depends on. A sleep encodes a guess about machine speed.

**Fix:** Wait for `saveStatus === 'saved'`; `Promise.race` of the two possible outcomes; `waitFor({ state: 'detached' })` on the login form; wait for the whole newline-terminated serial line; poll screenshots for the cursor right after the prompt text.

**Rule:** Every `sleep` in an end-to-end test is a future flake.

#### Never use `networkidle` on apps with live connections or dev servers

**Seen in:** course-videos, browser-tools (several times)

**What happened:** Step runners failed from the "live updates" step on with `waitForLoadState: Timeout 30000ms`. A 264-page sweep on the Vite dev server ran silent for a long time.

**What's beneath:** `networkidle` waits for 500 ms with no connections. SSE streams, WebSockets, HMR and analytics beacons never go quiet.

**Fix:** `waitUntil: 'load'` plus `waitForSelector` on the expected state. Print progress per page so silence means hung.

**Rule:** Wait on DOM state, not network quiet.

#### Keep `page.evaluate` short, and observe-and-act atomically when racing app timers

**Seen in:** paint-app, zen-ui (several times)

**What happened:** "Execution context was destroyed, most likely because of a navigation" on a cold Vite server: Vite discovered new dependencies, re-optimised and reloaded the page under a running `evaluate` that awaited a timer. In zen-ui, "Alt+Right while busy proposes nothing" failed intermittently: a simulated 700 ms save could finish between reading `aria-busy` and sending the key.

**What's beneath:** Each Playwright call is a separate round trip; the page keeps running between them. An `await` inside `evaluate` gives the page a window to reload. JavaScript inside one synchronous `evaluate` is not interleaved with timers.

**Fix:** Warm the dev server before the suite (open the editor once, ideally including a save); reproduce cold starts with `rm -rf node_modules/.vite` and a fresh port; log `framenavigated` and navigation requests to prove a reload. Read the state and dispatch the `KeyboardEvent` in one synchronous `evaluate`, and assert on the recorded "busy at press" value (34/34, three times).

**Rule:** No awaits on timers inside `evaluate`; for "X while Y is in progress", observe and act in one browser-side step.

#### Locators match substrings by default; use `exact: true` and roles

**Seen in:** paint-app, browser-tools, a client project, collab-notes, RPA tool, zen-ui (many times)

**What happened:** `getByRole('button', { name: 'Edit' })` matched "Edit" and "Edit points". A new star button labelled "Star Add text and arrows to a video" made `getByLabel('Arrow')` ambiguous and broke seven unrelated specs. `getByLabel('New password')` matched "Repeat new password". `role=cell[name="Ada"][exact=true]` failed with `Unknown attribute "exact"`. `getByRole('button', { name: 'Create account' })` timed out because the element was `<button role="tab">`. Vanilla menus pre-render as `hidden`, so `waitForSelector('[role="menu"]')` took the hidden first match.

**What's beneath:** `getByLabel`, `getByText` and `getByRole({name})` are case-insensitive substring matches; strict mode refuses to act on more than one match. Role locators use the *computed* ARIA role, not the tag. The CSS-like `role=` engine has no `exact` attribute; exactness is an option of `getByRole`.

**Fix:** `getByRole('cell', { name: 'Ada', exact: true })`; scope to containers (`page.getByRole('dialog').getByLabel(...)`); check `getAttribute('role')` when visible text is not found; `'[role="menu"]:visible'`; give reusable components a test-id prefix prop. When adding a component to a shared frame, run the full e2e suite.

**Rule:** Default to role plus exact name; scope inside dialogs.

#### Treat "element intercepts pointer events" as a UI bug report

**Seen in:** paint-app, word-processor, zen-ui (several times)

**What happened:** `locator.click: Timeout 30000ms` with "<div class="float-resize"> intercepts pointer events": a floating panel's resize handle sat over the Done button in a lower stacking context, so real users could not click it either. A press near a thumbnail hit the tab bar because focusing a button scrolled an overflowing panel. A synthetic right-click was dispatched at a point inside an already-open menu.

**What's beneath:** Playwright's actionability check mirrors a real user's click. Synthetic `dispatchEvent` bypasses hit-testing and can test interactions no user could perform.

**Fix:** `document.elementFromPoint(cx, cy)` at the element's centre to see what is on top; fix the stacking context or overflow. Do not use `force: true` to "fix" the test (except for a known headless quirk that sibling tests already document). Place synthetic events where a user could physically click.

**Rule:** Ask the browser what is under the pointer before changing selectors or app code.

#### On a failure, take a screenshot and read the page before blaming the app or the selector

**Seen in:** erp-port, paint-app, browser-tools, nl-to-sql, collab-notes (many times)

**What happened:** A new-company e2e failed on `getByRole('button', { name: /^Next/ })`; the screenshot showed a fine page with a "Continue" button. A tap on a glyph hit a floating panel. A selector timeout on breadcrumbs: dumping `main`'s innerText showed the trail was there and the selector was wrong. A zen-ui Select was a button, not a combobox, visible only in `ariaSnapshot()`.

**Fix:** Save a screenshot per failing step and read the PNG. Dump `innerText`, `ariaSnapshot()` and the call log. Navigate by real links instead of guessed URLs; take audit page lists from the route table (at phone width the menu links are collapsed). Prefer locating by visible text or headings.

**Rule:** First test the check (selector, URL, expectation), then the feature.

#### Capture page errors and console output in every browser check

**Seen in:** erp-port, vector-editor, a client project (several times)

**What happened:** Type check clean, but the browser logged "Cannot access 'columns' before initialization": a `createMemo` declared above the `const` it read runs immediately, inside the temporal dead zone, which TypeScript does not flag. An app "never came up" because a duplicate import binding is an ES module SyntaxError and the whole module graph failed. Every smoke test logged a favicon 404, drowning real errors. Browser actions failed silently; the console log showed 401s because a backend gate had wiped the seeded admin.

**What's beneath:** An ESM graph is all-or-nothing. Console noise makes "0 console errors" useless as a criterion.

**Fix:** `page.on('pageerror')` and `page.on('console')` in every script; `tail` the dev-server log when the app does not boot; `<link rel="icon" href="data:," />` to silence the favicon request; filter known environment artefacts (a font CORS error on localhost, headless clipboard permission errors). Reseed right after any gate that resets the DB.

**Rule:** Every UI change gets a real render with page-error capture.

#### Read what the component really renders: virtualized editors, hidden inputs, module identity

**Seen in:** RPA tool, erp-port, vector-editor, a client Solid project

**What happened:** A check on `.cm-content`'s `innerText` could not find a line near the end of a long document. zen-ui checkboxes hide the real input, so clicks must target the styled control. Tests that did `await import('/src/store/app-store.ts')` toggled a signal in a second copy of the store that nobody renders. The event a number field commits on was unclear.

**What's beneath:** CodeMirror 6 renders only lines near the viewport; the DOM is a window onto the document. Vite keys modules by full URL (including version query parameters), so a test import by path can fork a singleton.

**Fix:** Read `view.state.doc.toString()`; expose a supported automation API on `window` (`Vector-editor.openExportDialog()`); grep the component library's built `dist` for its handlers before writing the test.

**Rule:** Assert against the model, not a virtualized DOM; never import app internals by path in e2e tests.

#### Control focus explicitly in keyboard tests

**Seen in:** paint-app, zen-ui, vector-editor (several times)

**What happened:** `page.keyboard.press('v')` typed into a still-focused text field instead of switching tools. A roving-focus menu test failed on back-to-back ArrowDown presses. Alt+Shift+Arrow never ran because the whole arrow block was guarded by `!e.altKey`. Keyboard focus was lost whenever any appointment saved, because a memo produced new objects and a keyed `<For>` recreated every node.

**What's beneath:** Keys go to the focused element. Roving focus moves asynchronously after the key event. Large keydown handlers are decision trees: a binding runs only if every enclosing guard admits it. Keyed lists keyed by object identity recreate DOM when objects are recreated, dropping `activeElement`.

**Fix:** For setup steps, set state through the store; for shortcut tests, blur first and press the real key. Wait until `document.activeElement` is the target. Test "focus survives a sibling update".

**Rule:** Unit tests of a handler do not catch dispatch order; press the real key in an e2e test.

#### Make browser scripts robust: step isolation, per-item listeners, batches, timeouts

**Seen in:** paint-app, browser-tools, nl-to-sql, vector-editor (several times)

**What happened:** A baseline run crashed on `Cannot read properties of null` after one failing step, hiding later checks. `pageerror` and `download` listeners piled up across items, blaming one tool for another's errors. Verifying 58 tools in one browser died with "Target page, context or browser has been closed". A sweep froze without naming the trigger.

**Fix:** An `ok(cond, label)` helper that prints PASS/FAIL and exits non-zero at the end; try/catch per step with a screenshot; register named handlers per item and remove them with `page.off` in `finally`; one browser per group of items; `Promise.race` per call with a "hung" report; auto-dismiss dialogs; one run per fresh server on a port per session.

**Rule:** One failure must not hide the rest, and every hang must name its trigger.

#### Combinatorial smoke sweeps find bugs example tests miss

**Seen in:** vector-editor, erp-port

**What happened:** After "keep going, fix more issues", Claude swept all 195 element types × render styles × modes with selection, export and undo, every dock panel at two widths, every modifier key, three device sizes, plus an accessibility audit. It found ten bugs, including the NaN chart crash.

**What's beneath:** Example tests cover what someone thought of. Empty data and interaction bugs live in the cross product.

**Fix:** Sweep scripts with per-case error tags, timeouts and an `EXIT` marker, on a frozen tree. One commit, one bug number and one regression spec per finding. Filter false positives (NaN inside base64 data).

**Rule:** After a feature push, run a combinatorial sweep with per-case tagging.

#### When the browser tool fails, script Playwright yourself

**Seen in:** nl-to-sql, crm-saas, browser-tools, erp-port, collab-notes, a client project (many times)

**What happened:** The Playwright MCP's Chrome crashed at launch ("Target page, context or browser has been closed", a GTK settings error). The MCP disconnected mid-task or reported its profile was locked. Its screenshots were refused outside allowed roots, relative paths resolved from the server's working directory, and `browser_run_code` had no `require`.

**Fix:** A scratch script that imports the repo's own `@playwright/test` (`createRequire` or a `.cjs` with `require(process.cwd() + '/node_modules/@playwright/test')`) or a cached `playwright-core`, launching system Chrome with `env: { ...process.env, GSETTINGS_BACKEND: 'memory' }`. Put throwaway scripts inside the repo tree (and delete them) because Node resolves bare imports from the script's location. In the MCP, use absolute paths under `.playwright-mcp/`, gitignore it, and pass fixtures as inline base64 data.

**Rule:** Keep a non-MCP fallback; do not add a test dependency to a project without approval just to verify a change.

#### Isolate test browsers and editors from the user's own session and screen

**Seen in:** collab-docs, vector-editor, code-agent, erp-port (several times)

**What happened:** VS Code extension tests drew real windows on the user's desktop and triggered a crash dialog. A collab-docs check reused the user's logged-in session and a cleanup step deleted real demo content. Another Claude session's server was disturbed ("don't interfere with other claude session").

**Fix:** Isolated contexts per actor (`isolatedContext: guest`), other users seeded through the API, mail read from Mailpit's API. VS Code via a portable copy, `--user-data-dir`/`--extensions-dir` in the scratchpad, `--remote-debugging-port` plus `chromium.connectOverCDP`, under `env -u WAYLAND_DISPLAY xvfb-run -a`, closed gracefully. Throwaway edits on a scratch page; query the DOM before "repairing" anything.

**Rule:** Tests never touch the user's real profile, display or demo data.

**Working with the LLM:** Claude moved to xvfb only after the user was disturbed, then saved "VS Code ext tests ONLY under xvfb-run" to memory. State headless-by-default up front.

#### Exercise boundaries the browser cannot cross, and record the manual check

**Seen in:** paint-app, word-processor, browser-tools, collab-notes

**What happened:** `showSaveFilePicker` would open a native dialog that hangs headless. Headless Chrome crashed on `print()` of a hidden PDF frame. Recorder tools cannot run headless by default. Browser offline emulation did not close open WebSockets.

**Fix:** `page.addInitScript(() => { delete window.showSaveFilePicker })` so the app falls back to a download, then `waitForEvent('download')`. Stub `print` and assert the observable parts, and list "try File › Print by hand" in the handoff. Launch with `--use-fake-device-for-media-stream --use-fake-ui-for-media-stream`. Add an app-level heartbeat because a silently dead TCP connection fires `onclose` only after minutes.

**Rule:** Test up to the OS boundary, design a fallback that tests can force, and write down the manual check.

### Visual verification

#### Passing tests are not "looks right": look at screenshots in each theme and width

**Seen in:** vector-editor, paint-app, erp-port, code-agent, zen-ui (several times)

**What happened:** Unit and e2e tests passed, but screenshots showed indigo text unreadable on dark panels, five dock tabs truncated at 340 px, a stray soft hyphen in a German string, and a "Back to gallery" link that inherited a muted colour and looked disabled. A 1280×10509 full-page screenshot was downscaled to 244×2000 and looked blank.

**What's beneath:** Tests assert behaviour and DOM text, not contrast, truncation or glyphs. Image tools downscale tall images, so one full-page shot is unreadable.

**Fix:** A headless script that seeds state, screenshots light and dark at the target viewport and at phone width, crops with PIL, and the PNGs are read. Use a preview build (`vite preview`) and per-section element screenshots. For security behaviour, add one hostile input (`/%3Cimg%20src=x%20onerror=window.__xss=1%3E`, then check `window.__xss`) and a low-privilege `fetch` of an admin API from the page to prove the *server* returns 403.

**Rule:** Finish UI work with screenshots at desktop and phone width, both themes, the error state, and one hostile input.

#### Diff only the element under test, and look at both images before touching code

**Seen in:** paint-app, tutorial-channel (several times)

**What happened:** "Finished stroke matches a full composite (max diff 233)" failed because the brush-size HUD inside the page screenshot changed. A determinism check flagged frames where the DOM was identical and pixel deltas vanished on re-rasterisation (Chromium raster-cache noise).

**Fix:** `page.locator('canvas.paint-canvas').screenshot()`; crop the two images side by side. Separate state leaks (DOM differs) from rasteriser noise (DOM same, tiny deltas) and record known false-positive signatures. Await `image.decode()` before capture.

**Rule:** When a pixel diff fails, look at the two images first.

#### Pick a pixel metric that matches what a human would call "different"

**Seen in:** paint-app, vector-editor, course-videos

**What happened:** Text-to-outline IoU was 0.88-0.93 for exact glyph outlines that looked right. A dimming test checked the red channel times alpha, but a 12 %-opacity red over white is `[255,224,224,255]`. A float-format probe found nothing because it used a 0-255 alpha threshold. A brightness check `> 180` was too strict.

**What's beneath:** For thin strokes, a sub-pixel offset drops IoU sharply with no visible error. Canvas pixels are composited over the background, so opacity moves colour toward the background. Thresholds must match the pixel format.

**Fix:** "Stray pixels: ink in one rendering more than one pixel from ink in the other", keeping IoU as information; distance from the background colour; block comparison plus an explicit alignment check; for a remaining gap, measure a physical quantity (ink coverage) to decide which side is right. Fix real offsets (two were found) before relaxing anything. Map element coordinates through view scale and `devicePixelRatio`.

**Rule:** Dump raw pixel values and look at a diff image before choosing a threshold.

#### Do not hard-code pixel positions; let the program report its own geometry

**Seen in:** hobby-os (several times), vector-editor, hobby-os-zig

**What happened:** A launcher test clicked "300 px from the right edge" as empty panel space; a new quick-settings area made that a live target. Title-bar and border changes broke eight unit tests and a dozen copies of frame sizes in the VM test. A layout test got 25 instead of 26 because it read sizes while the canvas was resizing.

**Fix:** The program logs its geometry (`[hos-panel] windows: "Terminal" 605+101 active`) and the test parses it; one `frame_geometry(theme, scale)` helper replaces copies; assert against published CSS variables (`--statusbar-h`) with a documented 1 px border tolerance. In a visual redesign, change one axis at a time (keep scale-1 geometry while changing colours).

**Rule:** Tests compute positions from the same constants or reports the product uses.

### Verifying outputs and claims

#### Inspect generated files with real decoders, not filenames or proxies

**Seen in:** browser-tools, tutorial-channel, a client project (several times)

**What happened:** All 32 media tools passed a verifier that compared download *filenames*. Agents had checked that a PDF's text reads back, but nobody had looked at one: an expense report said "Your business name" where a person's name belonged. An overnight render left a truncated MP4 that the queue logged as done.

**Fix:** `ffprobe` each output (codec, rate, channels, duration), `ffmpeg -af ebur128` for loudness (−15.9 LUFS vs a −16 target), `pdftoppm -r 70 -png` and view page 1, `page.emulateMedia({ media: 'print' })` plus `page.pdf()` to see real pagination. Read a refusal message before calling it a bug (WebM to WebM was correctly refused). After extending a shared document engine, re-verify its existing consumers.

**Rule:** For high-value outputs, look at the artifact itself.

#### Code and output shown to people must be quoted from recorded runs

**Seen in:** course-videos, tutorial-channel, social-media-repo, course-site (across projects)

**What happened:** Tutorial videos show code, terminal output, compiler errors and screenshots. Hand-typed versions drift; an LLM "remembers" error messages the real toolchain prints differently. A narration said "click it, it goes back" over a static screenshot. A one-argument `say(line)` helper called with two arguments silently dropped a line from the recording.

**Fix:** Real programs in `code/`, run by a script that writes outputs with exit codes; scenes load verbatim slices (`codeOf(dir, file, from, to)`) and assert narrated claims (`check(cond, msg)` stops the render). Off-screen check programs for claims not on screen (count goroutines to prove a leak). Grep scripts for task language ("your turn", "try it") and confirm each has a recorded assertion. Assert the final step equals the reference code byte for byte. Keep recordings deterministic (no timings, glyphs the font can draw).

**Rule:** Never type code or tool output into teaching material; capture it and assert against it.

#### Prove product claims with instruments, not wording

**Seen in:** course-videos, browser-tools, presentations demos, paint-app

**What happened:** A sponsored Short claimed an agent works "with no browser open". Browser-tools claims files never leave the browser. Conference decks must work offline. A sandbox claimed "no network access" but its CSP blocked fetches, not frame navigation or WebRTC.

**Fix:** Log "dashboards open" at each scheduled check, so the recording shows `503 ... Dashboards open 0`. Assert "NON-GET REQUESTS AFTER PICK: none". Record every request and assert the only one is the HTML file. Run a local listener and count exfiltration hits. For a Tauri CSP, a positive run (zero `securitypolicyviolation` events across every feature) and a negative run (an injected inline script is refused). Read SDK behaviour from the installed package's own docs (`npm pack agents@x && tar xzf`), which showed agents hibernate between alarms, so "never sleeps" became "wakes up on schedule".

**Rule:** Turn each claim into a recorded measurement; reword claims the measurement does not support.

#### Never "remember" the right answer: compute or measure it

**Seen in:** paint-app, web-framework-port, browser-tools, zig-guide

**What happened:** "How big will a 200 MB PSD be after save?" was answered by running the app's own import and encode path on real PSDs (and Krita headless for comparison), not estimated. Punycode expectations were computed with Python. An X post's character count was computed by hand (28 + 2 + 1 + 23 + 18 = 72). A word gap in a font was measured with Range bounding boxes.

**Rule:** For "how big", "how fast" or "what exactly", measure through the production path and check the reference tool's output is complete.

#### Demo and simulation programs should check their own invariants

**Seen in:** zig-guide, hobby-os, course-videos (several times)

**What happened:** A B+tree demo prints "all 10000 found: true". A Raft simulation runs 100 seeds with crashes, partitions and 10 % loss and checks safety invariants every tick; one liveness failure was investigated ("I won't paper over that") and traced to a too-short calm phase. A random-edit demo was degenerate because `seed % n` on a power-of-two LCG reads low bits with tiny periods.

**Fix:** Pure state machines driven by a seeded simulator; invariants asserted each step. Use the high bits of an LCG (`(seed >>> 16) % n`) or a better small PRNG (mulberry32).

**Rule:** A trace that looks plausible can hide a bug; make the output prove itself.

### Performance measurement

#### Measure in a known machine state, and A/B with exactly one variable

**Seen in:** course-videos, tutorial-channel, zig-regex, paint-app (several times)

**What happened:** Benchmarks were 30 % lower than an hour earlier at load average 17. A laptop showed the same time on a P-core and an E-core, and everything twice as slow, because it was throttling. A "with vs without cache mount" Docker comparison used two Dockerfiles that also differed in base image.

**Fix:** Wait for quiet (`until` load < 2), record all versions in one session, median of 3, `benchstat`. Check governor, power profile and RAPL limits; pin with `taskset`; `perf stat -e cycles,task-clock`. Gate timed captures on an executable readiness check (battery full, load < 1.5, a pinned reference run under N ms). Derive the control from the treatment mechanically and assert the diff is one line. Do not kill processes you did not start.

**Rule:** Record machine state with every benchmark and quote one canonical run.

**Working with the LLM:** Claude said "That isn't what I expected" and investigated rather than narrating odd numbers.

#### Base performance rules on measurements, then cap input with a failing test

**Seen in:** browser-tools

**What happened:** A CLAUDE.md rule said heavy work goes to workers; did a main-thread SQL generator need one? A Vitest bench file under `/tmp` ran out of memory because Vitest rooted itself at `/`.

**Fix:** Bench inside the repo at 10k and 100k rows, then add a 5 MB input cap with a clear error, test first. Record "main-thread tools are fine when inputs are capped and measured".

**Rule:** Keep ad-hoc test files inside the project root, and write performance rules from numbers.

### Refactors and verification on a dirty baseline

#### Verify the delta when the baseline is already red

**Seen in:** crm-saas, zen-ui (several times)

**What happened:** `tsc --noEmit` reported 107 errors before a 43-file codemod, so "does it type-check" was meaningless. A refactor of how New/Updated badges are computed risked changing marks on 574 nav entries without any type error.

**Fix:**
```bash
diff <(grep 'error TS' before.txt) <(grep 'error TS' after.txt)   # same 107, none mentioning the module
diff marks-before.json marks-after.json && echo MARKS-IDENTICAL      # observable output unchanged
```
Then a later fix dropping the count to 106 is evidence that exactly the targeted error disappeared.

**Rule:** On a dirty baseline, snapshot tests, typecheck, lint and observable output before the change and compare deltas.

#### Let the compiler enumerate the work, and assert scripted edits applied exactly once

**Seen in:** browser-tools, erp-port (several times)

**What happened:** About 12 generic lookups assumed every tool had locale strings. Moving Go tests between packages failed `go vet` one undefined helper at a time. LLM-written test files brought their own `abs`, `near` and `min`, colliding with package helpers four times in one session. In Zig, a file-scope test constant `gpa` shadowed parameters across a whole file (19 errors).

**Fix:** Widen the key type and fix what `tsc` lists; `Record<Category, string>` forces completeness. Every scripted replace asserts `s.count(a) == 1`; check `git diff -U0 | grep ^@@`. Loop "vet, copy the first missing symbol, repeat" with a bound, then grep copied code for relative paths the compiler cannot see. Grep the package for `^func <name>` before adding a helper; prefix test-only names (`test_gpa`).

**Rule:** Type changes first, compiler as the to-do list; count-asserted edits.

#### Trust the compiler and tests over stale editor diagnostics

**Seen in:** a client Go project (several times)

**What happened:** After files were written by heredoc or script, the harness showed LSP errors about undefined fields.

**What's beneath:** The language server had not re-indexed files changed outside the editor.

**Rule:** Treat LSP diagnostics as hints; confirm with `go vet` and the tests.

### Test-runner and language traps

#### Zig's test runner fails any test that logs at error level

**Seen in:** web-framework-port (several times)

**What happened:** Tests that exercised error rendering failed although their assertions passed.

**What's beneath:** Zig's default test runner treats any `std.log.err` emitted during a test as a failure. Separately, tests that print failure text on purpose (negative assertions) fill stderr with noise that looks like failures ("failed command", `UNIQUE constraint failed`); the exit code was the authoritative result.

**Fix:**
```zig
const builtin = @import("builtin");
fn report(...) void { if (!builtin.is_test) std.log.err(...); }   // comptime-known, compiled out of tests
```
Route reports through one helper so the guard lives in one place; capture expected stderr so real failures stand out.

**Rule:** Code paths tests deliberately trigger must not call `std.log.err` unconditionally.

#### Diagnose a "hang" by separating compile time, order dependence and real deadlock

**Seen in:** web-framework-port

**What happened:** `zig build test` ran over 120 s with no output. A single filtered test was slow only because of compile time; the full suite really hung, but only after an earlier test had rendered the debug error page.

**What's beneath:** The debug page resolved stack symbols through process-wide state guarded by a lock, and the way symbols were looked up left it blocked for later tests.

**Fix:** `ps` showed the binary idle (blocked, not compiling). Build with `--test-no-exec -femit-bin=...` and run under `gdb -batch -ex "thread apply all bt"`. Rewrite the lookup loop: 113/113 in 0.8 s.

**Rule:** If a test fails only after others run, suspect process-global state and attach a debugger instead of guessing.

#### Numbers are not what they look like in tests

**Seen in:** erp-port, olap-engine, vector-editor, course-videos, hobby-os (several times)

**What happened:** A Go test passed `1` in a `map[string]any` and a checkbox read as unset, because the handler type-switches on `float64`, which is what `encoding/json` produces. A Go test expected `0.1 + 0.2` to be noisy but constants are folded exactly at compile time. `toEqual` failed on an identity matrix because `-sin(0)` is `-0`. `expected 100.00000000000004 to be 100` from log-space interpolation. A Rust canvas `fill_rect` panicked on `x + w as isize` with `w = usize::MAX`, and each fix moved the panic to the next arithmetic site.

**What's beneath:** An interface value carries its dynamic type, so `any(1)` and `any(1.0)` differ. Go untyped constants are arbitrary precision. Jest and Bun `toEqual` use `Object.is`, which distinguishes `+0` and `-0`. Debug Rust panics on overflow; clipping must be done on start and end coordinates, not on lengths.

**Fix:** Build `map[string]any` args by decoding a JSON literal; put float operands in variables; `toBeCloseTo` or `v + 0` to erase `-0`; saturating arithmetic and clamping at the input boundary (`w.min(isize::MAX as usize)`, `x.saturating_add(w)`, clamp to the canvas), with a hostile-input test (negative origin, `usize::MAX`, huge scale). Generated audio needs a no-clip test.

**Rule:** Never compare computed floats exactly; build test inputs with the types production decoding produces; keep "absurd input" tests when porting.

**Working with the LLM:** When one overflow appears, ask the model to audit every arithmetic path, not just the reported line.

#### A non-async function that validates and returns a promise throws synchronously

**Seen in:** code-agent (twice)

**What happened:** `await expect(fn()).rejects` failed for invalid input: the function `throw`ed before returning `request(...)`. The same bug recurred a day later in other client functions.

**Fix:** `export async function`, so every failure becomes a rejection. Write the recurring pattern down as a rule after the first occurrence.

**Rule:** Promise-returning APIs that can throw are `async`; test invalid input with `rejects`.

#### Library environment builds: make tests resolve the build production uses

**Seen in:** paint-app (across Solid + Bun repos), zen-ui, nl-to-sql

**What happened:** A bare `bun test` failed about 86 store tests with holes in arrays, "a failure that cannot happen in the app". Angular dialog focus-trap tests failed in jsdom. `@testing-library/jest-dom@8` refused to install next to Vitest 4.

**What's beneath:** `solid-js` ships browser and SSR builds chosen by the `browser` export condition; Bun defaults to SSR, whose `reconcile` never shrinks arrays. jsdom has no layout or real focus. An unpinned install picks the newest major, whose peer range excludes your Vitest.

**Fix:** `"test": "bun test --conditions browser"` plus a preload that fails loudly if the SSR build resolved. Vitest browser mode with Playwright for components that need focus or layout (and grep build output for ERROR, since a failed test build prints no "Tests" line). `jest-dom@^6`, not `--legacy-peer-deps`.

**Rule:** Tests resolve the same library build and environment as production, and guard the wrong way to run them.

### Long runs, emulators and layers

#### Watch long background suites with an exit marker and a failure-only filter

**Seen in:** paint-app, vector-editor, paint-native (several times)

**What happened:** Full browser suites took 50 minutes to 2 hours. A monitor grep matched the word "passed" and notified on every script. A run was killed for memory at 90 of 98 scripts. A 25-minute run piped through `| tail` showed nothing until it ended.

**Fix:**
```bash
(cmd > suite.log 2>&1; echo "EXIT $?" >> suite.log) &
tail -n 0 -F suite.log | grep -v '^ok ' | grep -E '^FAILED|^TIMEOUT|Killed|out of memory|^EXIT|scripts passed'
```
When a run is killed under memory pressure from other work, report the partial result and ask before relaunching. Use `journalctl` (oom-kill, suspend gaps) to explain timers that never fired. Run unattended queues as their own `systemd-run --user` unit with an explicit PATH, because systemd-oomd kills a whole cgroup and `setsid` does not change cgroups.

**Rule:** Every background run ends with an exit marker, and the monitor filter matches every terminal state.

#### Fast gate first, slow gate last; batch the end-of-run matrix

**Seen in:** hobby-os, erp-port (several times)

**What happened:** Running the cheap `make test` before a 75-minute `make verify` found a regression in minutes. For unattended batches, erp-port ran every layer in order: restart, grep startup log for parse errors, Go suite, oracle diffs per family, browser e2e, leak check, reseed a scratch DB and run the book checks.

**Rule:** Run every verification layer the repo has before calling a batch done, and report each layer separately.

#### A tolerant loader plus an aggregate count hides whole missing files

**Seen in:** erp-port

**What happened:** A new report was "not available". The backend logged `cannot unmarshal number into ... default of type string`: new params had `"default": 1` instead of `"1"`, so every report in that file was dropped. The count test ("at least 17 reports") still passed because 36 loaded from other files.

**Fix:** `TestEveryDeclarationFileParses` (each file parses, each declaration validates); re-inject one bad default to watch it fail; grep the startup log for parse errors after editing declaration files.

**Rule:** Any "log and skip invalid" loader gets a strict per-file test over the shipped files.

#### Test what the emulator can, fake the rest, and name what is unverified

**Seen in:** hobby-os (several times), word-processor

**What happened:** QEMU has no backlight, brightness keys or battery. A user's laptop turned out to be a different model with a PS/2 Elantech touchpad, not the I2C pad Claude had assumed from the dev host. QEMU disk flushes timed out under host load (`failed command: FLUSH CACHE`).

**What's beneath:** A synthetic device only proves the code handles the synthetic device. With QEMU's default cache mode, a guest flush becomes a host `fsync`, which on a busy, nearly full disk can exceed the guest's ATA timeout.

**Fix:** Pure decision modules with unit tests; a fake `/sys/class/backlight`; a VM test that presses the key on a virtual input device and checks it reaches the service. Identify hardware from its own boot report before diagnosing; record raw input events on the real device for replay. `cache=unsafe` for throwaway VM test disks only. The report says "whether the screen dims stays unchecked until real hardware".

**Rule:** Report verification by layer and write unproven claims into the handoff.

**Working with the LLM:** Claude said "this laptop is the same model" without evidence, then corrected itself explicitly. Ask the model to state where each hardware fact came from.

#### API tests and an oracle do not replace opening the screen

**Seen in:** erp-port, nl-to-sql (several times)

**What happened:** Six screens passed the Go suite, 360 differential cases and a leak check; each report said "Not opened in a browser". The first browser pass found a Table MultiSelect grid that rendered its only link column read-only, so no forecast could be created from the UI. In nl-to-sql, unit tests against fakes passed, and only a run of the real binaries together showed a zero `created_at` (a Go struct copy was stamped after the reply was built) and checked that generated secrets never appeared in any log.

**What's beneath:** Backend tests post JSON directly and never go through the rendering layer. Fakes on each side of a protocol agree with their author, not with each other.

**Fix:** Drive each new screen once with a throwaway Playwright script (screenshots read, the real flow clicked, results confirmed through the API). Once per phase, run the real binaries together and grep all logs for every generated secret. Assert server-set fields (ids, timestamps) in handler tests.

**Rule:** "Verified" for a feature with a screen means the screen was driven; keep the "not opened in a browser" caveat until it was.

**Working with the LLM:** Claude stated clearly which verification it had not done, which let the user choose a browser pass. Never claim UI-done from API tests.

#### Driving the real consumer finds bugs a library's own tests cannot

**Seen in:** zen-ui

**What happened:** Migrating a CRM onto a zen-ui calendar, Claude stood up the whole stack and scripted the spec rules. A caller-supplied filter that emptied the rows made the entire toolbar vanish, including the filter itself. Claude stopped before committing and reported it as a regression the migration would introduce.

**What's beneath:** The component hid the toolbar when there were no rows ("dead controls"), but controls supplied by the caller can change the rows. Library demos never reached "empty via a control".

**Rule:** Test the empty state reached through the controls, not only an initially empty state; stop at a discovered regression instead of shipping around it.

### Spec-first and port-first test practice

#### Number spec rules and carry the IDs into tests and commits

**Seen in:** a client Go/Solid project, crm-saas (several times)

**What happened:** House rules required spec, then test, then implementation. Tests are named `TestSET08_PanicReturns500WithoutStack`; layout checks print `PASS/FAIL/SKIP KAN-xx <desc> (<measured values>)`. Scripts check every spec has every heading and rule numbers have no gaps. A test exposed a spec that contradicted itself (its default matrix broke its own 10-role limit).

**What's beneath:** Rule IDs make spec, checks and commits traceable, and gaps detectable by script. Measuring numbers gives actionable failures. Running before the change (29-30 passed, 20-21 failed; after 51/0/0) proves the checks detect the problem.

**Rule:** Commit red ("test:") then green, with rule IDs in test names; validate defaults with the same validator users hit.

#### When porting a fix, port the upstream test diff first

**Seen in:** paint-native (several times), zen-ui

**What happened:** The user hinted that recent paint-app commits were "for performance". Claude read the 20 commits since the last parity tag: none were performance changes, but 10 applied (3 shared bugs, 7 features). For each, the upstream test was ported first (`git show <sha> -- '*test*'`), watched failing in Rust, then fixed. A pen-input heuristic change also required porting upstream's rewritten tests, since old tests encoded the old model.

**Rule:** Report what an upstream range actually contains before porting; port tests before code and record intended divergences.

**Working with the LLM:** Claude pushed back on the wrong premise instead of inventing performance work. Reinforce that.

#### One scenario list across every implementation

**Seen in:** zen-ui (several times)

**What happened:** A component exists in Solid, React, vanilla and a web-component wrapper, with no shared unit-test runner. A 21-case core contract check and a 22-assertion browser script ran against all four builds (red first on all, then green 22/22 each). A measured parity report gave 48 of 49 values matching, with the one 0.1 px difference explained.

**Rule:** Write the failing cross-implementation test before the fix, and report parity as N of M measured values with each difference explained.

### Reporting

#### Report what ran, what did not, and what you broke

**Seen in:** erp-port, hobby-os, paint-app, RPA tool, nl-to-sql (across projects)

**What happened:** Good reports in these sessions said things like "baseline matched by count only", "about 98 % ... I didn't recount after the fix", "the full 50-minute suite was not re-run after the test fix", "two bugs I introduced and fixed", "A mistake I made and cleaned up" (an e2e submitted an irreversible voucher into the dev database), and "this was not a penetration test; gosec was not installed". A security finding came with arithmetic (32^8 codes take years at 10k tries per second) and a probe test confirming it.

**What's beneath:** The user can only judge risk from what the report says. Overclaiming is the default failure of LLM agents; the quiet form is moving on after green reruns without naming the flaky test.

**Rule:** Every report lists layers run, layers skipped, retries, known flakes with evidence, and self-caused regressions.

**Working with the LLM:** This honesty is the behaviour to reinforce in CLAUDE.md and memory notes. Claude also kept "verification traps" memory files; they stopped repeats across sessions.

#### Filter huge test output to the failure lines

**Seen in:** web-framework-port, a client project (many times)

**What happened:** A failing body assertion printed a whole rendered HTML page; one run produced 194.8 KB. 62 failing UI tests had 54 caused by one missing export.

**Fix:** Narrow with `--test-filter`, then `grep -E "FAIL|error:|expected|leaked"`; group by message: `grep -E "Error:|TypeError" | sed 's/^ *//' | sort | uniq -c | sort -rn`; strip ANSI codes (`sed 's/\x1b\[[0-9;]*m//g'`). Make body-match helpers truncate what they print.

**Rule:** Count failures by message first; a large red count usually has one or two causes.

**Working with the LLM:** Large output wastes context and pushes useful lines out. But do not filter so hard that the failure detail disappears.

### Test seams, fakes and test-only infrastructure

#### Fake external services at their real wire format, behind the production seam

**Seen in:** web-framework-port, collab-notes, nl-to-sql (several times)

**What happened:** S3 and Laravel Cloud disks were tested with no real server: one SigV4 signer checked against AWS's official vectors, plus a stateful in-memory S3 behind the HTTP client's fake hook. An AI writer feature had no API key overnight: a 30-line `Bun.serve` streamed a canned answer in the Messages API event format, selected through `ANTHROPIC_BASE_URL`. Email flows read the newest message from Mailpit's API after a recorded index mark (a test once read an older email to the same address).

**What's beneath:** A function-level mock skips the parsing, signing and proxying where bugs live. A base-URL override is the same seam production config uses.

**Rule:** For third-party APIs, combine official vectors with a stateful in-process fake that speaks the real format; add a base-URL variable from day one.

#### Centralise test seams in one documented module

**Seen in:** paint-app, a client Go project, web-framework-port

**What happened:** Tests needed the live engine and a switch to turn off a hold-to-snap gesture. Lifecycle tests needed time and pre-issue checks that later milestones would build. Long-running workers needed signals.

**Fix:** One `debug-hooks.ts` with the switches the app reads (references cleared on dispose). A `Checks` interface in its final form with a no-op default, and `newEnvWith(func(*Deps))` to swap fakes. Signal handlers that only set atomics, with scripted signals injected through the console in tests.

**Rule:** Anything time-based, external or delivered later gets an interface seam on day one.

#### Snapshot user-visible text with an "intentional edits" registry

**Seen in:** vector-editor

**What happened:** Rewording a hotkey description failed `hotkey-extraction.test.ts`.

**Fix:** Add an entry to `INTENTIONAL_EDITS` with `now` and `why`, instead of updating the snapshot blindly.

**Rule:** Snapshot tests of user-facing text require a recorded reason for each intentional change.

**Working with the LLM:** Claude treated the failure as "a real oracle catching my reword", not noise to suppress.

#### Test data migrations on rows in the old shape

**Seen in:** a client Go project

**What happened:** A step turned a v1 `workers` table into people plus engagements. Claude checked the spec for data impact first and stopped for the owner when it found gaps.

**Fix:** Additive migration, old columns kept for a later removal. The test migrates to N-1, inserts v1-shaped rows (two firm names differing only in case and spacing, an over-long name), applies N and asserts outcomes.

**Rule:** Migrations that move existing data are the owner's decision, and are tested on old-shape rows, not an empty database.

#### E2E runs on shared data must leave the site as they found it, and prove it

**Seen in:** erp-port, nl-to-sql, collab-docs (several times)

**What happened:** A payroll e2e submitted a December run into the dev database; submitted vouchers can only be cancelled, not deleted. A new-company e2e applied an industry preset and removed the companies afterwards.

**Fix:** Repeatable e2e scripts create only deletable drafts or use a disposable company, compute dates from the seed's latest record, and end by querying the API that the site is back to its prior state (no preset on, no hidden workspaces), not by trusting the cleanup's exit code. For destructive features, ask about cascade scope once, show counts in the confirmation, and exercise deletion only on data created for the test.

**Rule:** End every shared-data e2e with an API assertion that cleanup worked.

#### Small environment traps that cost hours

**Seen in:** course-videos, web-framework-port, nl-to-sql, paint-app (several times)

**What happened:** Chrome failed with "Socket path too long" because `TMPDIR` pointed at a deep scratch path (`sun_path` is about 108 bytes). `pkill -f pattern` killed Claude's own shell because the pattern was in its command line (exit 144, four sessions). `git log dev` was ambiguous because `dev/` is also a folder. Python's cookiejar never sends a `Secure` cookie over plain http. Third-party Docker images were a supply-chain decision for the user.

**Fix:** Keep `TMPDIR` short for anything that makes Unix sockets; use a separate variable for output. `kill $(lsof -ti tcp:PORT)` or track by PID. `git log refs/heads/dev`. Check `docker images` first and run with `--pull=never`, bound to `127.0.0.1` on an unusual port, named after the project.

**Rule:** When a check script fails, ask whether the tool or the code is at fault before changing the code.

## Checklist

- Print the count of tests, cases or assertions that ran; treat zero or a suspiciously low count as a failure.
- Read durations: instant or uniform failures mean setup, not code.
- Never read `$?` after a pipe; redirect to a file and record `EXIT $?`.
- After adding tests, confirm the reported count increased and gated tests did not skip (`-v`, `--summary all`).
- Watch every new regression test fail without the fix (worktree, path-scoped stash, or a confirmed mutation).
- Confirm a mutation or scripted edit actually landed (`git diff`) and still compiles.
- Give every negative test a specific expected error, and run it once against a broken setup.
- Derive expected values independently; never mirror production logic in a test.
- For ports, check behaviour against the running reference or its generated fixtures, not memory.
- Print the compared values of a new comparison once to rule out "both empty".
- Before calling a failure pre-existing, run it on the base commit; before calling it flaky, run it alone with repeats.
- Read the first failure of any retried test, and report every retry.
- Measure waits on real time and domain time on the fake clock; never `sleep` in an e2e test.
- Give every created test record a per-run unique name, and run new DB tests twice.
- Reset every global a test sets; restore stubbed globals in `afterAll`.
- Gate on a real API query on the new build, not on `/health` or a pidfile; refuse stale servers.
- Rebuild and fully reload before re-testing; never trust a hash-only navigation.
- Capture `pageerror` and console output in every browser script; screenshot the failing step and read it.
- Use `getByRole` with `exact: true`; ask `elementFromPoint` what is under the pointer before forcing a click.
- Look at screenshots in both themes and at phone width before calling UI done.
- Assert performance as work per operation, A/B in interleaved runs, and check `uptime` first.
- Check `df -h` and the server log when failures spread across unrelated I/O.
- Do not edit source files while a suite or sweep is running.
- `git status` after every test run; tests must not modify tracked files.
- In the report, list layers run, layers not run, retries, known flakes with evidence, and self-caused regressions.

## Rules for CLAUDE.md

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
