# 09 · Python, .NET and Elixir

> This chapter collects lessons from three runtimes the team uses around its main stacks:
>
> - **Python** is the glue: edit scripts, video rendering, VM test harnesses, builds.
> - **C#/.NET** runs an RPA experiment and tutorial series.
> - **Elixir** runs katas and an SDK.
>
> The biggest single theme is not a language feature at all: it is how an LLM agent edits code with Python scripts, and how those scripts fail silently or half-way.
>
> The rest are runtime mechanisms that a model's memory often gets wrong:
>
> - how Python finds modules
> - which exceptions a handler really catches
> - how C# picks the type of an expression
> - how toolchain versions must be pinned together

## Mental models

### A scripted edit is a transaction that is not atomic
Agents edit many files with `python3 - <<'EOF'` scripts. Each script reads a file, replaces text,
and writes it back. Three things go wrong:

```
for each file:  read -> replace (may match 0, 1 or many places) -> write
                          ^ str.replace never fails           ^ earlier files are already on disk
```

`str.replace` and `sed` succeed when nothing matches, and they change every match when the anchor
is not unique. A script that edits five files and crashes on the fourth leaves three edited. A blind
rerun then double-inserts or fails its own asserts. The safe pattern is two-phase: read every file
and check every anchor (exactly once), and only then write all files. After any failure, inventory
what landed (`git diff --stat`, `grep -c marker`) before retrying.

### How Python finds a module
When you run `python3 path/to/script.py`, Python puts the **script's directory first** on
`sys.path`. Standard library imports search there before the stdlib. So a script named
`operator.py` replaces the stdlib `operator` for every module that imports it, including `re`.
`python3 -I` (isolated mode) leaves the script's directory and user site-packages off the path.
Which packages exist depends on **which interpreter** runs: system Python, the repo's `.venv/bin/python`,
or an ephemeral `uv run --with pkg` environment. Code run from stdin (`python3 -`) has no `__file__`,
so scripts that locate data relative to themselves must run as files.

### An `except` clause catches a class hierarchy, not a category of failure
`except (TimeoutError, OSError)` sounds like "network problems", but Python decides by class
inheritance. `http.client.IncompleteRead` derives from `http.client.HTTPException`, which is not an
`OSError`, so a truncated download crashes the job instead of being retried. Before writing a retry
handler, look up the actual base classes of what the library raises.

### A deserializer builds its own objects
JSON libraries create objects with default constructors and assign properties through setters.
Anything you set up in a field initializer or constructor (a case-insensitive comparer, a default
list, a computed cache) is replaced. The comparer of a `Dictionary` belongs to the instance, not the
type. Normalise in the setter, and test with a JSON round trip.

### Toolchains are pinned as sets
An Elixir build is compiled for one OTP major version and crashes on another Erlang. A .NET test
project needs the SDK, `global.json` and the test runner to agree. A CPython built against a sysroot
must load that sysroot's libraries, not the build container's. In each case, pin the whole set per
project (`.tool-versions`, `global.json`, explicit library paths), and verify by running the result,
not by reading "built successfully".

## Lessons

### Editing code with scripts

#### Every scripted replace asserts how many places it changes

**Seen in:** paint-app, erp-port, zen-ui, a client project, web-framework-port, tutorial-channel (across projects, many times)

**What happened:** A `s.replace(...)` script broke `cmd/seed/books.go` with
`syntax error: unexpected }`, leaving a spliced fragment. `sed` patterns containing `$`, tabs or
newlines silently matched nothing. In near-duplicate demo files (zen-ui keeps four bindings in
parity), short anchors such as `cal.toolbarActions = toggle;` appeared twice, and a
`sed '0,/.../d'` revert deleted an unrelated menu line.

**What's beneath:** `str.replace` and `sed` have no failure mode for "no match" or "too many
matches". The Edit tool in Claude Code refuses non-unique anchors for the same reason. Files that
are copies of each other by design make short anchors ambiguous.

**Fix:**
```python
def rep(path, old, new, count=1):
    s = open(path).read()
    assert s.count(old) == count, (path, old[:60], s.count(old))
    open(path, "w").write(s.replace(old, new))
```
When the assert fires, print context (`grep -n -B3 ...`) and choose a longer, unique anchor. Build,
vet or type-check right after each script.

**Rule:** Never run a replace that cannot fail; each anchor must match exactly the expected number
of times.

#### Validate all anchors first, then write all files, and inventory after a crash

**Seen in:** web-framework-port, paint-app, tutorial-channel (several times)

**What happened:** A six-file script died with `ValueError: too many values to unpack` after writing
the first file. Another stopped on a case mismatch ("Outside" vs "outside") after earlier files were
already written. A patch failed with `FileNotFoundError` because the shell's cwd had moved into
`app/`. A long heredoc script was lost and had to be recovered from the session history.

**What's beneath:** The assert makes each file atomic, not the whole script. Anchors typed from
memory drift from the real text (case, a doc comment in between). Relative paths depend on a cwd
that persists between agent shell calls.

**Fix:** Phase 1 reads every file and checks every anchor; phase 2 writes. Copy anchors from fresh
`sed -n`/`grep` output. Use absolute paths. Save long scripts as files in the scratchpad. After a
failure, check what landed (`git diff --stat`, `grep -c <marker>`) and rerun only the rest.

**Rule:** Multi-file edit scripts are two-phase and use absolute paths; after a partial failure,
inventory before retrying.

**Working with the LLM:** Claude learned to report exactly which files were written before
rerunning. Ask for that report every time a script fails.

#### Count the touched files and compare with the plan

**Seen in:** zen-ui (several times)

**What happened:** Inserting `registerMessages(CALENDAR_MESSAGES)` into about 10 modules, `grep -rl`
showed 15 matching files. A per-file count (`grep -rc ... | grep -v ':0'`) found doubled inserts and
a script still importing the old export name.

**What's beneath:** A count that differs from the plan is a cheap signal of double application or
missed importers.

**Fix:** `replace(a, b, 1)` after `assert a in s`, then count files and occurrences before running
the gate.

**Rule:** After any mass edit, state the expected number of touched files and check it.

#### Prove a bulk edit stayed in scope with a mechanical invariant

**Seen in:** a Zig guide (MDX) rewrite of 30+ chapters (several times)

**What happened:** Home-made helpers caused three bugs: doubled indentation on Zig comment lines
(`zig fmt --check` failed), a rewrap that split an inline code span so a line began with `{` (MDX:
"Could not parse expression with acorn"), and a blockquote merged into one paragraph.

**What's beneath:** MDX is not Markdown: a line starting with `{` is a JavaScript expression.
`textwrap` knows nothing about code spans, quotes, JSX or tables. Whitespace-tolerant regexes can
copy leading indentation twice.

**Fix:** Skip fences, JSX, headings, tables and `>` lines; keep each code span on one line. Then
prove scope: only comment lines changed,
`git diff -U0 | grep -E '^[+-][^+-]' | grep -vE '^[+-]\s*//'` is empty; for rewraps, the
whitespace-normalised text hash is unchanged (`tr -s ' \n' '  ' | md5sum`) and the count of blank
lines is the same.

**Rule:** Every mechanical bulk edit needs a mechanical proof: words unchanged, code unchanged,
build green.

**Working with the LLM:** Claude reported all three self-inflicted bugs in its summary. Ask for that
transparency explicitly.

#### Look at the data before writing code that reads it

**Seen in:** story-channel, hobby-os

**What happened:** A duration total reported 49 minutes for a Short meant to be about 3 minutes.
A VM check crashed after a 10-minute build with `ZLIB_VERSION` missing.

**What's beneath:** In both cases the code was written against a guess: the manifest's line format,
and which `.env` file held the version pin (`runtime/gtk.env`, not `devtools.env`).

**Fix:** `print(m['scenes'][0])` before summing (result: 2:47). `grep -l "^ZLIB_VERSION" runtime/*.env`
before reading. Dry-run the Python parts of a test before the slow VM boot.

**Rule:** Print one record, or grep for where a constant lives, before writing code that reads it;
an implausible number is a bug in your reading of the data.

### Python runtime and environment

#### A script named after a stdlib module shadows it

**Seen in:** browser-tools

**What happened:** `python3 operator.py` failed inside `import re`:
`partially initialized module 're' has no attribute 'subn' (circular import)`.

**What's beneath:** The script's directory is first on `sys.path`. `re` imports `enum`, which
imports `operator`, which resolved to the script itself, half-initialised.

**Fix:** Rename (`set_operator.py`), put it in its own folder, and run with `python3 -I`.

**Rule:** Never name scripts `operator`, `re`, `json`, `types`, `enum`, `random`, `string`, `test`
or any other stdlib name.

#### Run project scripts with the project's interpreter; use uv for one-off dependencies

**Seen in:** course-videos (several times), course-site

**What happened:** `ModuleNotFoundError: No module named 'pangocffi'`, and the next command failed on
a missing PNG. Elsewhere, `ModuleNotFoundError: No module named 'markdown'` in a repo with no venv.

**What's beneath:** `python3` is whatever is first on `PATH`, usually the system interpreter, not
the repo's `.venv`. Separately, a later command in a `;` chain runs even when the first fails.

**Fix:** Call `/abs/repo/.venv/bin/python` explicitly and chain dependent steps with `&&`. For
occasional dependencies: `uv run -q --no-project --with markdown --with pyyaml python3 script.py`,
which installs nothing into the system or repo.

**Rule:** In a repo with `.venv`, call its interpreter by path; for one-off tools, use an ephemeral
uv environment and put the exact command in the hand-off.

#### Scripts that use `__file__` must run as files

**Seen in:** course-videos

**What happened:** `NameError: name '__file__' is not defined` when running script text through
`python3 -` or `exec`.

**What's beneath:** `__file__` is set by the loader when it runs a file. Code from stdin or `exec`
has no file.

**Fix:** `python3 script.py`, or `runpy.run_path('script.py')` to load its globals.

**Rule:** Run self-locating scripts as files.

#### Catch the HTTP exception hierarchy, not only socket errors

**Seen in:** course-videos (TTS client shared by four workers)

**What happened:** The TTS client did not retry when a download was cut off mid-transfer.

**What's beneath:** `http.client.IncompleteRead` subclasses `http.client.HTTPException`, not
`OSError`. `except (TimeoutError, OSError)` lets it through.

**Fix:** `except (TimeoutError, OSError, http.client.HTTPException) as err:` with the existing
backoff. Retry 429 and 5xx, not other 4xx. (`urllib.error.URLError` is a subclass of `OSError`, so
it is already covered.) Editing the shared module was safe because running processes had already
imported their copy.

**Rule:** For stdlib HTTP retries, catch `OSError` and `http.client.HTTPException`; retry only 429
and 5xx.

#### Make a wrapper's own parameters positional-only when it forwards `**kwargs`

**Seen in:** hobby-os (QMP test helper)

**What happened:** `qmp.cmd("set_link", name="net0", up=False)` crashed with
`TypeError: ... got multiple values for argument 'name'`.

**What's beneath:** `def cmd(self, name, **arguments)` binds `name` from the keyword too.

**Fix:** `def cmd(self, command, /, **arguments)`. Positional-only parameters never bind from
keywords, so `**arguments` can carry any key.

**Rule:** Forwarding wrappers declare their own parameters before `/`.

#### Clamp animated scale factors away from zero

**Seen in:** course-videos (pycairo renderer)

**What happened:** A full render crashed at about 58 s with
`cairo.Error: invalid matrix (not invertible)` at `ctx.scale(k, k)`. The stills pass never hit it.

**What's beneath:** A pop-in easing returns exactly 0 at the start of its window. Scaling by 0 makes
the matrix singular (determinant 0), and Cairo must invert the current matrix to map device
coordinates back to user space. Stills were sampled at line midpoints, never at the exact frame
where `k == 0`.

**Fix:** `k = max(pop(t, start, dur), 1e-3)`, or skip drawing when `k` is near 0.

**Rule:** Clamp scale factors fed to a 2D context, and sample test frames at animation edges, not
only midpoints.

#### Read a helper's contract before using it in reverse

**Seen in:** course-videos

**What happened:** A fade-out never ran.

**What's beneath:** `seg(t, a, b)` assumes `a < b`; with a decreasing range it returned 0 for all `t`.

**Fix:** `1 - seg(t, a, b)` with an increasing range; add `assert a < b` inside the helper.

**Rule:** Helpers with a range contract assert it.

#### Change a shared engine behind a parameter whose default keeps old output identical

**Seen in:** course-videos (stick-figure renderer)

**What happened:** The user said a clothed stick figure looked wrong, with "no change to old videos".

**What's beneath:** Both legs started from one hip point, so trousers formed an inverted V. Many
finished videos depend on the engine.

**Fix:** An optional `hip_w` parameter (default: the old single point) plus a waistband. Compare
before and after in standing, walking and sitting poses. Record the rule in CLAUDE.md.

**Rule:** When a shared engine serves finished work, new behaviour is opt-in with the old default.

**Working with the LLM:** A first haircut looked like a unibrow because the model guessed the head
radius. Make it read the engine's real constants.

#### Key recorded runs by occurrence, not by command text

**Seen in:** course-videos (several times)

**What happened:** Checks read the wrong run because the same command appeared twice in a recording;
a dict keyed by command keeps the last one. A TUI screen check used `split("\n")[-1]`, but the screen
ends with an empty prompt line.

**Fix:** `[r for r in rec(name) if r["command"] == cmd][n]`, and inspect the last lines before
indexing.

**Rule:** Do not key data by a field that can repeat.

### Building and testing against a system

#### Building against a sysroot: the build host's libraries leak in

**Seen in:** hobby-os (CPython 3.15, SQLite, ncurses, Perl)

**What happened:** (1) `ModuleNotFoundError: Standard library module '_ssl' was not found`; the log
said `libcrypto.so.3: version 'OPENSSL_3.3.0' not found`, and `_hashlib`, `_sqlite3` and `_ssl` were
"built successfully but were removed because they could not be imported". (2) SQLite produced a
library with no soname. (3) The installed `_sysconfigdata_*.py` and `python3-config` contained
container-only paths `-I/work/deps/usr/include -L/work/deps/usr/lib`. (4) Linking `-lncursesw` gave
`undefined reference to symbol 'curses_version@@NCURSES6_TINFO_5.0.19991023'`. (5) Perl's install
failed `strip: ... Permission denied`.

**What's beneath:** (1) Headers and link used the target OpenSSL, but at import time inside the
container the loader found Ubuntu's older libcrypto first. Versioned symbols make that a hard
failure, and CPython drops modules that cannot load. (2) SQLite's new autosetup build sets a soname
only on request; without one, programs record the file path. (3) sysconfig records configure flags
verbatim, so a later `pip install` of a C extension would use them. (4) ncurses is split into
`libncursesw` and `libtinfo`, and GNU ld (default `--no-copy-dt-needed-entries` since about 2011)
does not resolve symbols through a library's own NEEDED entries. (5) Perl installs `.so` files as
0444.

**Fix:** Run the import check with `LD_LIBRARY_PATH=$D/usr/lib` and fail the build if any required
module (`ssl, hashlib, zlib, bz2, lzma, ctypes, curses, sqlite3, pyexpat, _decimal`...) does not
import. `--soname=legacy`. Strip `-I$D`/`-L$D` and assert with
`! grep -rlE --exclude="*.pyc" -- "-[IL]$D"`. Install `libncursesw.so` as a linker script
`INPUT(libncursesw.so.6 -ltinfo)` as Debian and Fedora do. `chmod u+w` before `strip`.

**Rule:** After a sysroot build, load the result with the target's libraries, grep the installed
tree for build paths, check `readelf -d` for SONAME and NEEDED, and never trust "built successfully"
without the module list.

#### Pace input into an emulated serial console and wait for the prompt

**Seen in:** hobby-os (VM login test)

**What happened:** A password sent with one `sendall(text + b"\n")` through QEMU's serial socket
arrived garbled, or the check timed out.

**What's beneath:** QEMU emulates a 16550A UART with a 16-byte receive FIFO. If the guest does not
drain it fast enough, extra bytes are dropped. A login program that flushes input before prompting
also discards bytes typed early.

**Fix:** Send one byte at a time with a small delay, and wait for `Password for hos:` in the log
before typing. To debug inside the guest without a console, write `<1>DBG ...` to `/dev/kmsg`; the
kernel prints high-priority messages to the console even at `loglevel=4`. Use `cat -A` on the log
to see `^M` and escape sequences.

**Rule:** Never blast a line into a UART; wait for the prompt and pace input.

#### Extract Office files from their XML, and render them for the look

**Seen in:** a presentations demo project

**What happened:** A 14-slide deck had to become an interactive HTML player with all text, speaker
notes, QR codes and logos.

**What's beneath:** A `.pptx` is a zip: `ppt/slides/slideN.xml` (text in `<a:t>`),
`ppt/notesSlides/` (notes), `ppt/slides/_rels/slideN.xml.rels` (maps `rId` to `ppt/media/*`). The
XML holds content, not appearance.

**Fix:** Unzip, extract text and notes per slide, resolve images through the rels files, and render
with `soffice --headless --convert-to pdf` for visual reference.

**Rule:** Take content from the XML and appearance from a render; never retype text from a
screenshot.

### C# and .NET

#### A conditional expression has one type: `cond ? int : double` is always `double`

**Seen in:** an RPA experiment (SAP GUI scripting)

**What happened:** `a.TryGetInt32(out var i) ? i : a.GetDouble()` failed a test:
`Expected: Int32:3 ... Actual: Double:3`.

**What's beneath:** The compiler picks one result type for `?:`. `int` converts implicitly to
`double`, so the int branch is widened before it is boxed to `object`. A COM method expecting an
integer then receives a double. The same rule causes `CS0173` for `cond ? null : jsonElement`:
`null` and a struct have no common type.

**Fix:** `TryGetInt32(out var i) ? (object)i : a.GetDouble()`, and `(JsonElement?)null`.

**Rule:** When a ternary feeds `object`, `dynamic` or COM, cast a branch to `object`.

#### Deserialization replaces a collection and its comparer

**Seen in:** an RPA experiment

**What happened:** A round-trip test failed:
`KeyNotFoundException: The given key 'TEXT' was not present in the dictionary.`

**What's beneath:** The dictionary was initialised with `StringComparer.OrdinalIgnoreCase`.
System.Text.Json created a new default (case-sensitive) dictionary and assigned it through the
setter.

**Fix:** `set => _match = new Dictionary<string,string>(value, StringComparer.OrdinalIgnoreCase);`

**Rule:** Collections with a custom comparer are normalised in the setter and covered by a JSON
round-trip test.

#### Confirm overloads before changing types or calling remembered APIs

**Seen in:** course-videos (C# reactor tutorial), an RPA experiment (several compile errors)

**What happened:** Ids were switched to `Guid` in four files on the assumption that `WithKey` takes
any key; it takes a string or an `IReactorKeyed`. In ASP.NET Core: `WebApplication.RunAsync(ct)` gave
`CS1503: cannot convert from CancellationToken to string?`; `WaitForShutdownAsync` was "not found";
`[LibraryImport]` gave `SYSLIB1051`; a static `Message(...)` gave `CS0108` (hides
`Exception.Message`); a nested record `Down` inside a record with a positional parameter `Down` gave
`CS8866`.

**What's beneath:** `RunAsync(string? url)` takes a URL. `WaitForShutdownAsync(IHost, ct)` is an
extension method in `Microsoft.Extensions.Hosting`. `[LibraryImport]` generators marshal only
blittable types unless runtime marshalling is disabled. Positional records generate properties named
after their parameters, which collide with a nested type of the same name.

**Fix:** `await app.StartAsync(ct); await app.WaitForShutdownAsync(ct);` with
`using Microsoft.Extensions.Hosting;`. Blittable structs or `[assembly: DisableRuntimeMarshalling]`.
Rename the colliding members. Check the API listing before a cross-file change, or compile one file
first.

**Rule:** Compile one file before applying a type change everywhere; read the real signature.

**Working with the LLM:** These are typical remembered-API errors. A fast loop
(`dotnet build | grep -E " error |warning CS"`) catches them in seconds.

#### Do not name locals after contextual keywords in top-level code

**Seen in:** an RPA experiment

**What happened:** `var record = new Command("record", ...)` in `Program.cs` gave `CS1001`,
`CS1022`, `CS1513`.

**What's beneath:** At the start of a top-level statement, `record` can begin a record type
declaration. Contextual keywords (`record`, `required`, `file`, `scoped`) are legal identifiers
elsewhere.

**Fix:** `recordCmd`.

**Rule:** Avoid contextual keywords as variable names in `Program.cs`.

#### xunit v3 on the .NET 10 SDK needs Microsoft.Testing.Platform in `global.json`

**Seen in:** an RPA experiment

**What happened:** `dotnet test` failed:
`Testing with VSTest target is no longer supported by Microsoft.Testing.Platform on .NET 10 SDK and later.`

**What's beneath:** xunit v3 test projects are Microsoft.Testing.Platform (MTP) executables. On the
.NET 10 SDK, `dotnet test` must be switched to MTP mode; the VSTest bridge packages do not apply.

**Fix:**
```json
{ "sdk": { "version": "10.0.100", "rollForward": "latestFeature" },
  "test": { "runner": "Microsoft.Testing.Platform" } }
```
Remove `Microsoft.NET.Test.Sdk` and `xunit.runner.visualstudio`; run `dotnet test --project tests/X`.

**Rule:** New xunit v3 projects set the MTP runner from day one.

**Working with the LLM:** Templates and model memory still add the VSTest packages. Expect this
error on the first run.

#### Test "also runs on version N-1" claims on a real copy

**Seen in:** tutorial-channel (C# concurrency series)

**What happened:** `dotnet run -p:TargetFramework=net10.0` failed with `NETSDK1005` (assets file has
no target for net10.0).

**What's beneath:** Overriding the target framework on the command line skips the matching restore.
That is a tooling artefact, not a code problem.

**Fix:** Copy the project to scratch, change `net11.0` to `net10.0` in the props, build with the
.NET 10 SDK. It ran unchanged. Pin SDKs per project with `global.json`. Re-run the check after any
code change, even formatting.

**Rule:** Verify compatibility in isolation, not with flag overrides in the working tree.

#### Union types in C# 15: make non-exhaustive switches an error

**Seen in:** course-videos (C# 15 tutorial)

**What happened:** A sample copied from the official blog produced a warning.

**What's beneath:** `public union Pet(Cat, Dog);` declares a closed set of case types, stored as one
`object?` (value types are boxed). Switch expressions are checked for exhaustiveness: adding `Bird`
gives `CS8509`, and if ignored, a runtime `SwitchExpressionException`. Assigning a non-case type is
`CS0029`. A union with members that switches on `Value` instead of `this` warns. .NET 11 shipped
10 Nov 2026 as STS; C# 15 is the default for `net11.0`.

**Fix:** `#:property WarningsAsErrors=CS8509`; confirm with
`dotnet build x.cs -getProperty:LangVersion -getProperty:TargetFramework`.

**Rule:** Treat CS8509 as an error in projects that use unions.

#### First-match pattern tables go from most specific to least

**Seen in:** an RPA experiment (Win32 class-name roles)

**What happened:** `BUTTON` was checked before `OptionButton`, so VB6 `ThunderRT6OptionButton` radio
buttons mapped as plain buttons.

**What's beneath:** With substring matching, the longer name contains the shorter keyword, so the
general rule wins if it comes first.

**Fix:** List `OptionButton`, `RadioButton`, `CheckBox` before `Button`, with a comment.

**Rule:** In first-match tables (routes, regex rules, class maps), order by specificity and say so.

#### Drive Chromium through CDP directly for simple automation

**Seen in:** an RPA experiment

**What happened:** Browser steps were needed without bundling Playwright or Selenium.

**What's beneath:** Chromium exposes the DevTools Protocol over a WebSocket. Launched with
`--remote-debugging-port=0` and its own `--user-data-dir`, it writes the chosen port to
`DevToolsActivePort` in the profile folder. Playwright and Puppeteer use the same protocol.

**Fix:** Launch with a dedicated profile, read the port file, connect with `ClientWebSocket`, use
`Page.navigate`, `Runtime.evaluate` and `Input.*`. Normalise relative URLs to absolute `file://` URIs
(a missing normalisation caused the first test timeout).

**Rule:** For basic browser control, port 0 plus `DevToolsActivePort` plus a WebSocket client is
enough.

#### Inventory a legacy app's controls statically before automating it

**Seen in:** an RPA experiment (VB6 executable)

**What happened:** Selectors such as `frmMain.lblTotal` were needed before the app arrived, without
source.

**What's beneath:** VB6 rebuilds its forms at run time from data in the exe. The entry stub is
`push <VA of VB header>; call ThunRTMain`; the header starts with `VB5!` and points to project info,
an object table and per-form blobs holding the same control tree as a `.frm` file. Labels, images
and shapes are windowless, so only a GDI hook or OCR can see them. `SetWindowLong(GWL_WNDPROC)`
subclassing can swallow `WM_SETTEXT` or `BM_CLICK`.

**Fix:** Prototype the parser in Python on real samples, then port to C#. Find the header via the
entry point (`0x68` = push imm32), fall back to scanning for `VB5!`, and validate that the pointed
tables are mapped (the magic alone can occur anywhere). Classify controls by automation layer and
flag risky API declares.

**Rule:** Before automating a legacy app, list its controls and which automation layer each needs;
spike the risky ones first.

### Elixir and the BEAM

#### Pin Erlang and Elixir together per directory

**Seen in:** an Elixir SDK project

**What happened:** `mix` said "No version is set for command mix", and then Elixir 1.19 crashed with
an `erl_crash.dump`.

**What's beneath:** The global asdf default was Erlang 25. Elixir builds are compiled for one OTP
version (`1.19.7-otp-28`); running one on an older Erlang crashes the VM. Setting only the Elixir
version leaves Erlang at the global default.

**Fix:** A project `.tool-versions` with both lines: `erlang 28.5.0.9` and `elixir 1.19.7-otp-28`.
asdf walks up from the current directory, so the file applies to that subtree.

**Rule:** Pin Erlang next to Elixir and match the `-otp-NN` suffix to the Erlang major version.

#### Bitwise operators need `import Bitwise`; library modules need a namespace

**Seen in:** obs-saas Elixir SDK

**What happened:** `error: undefined function |||/2 (expected UUID to define such a function or for it to be imported...)`.

**What's beneath:** `&&&`, `|||` and `bsl` are macros in `Bitwise`, not `Kernel`. Module names are
global atoms in the VM, so a bare `UUID` collides with the `elixir_uuid` package in any host app
that uses both.

**Fix:** `import Bitwise`; rename to `MyApp.UUID`; generate 1,000 ids and check them against the
v4 regex and for uniqueness.

**Rule:** Prefix every library module with the library namespace, and compile SDKs with
`--warnings-as-errors`.

#### Record a test baseline before an upgrade

**Seen in:** elixir-exercises (Phoenix/LiveView upgrade; recurring for upgrade tasks)

**What happened:** "Update elixir/phoenix/liveview, fix any issues". Before anything changed, 103 of
123 tests already failed.

**What's beneath:** 86 failures came from one customisation: registration required a password, but
the generated fixtures assume magic-link-only signup. phx.gen.auth refuses that mix on purpose, to
block pre-registration account takeover, and mixing them also crashed confirmation with a 500. The
rest were stale generator stubs, `ilike` (unsupported by ecto_sqlite3), a missing layout and stale
assertions.

**Fix:** Record the count and group failures by exception (`grep '** (' | sort | uniq -c`). Upgrade,
rerun, compare: the same 103 meant no regressions. Ask the user about the auth design, return to the
generator's flow, fix by category, then check with three random seeds and `--warnings-as-errors`.

**Rule:** Compare after an upgrade against a recorded baseline, not against zero; read a generator's
security warnings before customising its auth flow.

### Teaching and measuring

#### A tutorial plan is a hypothesis: report where measurement disagreed

**Seen in:** tutorial-channel (C# concurrency series, several times)

**What happened:** Planned failures often did not reproduce on the real laptop.

**What's beneath:** Examples: a 500-seat hall rarely oversold, so a 50,000-seat stadium was used.
`Task.Run(...).Result` did not starve the thread pool, because the waiting thread can run the queued
job inline. False sharing needed the first array slot left empty, since it shares a cache line with
the array length. PLINQ `GroupBy` was 5x slower than one thread. GC allocation, not memory
bandwidth, was the first scaling limit.

**Fix:** Each part's notes list divergences, and the video states them. Unexplained differences are
marked "not investigated". Check the machine (`lscpu`) before planning measurements. Restate an
ambiguous style rule as concrete behaviours before restructuring a plan around it.

**Rule:** Let measured results change the lesson, and say so.

#### Write tutorial code for the screen

**Seen in:** tutorial-channel

**What happened:** `Console.WriteLine` lines of 100 to 114 characters left text at about 25 px on a
1080p frame.

**Fix:** Find long lines with `awk 'length>72'`, add a small output helper and named intermediate
variables so every line is at most 75 characters, check each step's diff is still small, rebuild,
and re-verify compatibility claims.

**Rule:** Code shown on video stays under about 75 characters per line.

## Checklist
- Assert that every scripted replace matches exactly the expected number of times.
- Check all anchors before writing any file; write all files at the end.
- After a failed edit script, list what landed before rerunning.
- Use absolute paths in edit scripts; the shell's cwd persists between calls.
- Count touched files after a mass edit and compare with the plan.
- Prove bulk prose edits with invariants: normalised-text hash, blank-line count, code-only diff.
- Print one record of a data file before writing code that reads it.
- Never name a script after a stdlib module; run scratch scripts with `python3 -I`.
- Call the repo's `.venv/bin/python` explicitly; use `uv run --no-project --with` for one-offs.
- Catch `http.client.HTTPException` as well as `OSError` in retry code; retry only 429 and 5xx.
- Make wrapper parameters positional-only when forwarding `**kwargs`.
- Clamp animated scale factors away from zero and test frames at animation edges.
- After a sysroot build, import every required module with the target's libraries.
- Grep installed trees for build-host paths and check `readelf -d` for SONAME and NEEDED.
- Pace serial input and wait for the prompt.
- Cast one branch to `object` in C# ternaries that feed `object`, `dynamic` or COM.
- Normalise custom-comparer collections in their setters and add a JSON round-trip test.
- Compile one file before applying a type change across many.
- Set `test.runner` to Microsoft.Testing.Platform for xunit v3 on the .NET 10 SDK.
- Pin Erlang and Elixir together in `.tool-versions`.
- Namespace every Elixir library module.
- Record a test baseline, grouped by exception, before any upgrade.

## Rules for CLAUDE.md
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
