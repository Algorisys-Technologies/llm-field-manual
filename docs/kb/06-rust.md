# 06 · Rust

> This chapter covers Rust as the team used it:
>
> - the hobby-os userland (a Wayland compositor, terminal, panel and init written from scratch)
> - paint-native (an egui port of paint-app) and the paint-app Tauri desktop shell
> - collab-docs/collab-notes (axum + Postgres + yrs collaboration servers)
> - a private code-assistant server, an agent runtime, and a Rust teaching series
>
> Rust's compiler catches whole classes of bugs, so the LLM's Rust usually fails loudly, not silently. The skill you need is reading those errors: knowing what ownership, `Send`, lifetimes and trait bounds are telling you, so you can steer the model to the right fix instead of a `.clone()` or `unsafe` that hides the problem.
>
> The other half of this chapter is what the compiler *cannot* check: crate APIs that moved since the model was trained, OS behaviour (file descriptors, poll, ttys), the browser security model in a webview, and authorisation logic.

## Mental models

### 1. Ownership and borrowing: one writer or many readers, for as long as the borrow lives
Every value has one owner. You can lend it out as many shared references (`&T`) *or* one mutable reference (`&mut T`), never both at once. The question the borrow checker asks is: *how long does each borrow live?* A borrow lives until its last use, but a borrow held inside something (a closure, a future, an iterator, a struct) lives as long as that thing.

```
let mut move_to = |to| { self.chosen = to; };   // closure holds &mut self.chosen ...
match key { Up => if self.chosen > 0 { ... } }  // ... read here while closure is alive -> E0503
move_to(target);

fix: decide first (pure value), apply once
let target = match key { Up => self.chosen.checked_sub(1), ... };
if let Some(t) = target { self.chosen = t; }
```

The same shape covers `for c in iter().filter(|c| !owner.cards.contains(c))` while pushing to `owner.cards` (E0502): the iterator borrows the collection the loop mutates. Collect into a `Vec` first, then mutate. "Separate decide from apply" fixes most borrow errors without cloning.

### 2. Temporaries die at the end of the statement
`&chat_body("")` creates a temporary that is dropped at the `;`. If a future, iterator or struct keeps that reference past the statement, you get E0716 "temporary value dropped while borrowed". Bind the value with `let` first so it lives to the end of the block.

### 3. `Send`, `'static` and why `tokio::spawn` is pickier than `join!`
`tokio::spawn` hands a future to the runtime, which may run it on any worker thread at any later time. So the future must be `Send` (safe to move between threads) and `'static` (owns everything it uses). Anything held across an `.await` becomes part of the future's state; if one of those is not `Send`, the future is not `Send`. `Box<dyn Error>` is not `Send`; `Box<dyn Error + Send + Sync>` is. `tokio::join!` polls futures on the current task, so neither bound applies.

```
tokio::spawn(fut)   needs  fut: Send + 'static     (may move threads, may outlive caller)
tokio::join!(a, b)  needs  nothing extra           (same task, borrows allowed)
```

### 4. Lifetimes and trait bounds propagate through types
A type that stores `&'static str` forces every function that fills it to take `&'static str`. `Result<T, E>: PartialEq` only if both `T` and `E` are. `#[derive(Serialize)]` on a struct requires every field type to implement `Serialize`. When one derive fails, every type that contains it fails too, so one root cause shows up as six errors. Read the *first* error; the rest are usually fallout. The line "this usage requires that ..." names the field that forces the constraint.

### 5. Cargo resolves once, caches by directory, and builds dependencies with your profile
- Cargo reads `Cargo.toml` and resolves the dependency graph when the command starts. A build that started before you edited the manifest will not see the new crate.
- The `target/` directory is a shared cache. Two cargo processes writing the same binary path race.
- Dependencies compile with the dev profile (no optimisation) unless you override per package. Deliberately slow code (argon2, compression, image codecs) becomes 10–50× slower in debug.
- `--all-targets` compiles tests and benches, which plain `cargo build` skips.
- Crate APIs change across minor versions (sysinfo 0.40, reqwest 0.13, sqlx 0.9). The exact source of the version you use is on disk in `~/.cargo/registry/src/*/<crate>-<version>/`. That is the ground truth, not the model's memory.

### 6. The compiler as a refactoring tool
Exhaustive `match`, typed arguments and the lack of implicit conversions mean a signature or enum change turns into a list of compile errors, one per site that needs attention. Make the change, then let `cargo build` and `cargo test --all-targets` enumerate the call sites. Do not hand-search. The flip side: clippy suggestions are *mechanical*. A lint fix can change behaviour when the code has side effects (immediate-mode UI widgets draw *and* return click state).

### 7. Where Rust's guarantees stop
Memory safety does not cover: OS semantics (a passed fd shares its file offset; `poll` sees only the kernel buffer), the browser engine in a Tauri webview (CORS applies to `fetch`, not to Rust), authorisation (who may read which row), time (stale dev servers), and the correctness of the libraries you link (musl may lack a symbol the `libc` crate declares). Many lessons in this chapter sit in that gap.

## Lessons

### Ownership, borrowing and lifetimes

#### A closure that mutably captures a field blocks reading it (E0503); decide, then apply

**Seen in:** hobby-os panel (once; the same shape recurs as E0502 elsewhere)

**What happened:** Menu arrow-key navigation: `error[E0503]: cannot use self.chosen because it was mutably borrowed`. A closure `let mut move_to = |to| { ... self.chosen = ... }` was defined, and match arms below read `self.chosen`.

**What's beneath:** The closure holds a `&mut` to `self.chosen` for as long as it may still be called. Every read of the field in that range conflicts (mental model 1).

**Fix:** Compute the target as a plain value, then mutate once:
```rust
let target = match key {
    Right | Tab if shown > 0 => Some((now + 1) % shown),
    Down => Some(now + COLUMNS),
    Up => Some(now.checked_sub(COLUMNS).unwrap_or(now)),
    _ => None,
};
if let Some(t) = target { self.chosen = t; }
```

**Rule:** Separate the read phase from the write phase; avoid closures that capture a field you also read.

**Working with the LLM:** When the model reaches for `.clone()` or `RefCell` to silence a borrow error, ask it to restructure as decide-then-apply first.

#### Iterating a collection while mutating it (E0502): collect first

**Seen in:** hobby-os (once, among other refactor errors)

**What happened:** `for card in new_cards().filter(|c| !owner.cards.contains(c))` while pushing to `owner.cards` gave E0502.

**What's beneath:** The filter closure borrows `owner.cards` immutably for the whole loop, and the loop body needs it mutably.

**Fix:** `let fresh: Vec<_> = new_cards().filter(|c| !owner.cards.contains(c)).collect();` then loop over `fresh`.

**Rule:** If a loop mutates what its iterator reads, materialise the iterator first.

#### Temporaries borrowed by a future die at the semicolon (E0716)

**Seen in:** private code-assistant server (once)

**What happened:** After switching to `tokio::join!`, `error[E0716]: temporary value dropped while borrowed` on `&chat_body("")`.

**What's beneath:** Mental model 2. The futures inside `join!` borrow the body, but the temporary is dropped at the end of the statement that created it.

**Fix:** `let body_a = chat_body(""); let body_b = chat_body("x");` before the macro.

**Rule:** When futures or iterators borrow arguments, bind the arguments with `let` first.

#### A field typed `&'static str` forces `'static` on everything that fills it

**Seen in:** private code-assistant server (once)

**What happened:** `authorize(state, user, roles, action: &str, target)` failed: "lifetime may not live long enough ... requires that '1 must outlive 'static" at `audit::Event { action, ... }`.

**What's beneath:** `Event.action` is `&'static str` on purpose: actions are a fixed vocabulary of compile-time constants. A generic `&str` parameter can point to anything, so it cannot satisfy the field.

**Fix:** Change the parameter to `action: &'static str`. Don't convert to `String`; that would give up the invariant.

**Rule:** Read the "this usage requires" line; it names the field forcing the constraint. Propagate the type rather than cloning.

### Async and concurrency

#### `tokio::spawn` needs a `Send` future; `join!` does not

**Seen in:** private code-assistant server (once)

**What happened:** A concurrency test failed: `future cannot be sent between threads safely ... the trait Send is not implemented for dyn std::error::Error`.

**What's beneath:** Mental model 3. The spawned future held a `Box<dyn Error>` across an `.await`. That type is not `Send`, so the future is not either.

**Fix:** Run both requests on the same task: `tokio::join!(a, async { sleep(Duration::from_millis(100)).await; b })`. Or use `Box<dyn Error + Send + Sync>` everywhere.

**Rule:** Use `Box<dyn Error + Send + Sync>` as the default error type in async code and test helpers.

#### Measure the current runtime under a mock workload before rewriting it

**Seen in:** an agent-runtime experiment, Dev-agent, an agent hub evaluation (several times)

**What happened:** The user asked for an agent runtime that "can run thousands of agents". Nobody knew where the existing one's limit was.

**What's beneath:** "It won't scale" was a guess. The limit could be memory, CPU per turn, client concurrency, the database pool or the provider's rate limits. A mock model removes cost and variance, so the numbers show only runtime overhead.

**Fix:** A mock Responses API (configurable delay, one tool call, then an answer, plus `/stats`). Run N concurrent sessions through the real gateway and Postgres. Measured: about 1 KB RAM per idle session, but one hot thread at about 20 ms CPU per tool turn and `EAGAIN` near 1,000 in-flight requests. The Rust replacement (Model, ToolSource and Store traits; one shared HTTP pool; a `max_active_turns` semaphore for back-pressure) went from 26–33 s to 6.7 s for 1,000 turns. Raising the Postgres pool from 10, and comparing release builds with release builds, changed the numbers a lot.

**Rule:** Before replacing something "for scale", measure it with the same harness you will use on the replacement, in release builds, after checking pool sizes.

**Working with the LLM:** When a user shares someone else's performance win, have the model map each idea to where cost actually lives in *your* system, with file:line evidence. Most of a fast runtime's advantage is architecture (one multiplexed HTTP/2 connection, state in SQLite rather than RAM), not language.

#### Batch high-frequency IPC events by time and size

**Seen in:** Dev-agent (Tauri) (once)

**What happened:** The app emitted one Tauri event per PTY read for every agent, including agents whose terminals were hidden.

**What's beneath:** Per-event overhead (serialisation, IPC crossing, JS handler, xterm write) dominates when reads are small and frequent. With many agents, event count, not byte count, is the bottleneck.

**Fix:** Coalesce output per agent in Rust; flush at 16 ms (one frame) or 64 KB, whichever comes first. Always flush before emitting the exit event so ordering holds. Stream only to visible terminals.

**Rule:** For streaming UI over IPC, batch by frame time plus a size cap, and flush before terminal events.

### Traits, derives and compile errors

#### `Result` is `PartialEq` only if the error is; use `is_ok_and` and `matches!`

**Seen in:** private code-assistant server, hobby-os (twice)

**What happened:** `error[E0369]: binary operation '!=' cannot be applied to type Result<bool, serde_json::Error>` for `from_slice::<Value>(&body).map(|v| v.is_object()) != Ok(true)`. Similarly `.as_deref() == Ok("OK\n")`.

**What's beneath:** Mental model 4. `serde_json::Error` and `io::Error` do not implement `PartialEq`.

**Fix:** `if !serde_json::from_slice::<Value>(&body).is_ok_and(|v| v.is_object()) { ... }` or `matches!(r.as_deref(), Ok("OK\n"))`.

**Rule:** Use `is_ok_and`, `is_some_and` or `matches!` instead of comparing with `Ok(..)`/`Some(..)`.

#### One failed derive cascades: read the first error only

**Seen in:** paint-native (once)

**What happened:** `#[serde(other)] must be on the last variant`, followed by six E0277 errors that `autosave::Mode` does not implement `Serialize`/`Deserialize`.

**What's beneath:** `serde(other)` marks the catch-all variant for unknown tags, and serde requires it to be last. The model tried to put it on the default variant. When the derive fails, every struct that contains `Mode` and derives serde also fails.

**Fix:** Store the mode as a string id; `Mode::from_id` falls back to the default. Settings from newer versions with unknown values still load.

**Rule:** Fix the first compiler error and rebuild; later E0277s are usually fallout.

#### Change a type's role, then let the compiler list the call sites

**Seen in:** hobby-os, paint-native (several times)

**What happened:** A changed signature (`draw` gained an argument) broke 10+ test call sites. `#[derive(Copy)]` had to go when an enum variant started carrying a `String`. A new enum variant produced a non-exhaustive match error at the one place needing the new case. In paint-native, generalising a single-layer struct to `lifts: Vec<Lift>` produced only E0560 "struct has no field named layer" and E0614 errors.

**What's beneath:** Mental model 6. `Copy` requires every field to be `Copy`; a `String` is not. Exhaustive matches force every consumer to handle the new variant.

**Fix:** Make the change, run `cargo build` and `cargo test --all-targets`, fix each error. Mechanical rewrites (sed or Python with asserted match counts) are fine for test call sites. Before a structural refactor, run the old suites first as a regression oracle, and extract a helper (`transform::resample`) for callers that only need a sub-behaviour rather than bending the new struct to fit them.

**Rule:** Change the signature first and let `cargo` enumerate call sites; never hand-search.

#### Clippy suggestions are mechanical: a fix can change behaviour

**Seen in:** paint-native (once)

**What happened:** Clippy (`-D warnings`) said an `if ui.link("What's new").clicked() { ... }` inside a match arm could fold into the arm's guard.

**What's beneath:** In immediate-mode UI, `ui.link(..)` both draws the link and reports the click. Moving it into a guard means an unclicked link falls through to the next arm, which draws something else; the link would vanish.

**Fix:** Compute the decision first (`let notes = ...`) and branch with if/else so the link always draws; the lint no longer applies.

**Rule:** Before applying a lint fix, check that no side effect moves or disappears.

#### Run clippy and tests with the CI flags, including `--all-targets`

**Seen in:** paint-native, collab-docs, a teaching series (several times)

**What happened:** `cargo clippy --workspace --all-targets -- -D warnings` failed on `collapsible_if`, and `cargo test` failed with E0061 in a test file after `header()` gained a third parameter, though `cargo build` was clean.

**What's beneath:** `--all-targets` compiles tests and benches. `-D warnings` turns every style lint into a build error.

**Fix:** Run `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings` and `cargo test` before reporting done.

**Rule:** Run the exact CI gate locally before saying "done".

#### Allow `unwrap` in tests through `clippy.toml`, not scattered attributes

**Seen in:** private code-assistant server (once)

**What happened:** Workspace lints deny `unwrap_used`, `expect_used` and `panic`. New CLI tests used `unwrap()` and clippy failed.

**What's beneath:** `[workspace.lints.clippy]` applies to test code too unless configured otherwise.

**Fix:** Workspace `clippy.toml`: `allow-unwrap-in-tests = true`, `allow-expect-in-tests = true`.

**Rule:** Encode style rules in lint config so every new crate follows them.

#### Byte-slicing a `String` can panic on a multi-byte boundary

**Seen in:** private code-assistant CLI (once)

**What happened:** `&commit[..10]` was flagged as a panic risk.

**What's beneath:** Rust `String` indices are byte offsets. Slicing in the middle of a UTF-8 character panics at runtime.

**Fix:** A char-safe helper: `s.chars().take(n).collect::<String>()` (or `char_indices` to find the byte boundary).

**Rule:** Never byte-slice user-visible text by a fixed count; slice by chars or check `is_char_boundary`.

### Crates, Cargo and API drift

#### Read the crate version you actually use, from `~/.cargo/registry`

**Seen in:** paint-native (sysinfo), collab-notes (yrs), paint-app (tauri-plugin-updater), web-framework-port (jiff), collab-docs (sqlx), the agent runtime (several times, across projects)

**What happened:** `no method named refresh_memory found for enum Result<T,E>`: the model wrote sysinfo code from memory, but in 0.40 `System::new()` is fallible. reqwest 0.13 moved `RequestBuilder::query()` behind a feature. sqlx 0.9 refused `query_as(&format!(...))`: "dynamic SQL strings should be audited for possible injections". `yrs`'s `XmlTextRef::get_string` includes formatting tags.

**What's beneath:** Crate APIs change between minor versions, and the model's memory is from older ones. The exact source for your lockfile version is already on disk. When upstream wraps a library (jiff for date formats), the library's behaviour *is* the spec.

**Fix:** `ls ~/.cargo/registry/src/*/ | grep sysinfo`, then read the file. For sysinfo: `System::new().ok().map(...)` feeding a pure `budget_bytes(Option<u64>)`. For reqwest: build the URL with `url::Url::parse_with_params`. For sqlx: `sqlx::AssertSqlSafe(format!(...))` only when every interpolated part is a code constant. For yrs plain text: walk `Text::diff()` runs and keep only string inserts.

**Rule:** For any crate you have not used recently, read its registry source or compile a minimal call before writing a module against it.

**Working with the LLM:** The compiler catches stale APIs fast in Rust; the cost is a wasted cycle. Tell the model up front: "check `~/.cargo/registry/src` for the exact version before using an API".

#### Optimise slow dependencies in the dev profile instead of weakening tests

**Seen in:** private code-assistant server (once)

**What happened:** Auth integration tests took 42.6 s; dev logins were slow.

**What's beneath:** Argon2 is memory-hard by design. In an unoptimised debug build, its inner loops and blake2 run far slower than in release.

**Fix:**
```toml
[profile.dev.package.argon2]
opt-level = 3
[profile.dev.package.blake2]
opt-level = 3
```
Tests dropped to 9.8 s, unit tests from 4.7 s to 0.65 s.

**Rule:** If tests are slow because of crypto, compression or image crates, optimise those packages in the dev profile.

#### Don't edit `Cargo.toml` while a long build is running

**Seen in:** paint-native (once)

**What happened:** A background `cargo test` failed with "use of unresolved module or unlinked crate `half`".

**What's beneath:** Mental model 5. The build read the manifest before `half` was added.

**Fix:** Rerun after the edit.

**Rule:** Restart in-flight builds after any manifest change; don't debug code against a stale resolve.

#### Parallel cargo runs sharing one target dir overwrite each other's binaries

**Seen in:** a Rust teaching series with nine parallel writer agents (recurring pattern)

**What happened:** Each agent ran a verifier that built and ran examples in a shared target dir. Runs overwrote each other's `example` binary between build and run. Results became untrustworthy.

**What's beneath:** A cache shared for speed becomes a race once processes run concurrently. Cargo locks the build, but the build-then-run sequence is two steps.

**Fix:** One `CARGO_TARGET_DIR` per verifier process. Re-verify everything serially at the end.

**Rule:** Key build outputs per process when tools run concurrently; treat results from concurrent runs as suspect until rerun alone.

#### `cargo test --doc` can't mix with other target selectors; log long runs to a file

**Seen in:** paint-native (once)

**What happened:** `error: can't mix --doc with other target selecting options`. Earlier, `| head -40` cut off the results of three suites.

**What's beneath:** Doctests are compiled and run by rustdoc in a separate mode.

**Fix:** Run doctests in a separate invocation. Write full output to a log and grep: `grep -E "panicked|test result|^error"`.

**Rule:** Check that you saw a `test result` line for every suite you meant to run.

#### Generate cargo-deny's license allowlist from the real tree

**Seen in:** private code-assistant server (once)

**What happened:** The first `cargo deny check` gave 249 license rejections plus duplicate-crate warnings.

**What's beneath:** cargo-deny denies any license not explicitly allowed. Duplicates (two `tower-http`) came from upstream crates on older versions.

**Fix:** Count licenses with `cargo metadata --format-version 1 --locked`, write `deny.toml` with exactly those permissive licenses, mark your own crate private, and keep duplicates as warnings after `cargo tree -d` shows they are upstream.

**Rule:** Never blanket-allow licenses; a new license should force a decision.

#### Missing libc wrappers on musl: call the syscall directly

**Seen in:** hobby-os (once)

**What happened:** A file-manager rename failed to link: `undefined reference to 'renameat2'`.

**What's beneath:** The `libc` crate only *declares* functions; the symbol must exist in the C library you link. Static musl lacked the `renameat2` wrapper, though the kernel syscall has existed since Linux 3.15.

**Fix:** `libc::syscall(libc::SYS_renameat2, dirfd, old, dirfd, new, libc::RENAME_NOREPLACE)`. Act relative to an opened directory fd so the operation happens in the directory the user saw. No fallback to plain `rename`: emulating `NOREPLACE` with check-then-rename reintroduces the race.

**Rule:** For missing wrappers, use raw `syscall`; never emulate an atomic kernel flag in userspace.

### OS, sockets and terminals (hobby-os)

#### Passed file descriptors arrive with a specific read, and share the file offset

**Seen in:** hobby-os Wayland server (once)

**What happened:** Test `descriptors_travel_with_their_event` failed first with `left: Some(0) right: Some(188)` (fd attached to the wrong byte position), then reading the received fd returned `""` instead of `"hello\0"`.

**What's beneath:** SCM_RIGHTS ancillary data is attached to one `sendmsg`. The kernel delivers it with the read that contains that send's first byte, and a stream read will not merge across an ancillary boundary. So you must associate fds with the bytes the read covered, not with whatever message you parse next. Second, a passed fd refers to the *same open file description* as the sender's: it shares the file offset. The sender had written `hello\0`, leaving the offset at the end.

**Fix:** Queue received fds in a `VecDeque` beside the byte stream; requests with fd arguments take them in order (Wayland's rule). Use `pread`/`mmap` or `seek(0)` on shared files.

**Rule:** Treat a received fd as a shared open file (offset and flags included); never map fds to messages by parse timing.

#### Drain userspace-buffered events before calling `poll()`

**Seen in:** hobby-os file manager, then terminal (several times)

**What happened:** At startup, a display-server message stayed unhandled until some later message arrived.

**What's beneath:** A blocking roundtrip reads the socket in chunks and may pull in more events than the one it waits for. They sit in the client's userspace buffer. `poll()` reports only kernel-buffered data, so the loop sleeps although events are pending in memory. libwayland's `dispatch_pending` and stdio buffering with `select()` have the same trap.

**Fix:** Before each `poll`, dispatch anything already in the connection buffer. A unit test on `UnixStream::pair()`: the server writes two events, a roundtrip consumes the first, the test asserts the second is still delivered.

**Rule:** Any loop that mixes buffered reads with poll/select/epoll must dispatch buffered data before blocking.

#### PID 1 must `tcdrain` the console before killing processes

**Seen in:** hobby-os (once; looked like a load flake)

**What happened:** `make verify` failed with a bare `FAIL`: the test waited for a `requesting reboot` line on the serial console that never came. It passed on rerun.

**What's beneath:** At shutdown, init stopped all processes at once, including the console's login session leader. When a tty session leader dies, the kernel hangs up the terminal and discards output still queued in the tty buffer. The last lines were lost depending on timing.

**Fix:** `tcdrain` the console before stopping processes; it blocks until queued output is transmitted.

**Rule:** Drain before kill. When a "flake" is a missing line rather than a slow one, look for lost output.

#### Pick a `TERM` you can fully honour, then implement its whole terminfo entry

**Seen in:** hobby-os terminal (once)

**What happened:** The terminal exported `TERM=vt100`, so `less`, `git`, `man` and `ls` showed no colour.

**What's beneath:** `TERM` is a contract. Programs look up the name in terminfo and assume every listed capability: colour count, `bce`, `rep`, application cursor mode (`smkx`: arrows send `ESC O A`), insert mode, the device-attributes reply. Claim too little and programs degrade; claim more than you implement and screens corrupt. A custom name breaks over ssh.

**Fix:** Use `xterm-256color`. Walk `infocmp -1 xterm-256color` and implement what was missing: the 256-colour palette, application cursor keys, bce, REP, insert mode, back tab, DA reply. Parse SGR `38;5;n` and `38;2;r;g;b` as whole groups so `38;5;256;1` does not leak `1` as bold. Keep a list of gaps.

**Rule:** Audit your terminal against `infocmp` for the `TERM` you export.

#### Ship a UTF-8 locale and pass `LANG` through environment allow-lists

**Seen in:** hobby-os (once)

**What happened:** The `foot` terminal failed: `'C' is not a UTF-8 locale`. After a locale was added, it still warned when started from the OS's own terminal.

**What's beneath:** glibc reads locale data from `/usr/lib/locale/<name>/`. A sysroot built from source has none until you build one with `localedef`. Separately, the terminal built its child environment from an allow-list (`USER`, `LOGNAME`), so `LANG` never reached children.

**Fix:** Install `C.UTF-8` during the glibc build, set `LANG=C.UTF-8` as the session default, and add `LANG` to the allow-list.

**Rule:** When you sanitise a child's environment, audit for `LANG`/`LC_*`, `TERM`, `XDG_RUNTIME_DIR` and `WAYLAND_DISPLAY`.

**Working with the LLM:** The model chased the remaining warning after the test passed instead of stopping at PASS.

#### In a compositor, tie position changes to the client's buffer commit

**Seen in:** hobby-os (once)

**What happened:** Adding resize from the left and top edges, plus maximise.

**What's beneath:** In xdg-shell the server only *asks* for a size (`configure`). The client commits a buffer of the size it chooses, later. Moving the window's origin at request time makes it jump while the old buffer is still shown.

**Fix:** Store a pending anchor (keep the right/bottom edge fixed) and apply the new position when the new-size buffer arrives.

**Rule:** Change geometry atomically with the content that matches it.

#### Parse and validate a whole protocol message before acting on it

**Seen in:** hobby-os (once)

**What happened:** A request with a trailing extra argument still queued a power action, although the client was disconnected for the protocol error.

**What's beneath:** Trailing bytes were checked after the handler ran, so the handler had already enqueued the action.

**Fix:** Discard queued requests from a client that broke the protocol. Privileged actions also require the serial of a real button press the server itself saw.

**Rule:** Parse, validate, then enact; test the malformed variant of every privileged request.

#### Write binary-format parsers defensively and fuzz by corrupting every byte

**Seen in:** hobby-os TrueType rasteriser (once)

**What happened:** A ~550-line rasteriser in safe Rust. Debug builds hit `attempt to add with overflow`.

**What's beneath:** Font files are untrusted input. Debug builds trap on integer overflow; release builds wrap silently. Geometric invariants (a circle's coverage is about πr²) catch rasteriser bugs that pixel snapshots miss: one test found area 2076 against an expected ~1963.

**Fix:** Check every offset and count; use `saturating_add`/`checked_*`. A test corrupts each byte of a real font in turn and requires no panic.

**Rule:** Binary parsers use checked or saturating maths and get a byte-corruption sweep.

#### Build fast: prototype in a throwaway crate while the gate holds the tree

**Seen in:** hobby-os (several times)

**What happened:** A full `make verify` took about an hour, and the tree could not change during it.

**Fix:** Draft the next module in a scratch Cargo crate (with its own `[workspace]` and stand-ins for crate modules), unit-test it there, and copy it in after the gate passes. Emulate missing hardware at the lowest layer (a uinput virtual touchpad).

**Rule:** When the gate is slow, pipeline work off-tree; keep pure logic testable without the system.

### Desktop apps: Tauri and egui

#### CORS applies to the webview, not to Rust: call third-party APIs from the native side

**Seen in:** paint-app (once)

**What happened:** A licence API worked from the website. A preflight with `Origin: tauri://localhost` returned no `Access-Control-Allow-Origin`, so every desktop activation would be blocked.

**What's beneath:** CORS is enforced by the browser engine. A Tauri webview's origin is `tauri://localhost` (or `http://tauri.localhost` on Windows), not your web origin. Code in Rust is not subject to CORS.

**Fix:** A Rust command makes the calls with `reqwest` (no default features) and `rustls` with the `ring` provider installed explicitly, because the updater plugin already pulled rustls and two providers conflict. The frontend picks the Tauri bridge on desktop and `fetch` on web.

**Rule:** Test third-party APIs with a preflight from every origin you ship before building on them.

#### Test the Tauri updater end to end with a fake older version

**Seen in:** paint-app (once)

**What happened:** Adding auto-update for all platforms.

**What's beneath:** Tauri's updater uses its own minisign key pair, separate from OS code signing. The public key is in `tauri.conf.json`; every bundle is verified against it. Lose the private key and installed apps can never update. The plugin looks up `{os}-{arch}-{installer}` keys in `latest.json`, then falls back to `{os}-{arch}` (read from the plugin's source).

**Fix:** Generate the key into a 700 directory, upload it as CI secrets from file (`gh secret set ... < file`) so it never appears in logs. Build a local AppImage with an older version number, serve a feed from a local HTTP server, and update through the real UI. This found a real bug: `<progress value=NaN>` threw when the download size was unknown.

**Rule:** Back up the updater key off the machine; test updates by installing an older build and updating it.

**Working with the LLM:** The model read the plugin source for manifest keys and reported exactly which platforms it had verified (Linux AppImage only).

#### Bundled-engine and system-engine builds must not share a webview profile

**Seen in:** paint-app (once)

**What happened:** An IndexedDB version clash between the AppImage and `.deb` builds of the same app.

**What's beneath:** The webview profile directory is keyed by app identifier. An AppImage bundles its own WebKitGTK; a `.deb` uses the system's. Two engine versions writing one on-disk store corrupt or reject each other's data.

**Fix:** When `APPIMAGE` is set, build the window with `WebviewWindowBuilder::data_directory` pointing at a separate folder. Document the trade-off.

**Rule:** Separate webview profiles per bundled engine.

#### Use the host's page zoom for UI scaling, not CSS `zoom`

**Seen in:** paint-app (once)

**What happened:** A tester asked for global interface scaling.

**What's beneath:** Page zoom changes `devicePixelRatio`, which the canvas already handles, so pointer coordinates stay correct. CSS `zoom` breaks coordinate maths for popups placed from screen coordinates.

**Fix:** A Rust `set_ui_scale` command sets the webview's page zoom (clamped 75–200%), stored and reapplied at startup because the webview starts at 100%.

**Rule:** Reuse the platform's existing scaling path; test popups and pointer mapping at non-100% scale.

#### Headless GUI tests: unset `WAYLAND_DISPLAY`, force X11, isolate XDG dirs

**Seen in:** paint-app (once)

**What happened:** Under `xvfb-run` the screenshot was empty, and a window opened on the user's real screen.

**What's beneath:** GTK prefers Wayland whenever `WAYLAND_DISPLAY` is set, whatever `DISPLAY` says. `xvfb-run` also protects the display with an auth cookie, so `ffmpeg -f x11grab` failed with "Invalid MIT-MAGIC-COOKIE-1 key".

**Fix:** Start `Xvfb :99` directly; launch with `env -u WAYLAND_DISPLAY -u XAUTHORITY DISPLAY=:99 GDK_BACKEND=x11` and `XDG_DATA_HOME/CONFIG/CACHE` pointed at scratch dirs. Check `/proc/<pid>/environ` of the launched process.

**Rule:** For headless GUI runs, unset every display variable you don't want and force the backend.

**Working with the LLM:** The model noticed the intrusion, closed the window at once and told the user.

#### egui: a repaint timer that is always "due" spins the UI (kittest `max_steps`)

**Seen in:** paint-native (once)

**What happened:** After adding autosave modes, 32 UI tests failed with "Harness::run exceeded max_steps (400)".

**What's beneath:** `Harness::run` steps the UI until egui stops requesting repaints. The scheduler called `request_repaint_after(due_at - now)`, but `due_at` returned a past time while nothing was pending, so every frame requested another. In the real app that is an idle CPU burn.

**Fix:** `due_at` returns `None` unless the document is dirty and a save is pending.

**Rule:** Any timer feeding `request_repaint_after` returns `None` when idle; treat kittest `max_steps` as an idle-CPU canary.

#### Look at rendered output: tests that check pixels can't tell a moon from a blob

**Seen in:** hobby-os, paint-native (several times)

**What happened:** Vector symbols (padlock, moon, restart arrow) passed unit tests. Rendered to PNG and viewed, the moon and arrow were visibly wrong. In paint-native, a layout had to wrap in a ~300 px dock, which tests could not judge.

**Fix:** A throwaway `#[ignore]` test (or an env-driven screenshot mode: `Paint-native_SCREENSHOT=... timeout 60 ./paint-native`) writes a PNG in both themes; view it with the image-reading tool. Compute non-obvious geometry numerically outside the code.

**Rule:** For anything visual, render and inspect once before wiring it in.

### Files, data and correctness

#### Never overwrite a user's file in place: temp file, fsync, rename

**Seen in:** paint-native (once, applied to 8 write sites)

**What happened:** Save used `std::fs::write` directly over the user's file.

**What's beneath:** `fs::write` truncates first, then writes. A crash, full disk or lost mount in between leaves an empty or partial file: the user's only copy is gone. `rename` within one filesystem is atomic.

**Fix:** `write_atomic(path, bytes)`: temp file in the same directory, `sync_all`, rename over the target, remove the temp on failure. For background save, snapshot the document on the UI thread into a `Send` job and encode and write on a worker.

**Rule:** Every user-file write goes through an atomic helper.

#### Any cache in a serialiser needs a "cached == fresh" byte test

**Seen in:** paint-native (twice)

**What happened:** Incremental autosave cached encoded tile chunks. Later, a fully cached write still took 180 ms.

**What's beneath:** A deterministic encoder makes a cache hit indistinguishable from re-encoding, which is what lets you test it. The 180 ms was an uncached off-canvas scan, found by timing phases with temporary `Instant` probes (`perf` was not available); the first suspect was measured and ruled out.

**Fix:** A test that a cached write equals a fresh write byte for byte, and that a changed tile is re-encoded. Visit only tiles that extend outside the canvas.

**Rule:** Pin cache correctness with an equality test; measure phases before fixing the suspect.

#### Derive test tolerances from the maths, not from hope

**Seen in:** paint-native (once)

**What happened:** A ported Gaussian-feather test failed: "sigma 2: variance 4.666".

**What's beneath:** Three box blurs approximate a Gaussian. A box of width w has variance (w² − 1)/12, so integer radii can only hit a target variance within a quantisation step (here ±0.67). The tolerance was the model's own invention; upstream gave the same value.

**Fix:** `(sigma*sigma*0.1).max(1.0)`, plus a monotone-edge test.

**Rule:** When your own test fails and the upstream algorithm is identical, suspect the test first.

#### Determinism across native and wasm: keep `usize` out of randomness

**Seen in:** the Zig guide (several times; applies to any language)

**What happened:** Golden output differed between native and wasm builds of the same seeded shuffle; directory listings differed between filesystems.

**What's beneath:** `usize` is 64 bits natively and 32 on wasm32, so the random stream is consumed differently. Listing order and directory sizes are decided by the filesystem.

**Fix:** Draw `u32` values; sort names before printing; print `-` for directory sizes.

**Rule:** Golden output must depend only on the program's inputs.

### Servers and security (axum, sqlx, Postgres)

#### Give each DB integration test its own database with `#[sqlx::test]`

**Seen in:** private code-assistant server (several times)

**What happened:** Testing login, sessions, CSRF and audit against real Postgres without tests interfering.

**What's beneath:** A shared database makes tests order-dependent and flaky.

**Fix:** `#[sqlx::test]` creates a fresh database per test, runs migrations and drops it. Send requests in-process with `router.oneshot(request)` (tower `ServiceExt`), with no network port. Move shared helpers to `tests/common/mod.rs` with `#![allow(dead_code)]` on the second use.

**Rule:** One database per integration test; in-process requests for speed.

#### A negative test must fail for the reason you intend

**Seen in:** private code-assistant server (twice)

**What happened:** A test for `?limit=1;DROP TABLE users` failed with `http::Error(InvalidUri(InvalidUriChar))`.

**What's beneath:** `Request::builder().uri(...)` validates the URI; a raw space is illegal. The test never reached the server, so it tested the client library.

**Fix:** Percent-encode: `limit=1;DROP%20TABLE%20users`, and assert the server's status code.

**Rule:** Assert on the server's response in negative tests, not on "some error".

#### Validate the `Host` header on loopback services (DNS rebinding)

**Seen in:** private code-assistant server (once)

**What happened:** The local API on 127.0.0.1 accepted any `Host`.

**What's beneath:** Binding to loopback does not stop a browser. In DNS rebinding, an attacker's domain re-resolves to 127.0.0.1; the browser treats it as same-origin with the attacker's page and sends `Host: evil.example`. The attacker cannot forge `Host`.

**Fix:** An allowed-hosts setting defaulting to the bind address; middleware returns 403 for anything else. Test with `curl -H 'Host: evil.example'`.

**Rule:** Every localhost HTTP service with useful data needs a Host allowlist.

#### A bounded lockout tracker that fails closed is a global DoS

**Seen in:** private code-assistant server (once)

**What happened:** The login limiter held at most 10,000 usernames and refused all new ones when full. One failed login for each of 10,000 made-up names locked everyone out.

**What's beneath:** Bounding memory is necessary, but the "full" policy decides who pays. Fail-closed on a shared structure turns a per-account control into a service-wide denial.

**Fix:** Evict the oldest entry when full; add per-IP limits once a proxy passes real client IPs. A test inserts 10,001 names and checks a real user can still sign in.

**Rule:** For every bounded security cache, decide what "full" does and write a test that fills it.

**Working with the LLM:** The model presented options instead of silently changing auth behaviour.

#### Answer 404 for both "missing" and "forbidden", and audit the denial

**Seen in:** private code-assistant server, a multi-tenant Go API (across projects)

**What happened:** A repository API had to avoid revealing which repos exist.

**What's beneath:** 403 for "exists but forbidden" and 404 for "missing" lets an attacker enumerate names.

**Fix:** The same `404 {"error":"not_found"}` for both; log the denied attempt to an append-only audit table.

**Rule:** Authorisation failures on named resources look exactly like absence.

#### Bind approvals to exact bytes or versions; tokens may propose, never approve

**Seen in:** private code-assistant server (twice: cloud egress approval, task engine)

**What happened:** The product promise: nothing leaves the site, and no plan runs, without explicit human approval.

**What's beneath:** "Approve this request" means nothing if the payload, destination or plan can change between approval and use (TOCTOU), or if the client builds the payload, or if the same automation credential can approve its own request.

**Fix:** The server builds the payload and stores SHA-256 of destination plus body; approval names that digest (or the plan version read) and comes only from a console session, never an API token. At send time, recheck digest, destination, model allowlist and role; send the stored bytes once, no retry. DB checks refuse skipped states and deletes.

**Rule:** Approvals bind to an immutable version of what was shown, are enforced server-side, and are unavailable to automation credentials.

#### Protect "at least one admin" with row locks; split long jobs into begin/finish

**Seen in:** private code-assistant server (once)

**What happened:** Admin API design: concurrent "disable user" and "remove admin role" could leave zero admins; indexing takes minutes.

**What's beneath:** Two transactions each see another admin and both proceed (a write-skew race). Multi-minute work cannot run inside a request.

**Fix:** One query that `SELECT ... FOR UPDATE` locks the target and all enabled admins, then checks an admin remains. Indexing: a fast `begin` (validate, create the row, detect `Busy`) and a background `finish` with a status to poll; stale rows past a timeout are marked failed. Typed error enums per module map to fixed HTTP codes.

**Rule:** Check invariants that span rows under locks in the same transaction.

#### Tenant secrets: encrypt, never read back, validate on write, constrain targets

**Seen in:** collab-docs (once)

**What happened:** Workspace owners paste their own LLM API keys.

**Fix:** XChaCha20-Poly1305 with a key derived from the server secret and a random nonce per value; show only the last 4 characters; test the key with a tiny request before saving; settings name a provider enum, never a base URL (prevents SSRF); owner-only edit; an operator kill switch and a rate limit on key checks.

**Rule:** A tenant-supplied secret is write-only, validated on write, and only ever sent to a fixed set of hosts.

#### Multi-provider LLM support: abstract the conversation, not HTTP

**Seen in:** collab-docs, collab-notes (twice)

**What happened:** Adding OpenAI and Gemini beside Claude, and a tool-using "Ask your workspace".

**What's beneath:** Providers differ in turn format, tool-call shape and streaming. With tools, the SSE parser must rebuild whole content blocks, including tool input that arrives as partial JSON chunks, so the assistant turn can be sent back with tool results. Gemini rejects a bad key with `400 API_KEY_INVALID`, not 401. Authorisation must live inside each tool so the model cannot be prompted into reading pages the user cannot see.

**Fix:** A neutral turn model and one translator per provider; tool input that fails to parse becomes a refused value, never a panic; scripted fake provider servers in E2E tests plus one live check.

**Rule:** Never guess model IDs or API shapes; read the vendor's docs. Put ACLs inside retrieval tools.

#### Authorise at the unit the server sends: in CRDT sync, that is the document

**Seen in:** collab-notes (once)

**What happened:** A "Private" space lived inside the shared workspace folder doc, so every member's client received it.

**What's beneath:** In a CRDT sync system, a document is sent whole to each subscriber. Hiding a subtree in the UI cannot hide bytes the client already holds.

**Fix:** A private folder doc per member (owner column on the doc table); the server's `attach` refuses owned docs to others. Verified with two real accounts in a browser.

**Rule:** Put anything with different visibility into its own document and authorise at attach time.

#### Restart the dev server before blaming the code

**Seen in:** collab-docs (recurring across projects)

**What happened:** After an offline upload flushed, another device could not fetch the file: the server had stored it under a different id.

**What's beneath:** The running `cargo run` server predated the `?id=` support and generated its own id.

**Fix:** Correlate the browser request, the database row and file timestamps; restart and retest. Prefer a watcher such as cargo-watch.

**Rule:** When client and server disagree, suspect a stale process first.

### Porting and process

#### Map each Rust feature a port relies on to an explicit substitute

**Seen in:** web-framework-port (porting Rust to Zig; see chapter 05)

**What happened:** Upstream handlers take axum extractors like `Authenticated<User>` and use derive markers.

**Fix:** Extractors become fallible functions that return the value or an HTTP error; derives become comptime-checked declarations on the type. Then check every generic type-walker (validation, JSON) for the new wrapper types.

**Rule:** Write down the substitute for each trait, derive and extractor before porting the subsystem.

#### Keep vendored-code changes as numbered patch files with a changelog

**Seen in:** an office-suite project vendoring a Rust engine (several times)

**What happened:** Upstream had moved over a thousand commits ahead of the vendored copy.

**Fix:** After each change, `git diff --relative -- crates > patches/000N-name.patch`, check it reverse-applies, add a dated CHANGES.md entry, and run the vendor's own full suite and clippy.

**Rule:** Never edit vendored code without a patch file and a note.

#### Teaching code must be produced by the toolchain and re-checked by a script

**Seen in:** a Rust teaching series (recurring across the Go, Java, C# and Python series)

**What happened:** Writing beginner-to-advanced Rust posts with compiler errors as content.

**Fix:** Run every example before writing prose. A verifier checks each block is rustfmt-clean, passes clippy `-D warnings`, matches its "It prints" output, and that blocks marked `<!-- compile-error: E0507 -->` fail with that code and the quoted lines. Prove the verifier by mutating a post.

**Rule:** Never write a compiler error from memory; paste it from a real run with the toolchain version pinned.

#### Test default heuristics against a real project

**Seen in:** private code-assistant server (once)

**What happened:** Indexing a public Rust repo reported "skipped 2: excluded directory".

**What's beneath:** The default skip list treated `bin/` as build output, but in Cargo `src/bin/` holds binary crate sources.

**Fix:** Keep only names that are never source (`target`, `node_modules`, `.venv`).

**Rule:** Question every "skipped" count instead of reporting success.

## Checklist

- Read the first compiler error, fix it, rebuild; treat later E0277s as fallout.
- Fix borrow errors by separating decide from apply before reaching for `clone()` or `RefCell`.
- Bind temporaries with `let` before futures or iterators borrow them.
- Use `Box<dyn Error + Send + Sync>` in async code; use `join!` when you don't need a new task.
- Use `is_ok_and`/`matches!` instead of `== Ok(..)`.
- Check a crate's API in `~/.cargo/registry/src/*/<crate>-<version>` before writing against it.
- Run `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings` and `cargo test` before "done".
- Confirm a clippy fix preserves side effects.
- Restart builds after editing `Cargo.toml`; give concurrent cargo runs separate target dirs.
- Set `opt-level = 3` for slow crypto or codec crates in the dev profile.
- Change signatures first and let cargo list the call sites.
- Never byte-slice user text by a fixed count.
- Write user files atomically (temp, fsync, rename).
- Add a "cached == fresh" test to every serialiser cache.
- Dispatch buffered events before `poll()`; treat passed fds as shared open files.
- Call third-party HTTP APIs from Rust in Tauri apps; test preflight from every shipped origin.
- Render visual output to PNG and look at it.
- Use `#[sqlx::test]` for DB tests; assert the server's status in negative tests.
- Add a Host allowlist to localhost services.
- Return 404 for both missing and forbidden resources.
- Restart the dev server after server-side changes before testing in a browser.

## Rules for CLAUDE.md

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
