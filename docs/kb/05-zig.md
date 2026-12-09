# 05 · Zig

> This chapter collects what the team learned writing Zig on a moving dev toolchain (Zig 0.18-dev, "master") across web-framework-port (a Rust-to-Zig web framework port), hobby-os-zig (an OS userland and Wayland compositor port), zig-regex (a regex engine) and a Zig teaching guide.
>
> Zig is a hard language for an LLM for two reasons:
>
> 1. **Its rules changed fast** between 0.13 and 0.18, and the model's memory is mostly pre-0.18, so it writes code that no longer compiles. The compiler catches this class at once.
> 2. **Zig has no borrow checker and no destructors**, so the model ports Rust patterns that were safe under Rust's rules and become dangling pointers in Zig. This class only shows up in safe-mode tests, VM runs or production.
>
> If you understand comptime, lazy analysis, result locations and allocator ownership, you can read the model's Zig and see these bugs before they run.

## Mental models

### 1. The toolchain is newer than the model's memory
The team builds with Zig master (0.18-dev). The model's training data is mostly from 0.11 to 0.15. Many things it "knows" are now wrong: `ArrayList` is unmanaged (`.empty`, `append(gpa, x)`), I/O goes through `std.Io`, `main` can take `std.process.Init`, `std.builtin` became `std.lang`, `packed struct` became `bitpack struct(u8)`, `**` array repetition is gone, mixed-precedence operators need parentheses, and type info for structs and enums lists `field_names`/`field_types` instead of `.fields`. Blog posts and docs lag too.

```
 ground truth, in order:
   1. the compiler's error text  (often contains the fix: "use parentheses", "use this value: 0x...")
   2. the installed std source   $(zig env | grep lib_dir)/std/...   and doc/langref.html
   3. a 10-line probe program in the scratchpad
   4. ... model memory, blog posts, older docs   (do not trust)
```

Treat every Zig API the model writes from memory as a guess until the compiler accepts it.

### 2. Zig only checks code that something references (lazy analysis)
The Zig compiler does not type-check every function in a file. It starts from roots (`main`, exported symbols, `test` blocks) and analyses only what those reach. A function nobody calls is parsed but never semantically analysed, so a type error inside it stays hidden. "It compiles" means "the parts you used compile". A new module is not checked until a test or caller touches each public function. In newer std, `std.testing.refAllDeclsRecursive` is gone. You reference modules explicitly: `test { _ = @import("view/view.zig"); }`.

The same laziness is why declarations (not fields) are the right place for self-referential type computations in generics: a declaration is evaluated only when used, while a field type must be resolved to lay out the struct.

### 3. What comptime actually executes
Comptime is an interpreter inside the compiler. It runs ordinary Zig code on values known at compile time and bakes the results into the binary. Key facts:

- **Container-level `const` initialisers always run at comptime.** `const dvorak = Layout.parse(@embedFile("dvorak.layout"))` at file scope runs the whole parser in the compiler.
- **Function bodies run at runtime** unless called in a comptime context (`comptime f()`, a `comptime` parameter, a type position, or an `inline fn` whose arguments are comptime-known).
- **Comptime-known aggregates live in static memory.** `&.{1, 2, 3}` produced at comptime is a pointer into read-only data and lives forever. The same expression evaluated at runtime is a stack temporary that dies when the function returns.
- **Comptime has a branch budget** (1000 backward branches by default). Raise it with `@setEvalBranchQuota` near the heavy loop.
- **No heap at comptime.** Heap allocators do not work there. Heavy, allocating work (a regex compiler, a DFA builder) belongs in a build step that produces bytes, which comptime then only reads.
- **Comptime folding changes types.** If `o.table` is comptime-known, `o.table orelse x` folds to a non-optional, so a second `orelse` after it has nothing to unwrap.

### 4. No borrow checker: lifetimes are your job
Rust's borrow checker refuses code where a reference outlives its owner. Zig compiles that code. The usual ways it goes wrong:

```
  fn f(v: Value) ... switch (v) { .object => |*o| save(o) }   // pointer to f's stack copy of v
  fn lit(s) []const u8 { var buf: [N]u8 = ...; return buf[0..]; } // slice of f's own frame
  return &.{ ... }  (called at runtime)                            // pointer to a stack temporary
  actions borrow request.buf; request freed; actions run            // use-after-free
  s.role = .{ .b = .{ .x = s.role.a.x } }                         // reads s.role after its tag changed
```

When porting Rust, every function that returns something borrowed from an argument needs a manual lifetime check at each call site. Rust's lifetimes enforced an ordering that Zig will not.

### 5. Result location semantics
Zig builds a value directly in its destination. `s.role = .{ .xdg_surface = ... }` writes the new tag into `s.role` first and then evaluates the field initialisers. If an initialiser reads `s.role.popup`, it reads a union whose tag already changed. Safe builds catch this ("access of union field 'popup' while field 'xdg_surface' is active"). Unchecked builds read garbage. Copy what you need into a local before assigning.

### 6. Safe builds are a bug detector; learn their fingerprints
Debug and ReleaseSafe builds add checks: integer overflow traps, union tag checks, sentinel checks, bounds checks. The allocators poison memory:

| You see | It means |
|---|---|
| `0xAA` / `170` / `UUUUUUUU` | you read `undefined` or freed memory (safe builds fill it with 0xAA, which is "U" in ASCII) |
| `panic: integer overflow` on simple arithmetic | an integer type is narrower than you think (often from `@min`/`@max`) |
| `sentinel mismatch: expected 0, found 170` | you made a `[:0]` slice before writing the 0 |
| a test length like `16872320` | a slice whose pointer and length point into a dead stack frame |
| `General protection exception` inside `Allocator.free` | double free or free of a parent before its child |

Run tests with `std.testing.allocator` (leak and use-after-free detection) in a safe mode. Release-fast builds hide all of this.

### 7. Explicit everything
Zig makes you choose what other languages decide silently: which allocator owns memory (passed as a parameter, freed with the length), how signed division rounds (`@divTrunc`/`@divFloor`), which remainder you want (`@rem`/`@mod`), the width of every integer, which errors a function can return. Most "Zig is fussy" compile errors are the language asking you to make a decision C or Rust made for you. Make the decision on purpose; don't just silence the error.

## Lessons

### Toolchain drift (Zig 0.18-dev)

#### Read the installed std, not memory or blog posts

**Seen in:** web-framework-port, hobby-os-zig, zig-regex, the Zig guide (across every Zig project, many times)

**What happened:** A long run of compile errors from code written "as remembered": `build.zig.zon: invalid fingerprint: 0x0 ... use this value: 0x8e08...`, `no field or member function named 'pathFromRoot' in 'Build'`, `no field named 'fields' in struct 'lang.Type.Struct'`, `no field named 'decls'`, `no field named 'params'`, `std.fmt has no member named 'bufPrintZ'`, `expected 'bitpack', found 'packed'`, `Walker.deinit` signature mismatch, `Term.success()` no longer existing.

**What's beneath:** Zig master changes language rules and std between builds. Model knowledge stops at roughly 0.15. Specific changes the team hit:
- `ArrayList` is unmanaged: `var list: std.ArrayList(T) = .empty; try list.append(gpa, x);`.
- I/O goes through `std.Io`; directory walkers and many file calls take an `io` argument.
- `packed struct` is now `bitpack struct(u8)`; `ContainerLayout` is `.auto/.extern/.bitpack`. `zig fmt` rewrites it.
- `std.builtin` became `std.lang` (old name deprecated "to be removed after 0.17.0").
- Type info: `@typeInfo(T).@"struct"` has `field_names`/`field_types`; enums have `field_names`/`field_values`; fn info has `param_types` (each `?type`); struct info no longer lists `decls` (use `std.meta.declarations(T)`). `std.meta.fields` is deprecated.
- Types are built with `@Struct(.auto, null, &names, &types, &attrs)` instead of `@Type(.{ .@"struct" = ... })`.
- Renames: `std.mem.indexOfScalar` -> `findScalar`, `std.fmt.bufPrint` -> `std.mem.print`, `copyForwards` -> `@memmove`, `DebugAllocator` -> `SafeAllocator`, `bufPrintZ` removed, `Term.success` is a constant (`term.eql(.success)`).
- The package fingerprint in `build.zig.zon` is an identity Zig generates; take the value from the error.

**Fix:** `zig init` in a scratch directory to see current idioms. Grep the installed std for the name: `grep -rn "pub fn findScalar\|@Struct(" $(zig env lib_dir)/std`. Read `std/lang.zig` for the current `Type` shape. Grep for the `Deprecated` doc comments to find new names.

**Rule:** On a dev Zig toolchain, the installed std source is the spec. Never write an API from memory without confirming it there.

**Working with the LLM:** The model said plainly that its Zig is pre-0.18 and grepped std before writing. When spawning parallel subagents, front-load the key facts into each prompt ("ArrayList is unmanaged, I/O uses std.Io, use @splat not **, parenthesise mixed operators, no shadowing"). This stopped each agent from rediscovering the same errors.

#### Mixed-precedence operators are now a compile error; parenthesise in one sweep

**Seen in:** hobby-os-zig (png, canvas, ttf, apps, term), web-framework-port, the Zig guide (many times)

**What happened:** `error: ambiguous operator precedence with operators ... << ... | ...; use parentheses to disambiguate`, with a note: "in zig 0.17.x, this was evaluated as (... << ...) | ...". The same for `>> &`, `% /`, `a * b % c`, `x orelse 1 > 0`, and `x catch ... orelse ...`.

**What's beneath:** Precedence between bit operators, arithmetic, comparisons and `orelse`/`catch` differs between C, Rust and Zig. That difference is a classic source of porting bugs. Zig 0.18 stopped picking a winner silently and made the mix an error. The note tells you how the old compiler parsed it, so you can keep the old meaning if it was right.

**Fix:** `(a << 24) | (r << 16) | (g << 8) | b`, `((p >> 16) & 0xff)`, `cube[(n / 6) % 6]`, `(x orelse 1) > 0`. For `x > f() orelse return null`, hoist: `const end = f() orelse return null; if (x > end) ...`. For `catch |e| switch ... orelse continue`, bind the catch result to a name first.

**Rule:** When porting C or Rust to Zig, grep for `<< .* |`, `>> \d+ &`, `% .* \*`, `/ .* %` and `orelse` next to comparisons, and fix them all before the first compile.

**Working with the LLM:** The model kept writing C-style unparenthesised expressions module after module. Each compile cycle cost about a minute. A grep sweep before compiling saves several cycles. Check that your sweep regex also matches after `(`.

#### Array repetition `**` is gone; use `@splat`

**Seen in:** web-framework-port, hobby-os-zig, zig-regex, the Zig guide (several times)

**What happened:** `[_]u8{0} ** 10`, `"secret " ** 8` and `[_]bool{false} ** 256` failed with `binary operator '*' has whitespace on one side, but not the other`.

**What's beneath:** The dev build removed the `**` repetition operator. The error message is misleading because the parser now reads `**` as two `*` tokens. `++` (concatenation) still exists but works only on comptime-known operands.

**Fix:** `const zeros: [10]u8 = @splat(0);`, `&@as([33]u8, @splat('a'))`. Spell out short literals. Build runtime strings with a writer or `std.mem.print`.

**Rule:** Use `@splat` for repeated arrays; `++` only at comptime.

**Working with the LLM:** "I used `**` again by mistake" appeared several times in one session. Old habits return; the compile gate is what catches them.

#### Zig forbids shadowing any declaration in scope

**Seen in:** web-framework-port, hobby-os-zig, the Zig guide (in nearly every new module)

**What happened:** `function parameter shadows declaration of 'router'`, `local variable shadows declaration of 'events'`, `capture shadows declaration of 'target'`, `ambiguous reference` for `json` inside a struct that has a `json` method, `duplicate struct member name 'made'` (a field and a function with the same name).

**What's beneath:** Zig does not allow a parameter, local, or capture to have the same name as any declaration visible from that point. That includes top-level functions in the same file, methods of the struct you are in, and nested container declarations. A struct's fields and its declarations share one namespace. Rust allows all of this, so a direct port trips on it constantly. Keywords also bite: `and` and `packed` cannot be identifiers, so a fluent `and()` method became `also()`.

**Fix:** Rename the local (`r`, `px`, `the_events`) or rename the function to a verb phrase (`uevents` -> `readUevents`, `word` -> `printWord`). Give globals distinctive names (`the_disk`). When a nested type clashes with a module-level name, move it to its own file (`redis/manager.zig`).

**Rule:** Name functions as verbs and values as nouns; never name a param or local after a declaration in the same file.

**Working with the LLM:** The model made this mistake in almost every new module ("Shadowing again"). Put the rule in CLAUDE.md or AGENTS.md.

#### Smaller strictness rules that 0.15-era code hits

**Seen in:** web-framework-port, hobby-os-zig, the Zig guide (many times)

**What happened:** `redundant comptime keyword in already comptime scope`; `pointless discard of local constant` (`_ = x;` after x was used); an error value discarded with `_ =`; `documentation comments cannot be attached to tests`; `index syntax required to access runtime-known slice` for `vector.* = .{...}`; `expected type '*T', found '*const T'` for `&try f()`.

**What's beneath:** The dev compiler tightened several rules. Errors cannot be silently discarded. `///` doc comments go only on declarations. A slice cannot be assigned through `.*`. The address of a temporary is `*const`.

**Fix:** Delete redundant `comptime`. Use `_ = @intFromError(err)` when you really mean to drop an error. Use `//` above tests. Use `@memcpy(vector, &[_]f32{...})`. Make read-only parameters `*const T`.

**Rule:** Keep a running "0.18 rules" list in AGENTS.md; every new error type seen goes there.

#### `main` receives `std.process.Init` ("juicy main")

**Seen in:** hobby-os-zig (once)

**What happened:** The first programs needed to know how args, env, allocator and `Io` reach `main`.

**What's beneath:** `start.zig` inspects `@typeInfo(@TypeOf(root.main))` at comptime. With zero parameters it calls `main()`. With `std.process.Init.Minimal` it passes args and environment. With `std.process.Init` it also sets up a process-lifetime `arena`, a `gpa` (with leak checks in safe builds) and a default `io`. Programs that need nothing pay nothing.

**Fix:** `pub fn main(init: std.process.Init) !void { const gpa = init.gpa; const io = init.io; var it = init.minimal.args.iterate(); ... }`

**Rule:** Take `std.process.Init` in `main` and pass `gpa` and `io` down explicitly; don't create global allocators.

#### Answer language questions with a tiny probe before designing around them

**Seen in:** web-framework-port, hobby-os-zig, the Zig guide (a few times)

**What happened:** An API wanted `value(flag)` to return a typed value for a flag type and JSON otherwise. Nobody knew whether a return type that depends on an `anytype` argument compiles on the dev compiler. In another case, an `ArrayList` growth estimate from memory was wrong.

**What's beneath:** On a moving toolchain, memory of language rules and library policies is unreliable. Finding out after writing a whole module costs a rewrite.

**Fix:** Write a 10-line file in the scratchpad and compile it. Confirmed: `fn value(self, flag: anytype) anyerror!(if (@TypeOf(flag) == type) Spec(flag).Value else Json)`. For library numbers (master's ArrayList grows by `minimum + minimum/2 + cache_line/@sizeOf(T)`), call the real function in a probe and print.

**Rule:** When a design depends on an uncertain language feature or library policy, test that one thing first.

#### Update the local toolchain before trusting a green local run

**Seen in:** the Zig guide (several times)

**What happened:** The local Zig was about 600 commits behind master. CI downloads a fresh master each run. After updating, `zig build verify` failed on `packed`, `Walker.deinit` and `Term.success`.

**What's beneath:** When local and CI toolchains can differ, a local pass proves only that the old compiler accepted the code.

**Fix:** Update locally, run the full snippet gate, fix code with `sed`, and also fix the prose and comments that name the changed construct (but leave plain-English uses like "packed bytes"). Watch CI after pushing.

**Rule:** On Zig master, pin or update the local compiler to match CI before calling work done.

### Lazy analysis and the build system

#### "It compiles" means little until a test calls the code

**Seen in:** web-framework-port (several times)

**What happened:** New modules (a view layer, Inertia support) "compiled", but type errors appeared only when tests started calling them.

**What's beneath:** See mental model 2. Unreferenced functions are never analysed.

**Fix:** In the root test file: `test { _ = @import("view/view.zig"); _ = http.status; }`. Write an integration test for each new module right away.

**Rule:** A Zig module is not done until a test touches each public function.

**Working with the LLM:** When the model reports "build passes" for new Zig code, ask which tests reference it.

#### Environment variables are not part of the build cache key

**Seen in:** web-framework-port (several times)

**What happened:** `LARAVEL_TEST_DATABASE=postgres zig build test` reported `cached` and never ran against PostgreSQL. A first fix (mark the run step `has_side_effects` when the env var is set) seemed to work, was recorded as knowledge, and then stopped working.

**What's beneath:** `std.Build.Step.Run` hashes the binary and declared inputs, not the inherited environment. On 0.18-dev the configure phase (`build.zig` itself) is also cached, so an `if (env var set)` check inside `build.zig` runs once and is not re-evaluated when the environment changes.

**Fix:** Run env-dependent suites with `zig build test --summary all --cache-poison=poisoned` (found in `zig build --help`), or run the emitted test binary directly. Document the flag next to the env vars. Better: pass the choice as a `-D` build option, which is part of the cache key.

**Rule:** Never rely on env vars for build cache invalidation; use build options or poison the cache.

**Working with the LLM:** The first fix looked right on one run. Re-verify any cache-related fix on a clean second run before recording it as a learning.

#### Non-Zig files wired as modules must be read with `@embedFile`

**Seen in:** hobby-os-zig (several times)

**What happened:** `error: root file of module 'open.conf' is not a Zig or ZON file`, with the note "use '@embedFile' to read the contents".

**What's beneath:** The build registered shipped data files (configs, keyboard layouts, `.desktop` files) as named modules so tests check the files that really ship. `@import` works only for `.zig`/`.zon` roots. `@embedFile` can name any module and returns the bytes as a comptime `*const [N:0]u8`.

**Fix:** In build.zig, `mod.addAnonymousImport("open.conf", .{ .root_source_file = b.path("rootfs/usr/share/hos/open.conf") })`; in code, `@embedFile("open.conf")`.

**Rule:** To test the config you ship, wire it in as a module and embed it; never copy it into the test.

#### `usize` depends on the target: compile for every target you ship

**Seen in:** the Zig guide (several times)

**What happened:** `for (0..ticks)` with `ticks: u64` worked natively and failed on wasm32 with `expected type 'usize', found 'u64'`. A seeded `std.Random.shuffle` gave different permutations natively and in the browser.

**What's beneath:** `usize` is 64 bits on x86_64 and 32 bits on wasm32. Range loops need `usize`. `shuffle` draws `usize` indices, so the same seed consumes the random stream differently on each target.

**Fix:** Use `u32` or `usize` loop bounds. Write the shuffle by hand with `u32` draws when output must match across targets. Keep filesystem-decided data (listing order, directory sizes, timestamps) out of golden output.

**Rule:** Build and run golden tests on every target (native and wasm); keep target-sized integers out of anything that must be deterministic.

#### Fuzz each target alone, and treat "exit 0 with no report" as inconclusive

**Seen in:** zig-regex (once)

**What happened:** `zig build test --fuzz=100K` ran the parser target (~835,000 runs, 23% coverage) and then printed `failed command: ...` with exit 0, no crash file and no report for the engine target.

**What's beneath:** The dev fuzzer apparently stops when one build contains several fuzz targets (unverified beyond this case; the engine target alone ran 103,249 times cleanly). Separately, the engine target's input format ("valid pattern, NUL, haystack") rejected most random bytes at the first validity check, so the coverage-guided fuzzer rarely reached the engines.

**Fix:** Extract one target into a scratch build and fuzz it alone. Check the crash directory's timestamps. Avoid hard `timeout`s that cut runs. Build structured inputs (choose atoms and assemble a pattern) instead of raw bytes.

**Rule:** Report fuzzing as runs, coverage and unique inputs per target; a run without a report is not a clean run.

**Working with the LLM:** The model refused to tick "fuzzing done" until a run finished clean. That is the right standard.

### Comptime

#### A file-level `const x = parse(...)` runs the parser in the compiler

**Seen in:** hobby-os-zig (once)

**What happened:** `const dvorak: Layout = .parse(@embedFile("dvorak.layout"), null);` at file scope failed with `evaluation exceeded 1000 backwards branches`.

**What's beneath:** Container-level constant initialisers are always evaluated at comptime (mental model 3). A full parser in the comptime interpreter uses up the branch quota and slows the build.

**Fix:** Make it a function: `fn dvorak() Layout { return .parse(@embedFile("dvorak.layout"), null); }`. The bytes are still embedded; parsing happens at runtime.

**Rule:** At file scope, keep `const` initialisers small; put heavy work in functions.

#### "Function called at runtime cannot return value at comptime"; raise the branch quota on purpose

**Seen in:** hobby-os-zig (several times)

**What happened:** Test helpers such as `fn hexBytes(comptime n, comptime text) [n]u8 { comptime { ...; return out; } }` failed with that error. Later, a layout parser called at comptime hit `evaluation exceeded 1000 backwards branches`.

**What's beneath:** A `return` inside a `comptime {}` block tries to return from the runtime function during compilation, which Zig does not allow. The correct shape computes a value in a comptime *expression* and returns it normally. The branch quota is a per-evaluation budget so comptime cannot loop forever.

**Fix:**
```zig
const bytes = comptime blk: {
    @setEvalBranchQuota(10_000);
    var out: [n]u8 = undefined;
    _ = std.fmt.hexToBytes(&out, text) catch @compileError("not hex: " ++ text);
    break :blk out;
};
return bytes;
```

**Rule:** Use `const x = comptime blk: { ... break :blk v; }`, never `return` inside `comptime {}`; put `@setEvalBranchQuota` next to the loop that needs it.

#### For "comptime" specialisation, generate data in a build step and let comptime only read it

**Seen in:** zig-regex (once)

**What happened:** The roadmap said "compile a regex at Zig compile time into a specialised matcher". The parser, NFA compiler and determiniser all need an allocator.

**What's beneath:** Heap allocators do not work at comptime, and running a full regex compiler in the comptime interpreter would be very slow. A DFA, though, is just tables.

**Fix:** A build tool compiles the pattern to a serialised dense DFA file (wired with `addDfaRegex` in build.zig). `comptimeRegex(@embedFile(...))` validates the bytes at comptime and turns every scalar (stride, state bounds, class map) into a constant, producing a type that searches with no allocation. The zero-copy loader checks length (`error.Truncated`), alignment (`error.Misaligned`) and every header field and table bound before any `@ptrCast(@alignCast(...))`, with a test that corrupts the bytes.

**Rule:** Do allocating work at build time; at comptime, only validate and constant-fold. Any zero-copy loader validates alignment, length and every index first.

**Working with the LLM:** The model told the user plainly that the pattern is not compiled inside the Zig compiler, instead of letting the feature name overclaim.

#### Comptime reflection replaces macros; keep self-referential types in declarations

**Seen in:** web-framework-port (once, but the basis of the whole ORM)

**What happened:** Porting Eloquent-style models (upstream uses a Rust `#[model]` macro). `Model(User)` derives table name, key and timestamps from a plain struct. A field that called `@typeInfo` on a self-referential optional failed with "depends on itself".

**What's beneath:** To lay out a struct, the compiler must resolve every field type. If a field's type depends on the struct being defined, that is a cycle. Declarations are lazy, so the same computation placed in a `pub const` or `fn` is resolved only when used, after the struct exists. Comptime reflection gives macro-like code generation with ordinary type checking: `create` with a missing required field fails to compile with a list of all missing fields.

**Fix:** Put self-referencing type computation in declarations; keep fields type-erased where needed (`?*const anyopaque`). Write `x orelse (a ++ b)`, not `x orelse a ++ b`. Format strings must be comptime-known.

**Rule:** In Zig generics, compute self-referential types in declarations, not field types.

#### `orelse` chains fold at comptime; parenthesise them

**Seen in:** web-framework-port (a few times; three sites had the same latent bug)

**What happened:** `.pivot = o.table orelse joinTable(o) orelse pivotName(...)` gave `expected optional type, found '[]const u8'`.

**What's beneath:** When `o.table` is comptime-known and non-null, the first `orelse` folds away and yields a plain `[]const u8`. The second `orelse` then has no optional to unwrap. Inside comptime, also prefer `if (comptime x == null) return null; const o = comptime x.?;` over `orelse return`.

**Fix:** `o.table orelse (joinTable(o) orelse pivotName(...))`. Then grep for sibling chains.

**Rule:** Parenthesise `orelse` chains whose operands mix comptime and runtime values.

#### A runtime enum tag cannot become a union with payloads; compare unions with `std.meta`

**Seen in:** web-framework-port, hobby-os-zig (several times)

**What happened:** `error: runtime coercion from enum '...tag_type' to union 'Robots'` (the union had a field `max_snippet: i32`). Separately, `operator == not allowed for type 'windows.Part'`.

**What's beneath:** An enum literal coerces to a tagged union only if the matching field is `void` and the value is comptime-known. A runtime tag of a union with payload fields has no payload to fill in. `==` works on enums and on unions with no payloads only; for payload unions, equality is not defined by the language.

**Fix:** Accept `@TypeOf(.enum_literal)` at comptime, or build the union explicitly. Compare with `std.meta.eql(a, b)`, or `std.meta.activeTag(x) == .maximise` when only the tag matters.

**Rule:** Build unions explicitly from runtime values; compare payload unions with `std.meta.eql` or a switch.

#### An enum tag passed through `anytype` is not the union value

**Seen in:** web-framework-port (once)

**What happened:** Released queue jobs were never reserved again. `reserved_at` held the text `"null"`, not SQL NULL.

**What's beneath:** `.{ .reserved_at = db.Value.null }` passed the enum literal (the union's void tag) through `anytype`. `Value.from` saw an enum-literal type, not a `Value`, and formatted it as text. `anytype` accepts anything, so the mistake is invisible to the compiler unless the receiver checks.

**Fix:** Pass a plain `null`, which `Value.from` maps to SQL NULL. Make `Value.from` reject enum-literal types with `@compileError`.

**Rule:** In `anytype` APIs, pass the language's own value (`null`), and make the receiver reject types it does not mean to accept.

#### Recursive functions need explicit error sets

**Seen in:** web-framework-port (once)

**What happened:** Queue batch functions that call each other (a batch in a chain in a batch) failed with a dependency loop.

**What's beneath:** Zig infers `!T` error sets by analysing the body. With mutual recursion, each function's error set depends on the other's, which the compiler cannot resolve.

**Fix:** Give the functions in the cycle an explicit `anyerror!T` or a named error set.

**Rule:** Any recursive or mutually recursive Zig function gets an explicit error set.

#### Wrapping a function breaks function-pointer identity

**Seen in:** web-framework-port (once)

**What happened:** A seeder ran twice although each seeder should run once per run.

**What's beneath:** `discover` wrapped each seeder in a newly generated function. The "already ran" check compared the wrapper's pointer with the original's, so it never matched.

**Fix:** Store the original function pointer next to the wrapper and use it as the identity key.

**Rule:** If you dedupe by function pointer, never key on a generated wrapper.

### Memory, lifetimes and ownership

#### A pointer captured from a by-value parameter dangles

**Seen in:** web-framework-port (once; related to several other lifetime bugs below)

**What happened:** Template engine tests crashed four times inside `array_hash_map.hashString`.

**What's beneath:** `fromJson(value: json.Value)` takes the value by copy. `switch (value) { .object => |*o| ... }` captures a pointer to that stack copy. The copy dies when the function returns, and the stored pointer then points at reused stack.

**Fix:** Store the `json.ObjectMap` by value. An unmanaged map is a small header plus a pointer to storage; a copy shares the same storage, which lives as long as the arena that owns it.

**Rule:** Never keep a pointer captured from a by-value parameter past the call; take `*const T` or copy the value.

#### Never return a pointer or slice into the current stack frame

**Seen in:** web-framework-port, hobby-os-zig (twice, both hard to find)

**What happened:** (1) A CORS test failed only for one origin, though the regex engine matched correctly in isolation. `originPattern(...)` was called at runtime inside the config, and its `&.{...}` (the compiled program) lived in that call's frame. (2) Parser tests failed with `Slice len not the same, expected 16872320, found 4`, then a segfault at address `0x8`. A helper `fn lit(s: []const u8) Word` returned a slice of a local array.

**What's beneath:** See mental model 3. A literal aggregate evaluated at comptime is placed in static memory; the same literal evaluated at runtime is a stack temporary. Whether `&.{...}` is safe depends on *when* the call runs, which the call site decides. Rust's borrow checker would refuse both helpers; Zig does not check.

**Fix:** Make the constructor `inline fn` (results stay comptime-known and static), or take `comptime s: []const u8`, or allocate, or write into a caller's buffer.

**Rule:** A function returning a pointer to a literal or local is safe only if the call is comptime. A huge or random length in a failing test means a dangling slice.

**Working with the LLM:** "Works in isolation, fails in place" is the signature of a lifetime bug. Ask the model "where does this memory live, and who frees it?" for every returned pointer.

#### Assigning a tagged union from its own payload changes the tag first

**Seen in:** hobby-os-zig (once; added to the port's trap list)

**What happened:** `panic: access of union field 'toplevel' while field 'xdg_surface' is active` from `s.role = .{ .xdg_surface = .{ .xdg_surface = s.role.popup.xdg_surface } };`

**What's beneath:** Result location semantics (mental model 5). Zig writes the new tag into `s.role`, then evaluates the initialiser that reads `s.role.popup`. Safe mode catches the wrong-field read; release-fast would read garbage.

**Fix:** `const xs = s.role.popup.xdg_surface; s.role = .{ .xdg_surface = .{ .xdg_surface = xs } };` Fix every instance in the file.

**Rule:** Never build a value in place from fields of the variable you are assigning to; copy into locals first.

#### `defer` runs in reverse order: free children before parents

**Seen in:** hobby-os-zig (once)

**What happened:** `General protection exception` in `memsetSmallPowerOf2`, called from `Allocator.free`.

**What's beneath:** The code had `defer gpa.free(app.exec[0]); defer gpa.free(app.exec);`. Defers run last-in, first-out, so the outer array was freed first, and then `app.exec[0]` was read from freed memory. Safe builds poison freed memory, so the latent bug became a crash.

**Fix:** Write each `defer` right after the allocation it releases. LIFO then frees children before parents: `defer gpa.free(app.exec); defer gpa.free(app.exec[0]);`

**Rule:** Put each `defer free` directly after its allocation; test with `std.testing.allocator` and a `FailingAllocator` sweep.

#### Write the sentinel before you make a `[:0]` slice

**Seen in:** hobby-os-zig (once; found only in the full VM run)

**What happened:** In the VM, the admin daemon panicked after every request: `sentinel mismatch: expected 0, found 170`. The visible symptom was different: "no recovery code shown", then "wrong password" over and over. Unit tests had passed.

**What's beneath:** `buf[used..][0..s.len :0]` checks *at creation time* that `buf[used + s.len] == 0`. The buffer was `undefined`, which safe builds fill with 0xAA (170). The code wrote the 0 after making the slice.

**Fix:** `@memcpy(buf[used..][0..s.len], s); buf[used + s.len] = 0; return buf[used..][0..s.len :0];`

**Rule:** Write the terminator, then slice. A panic showing 170 or 0xAA means you read `undefined` memory.

**Working with the LLM:** The serial log held the real panic behind a misleading test symptom. Read raw logs, not just the test verdict.

#### Don't free a buffer that a running handler still borrows

**Seen in:** hobby-os-zig (twice; one explained two earlier "flaky" failures)

**What happened:** (1) In review, the Wayland server's `lost()` (called on out-of-memory) freed `c.input`, but request arguments are slices into `c.input`, and `lost()` can run inside a handler that holds them. (2) In the fast VM test, the terminal and panel sometimes died: `Segmentation fault`, then floods of `leaked ...` errors. A clipboard `send` action held the reader's `mime` slice, which pointed into a request buffer that the server freed before running the actions.

**What's beneath:** A non-owning slice in a returned action list outlived its backing buffer. The Rust original's lifetimes had forced the right order; the Zig port lost that guarantee silently.

**Fix:** (1) `lost()` only sets `dead = true`; the outer loop frees the buffer when no handler runs. (2) Run the actions before freeing the request. A socketpair unit test proved the bug: with the old order restored (`git stash`), the test printed `UUUUUUUU...` (freed-memory poison) where `text/plain;charset=utf-8` was expected.

**Rule:** In a dispatch loop, error paths mark state and the loop frees later. When porting Rust, check every returned value that borrows from an argument.

**Working with the LLM:** The model refused to call the failures a host-load flake and found the first crash in the serial log. A review pass asking "what borrows this buffer?" works well for Zig.

#### Check whether std types point into each other before returning them by value

**Seen in:** web-framework-port (once)

**What happened:** Adding streaming to the HTTP client. `std.http.Client.Response` holds a pointer to its `Request`. Returning the request by value moved it and left the response's pointer dangling.

**What's beneath:** Zig structs can be self-referential or cross-referential, and moving (copying) them does not fix up internal pointers. Rust prevents moving such values (`Pin`); Zig does not.

**Fix:** Allocate the request and response together in an arena-allocated struct with a stable address, and return a pointer.

**Rule:** Before returning a std type by value, check whether something else points into it.

#### Only reinterpret `extern` or `packed`/`bitpack` structs

**Seen in:** web-framework-port, hobby-os-zig (twice)

**What happened:** A slice of journal entries was `@ptrCast` to `[]StepInfo` because the fields looked the same. Separately, `@bitCast` from `sockaddr_in` to `sockaddr` failed to compile.

**What's beneath:** Zig does not guarantee field order or padding for plain (`auto`) structs; the compiler may reorder fields. Two structs with "the same" fields can lay out differently. `@bitCast` requires equal sizes.

**Fix:** Allocate a new slice and copy fields. For byte reinterpretation of different-sized types: `std.mem.bytesToValue(linux.sockaddr, std.mem.asBytes(&in))`. Declare ABI structs as `extern struct` and assert sizes: `comptime std.debug.assert(@sizeOf(T) == N)`.

**Rule:** `@ptrCast` only between `extern` or bitpack structs; assert ABI struct sizes at comptime.

#### Long-lived caches must not store per-call resources

**Seen in:** web-framework-port (once)

**What happened:** A template cache's first version stored an `Io`, but the application has none at create time; each call gets its own `io`. The refactor also made a missing included template report the wrong file and line.

**What's beneath:** In the new std, `Io` is a per-call capability passed explicitly. Capturing it in a long-lived structure ties the structure to one call's lifetime. Moving parse allocations to a cache arena also changed which context reported errors.

**Fix:** Give the parser its own arena field for cache entries, take `io` from each render, and skip the cache when there is none. Test both cache modes and the error messages that pass through.

**Rule:** Long-lived structures take per-call resources (`io`, request allocators) as arguments and never store them.

#### Allocator internals: sized free, bump, free list, slab

**Seen in:** the Zig guide (once)

**What happened:** Writing three allocators against the real `std.mem.Allocator` vtable (`alloc`, `resize`, `remap`, `free`) and running an `ArrayList` on each.

**What's beneath:** Zig's `free` receives the slice, so the allocator knows the length. A free-list allocator therefore needs no header on live blocks, unlike C's `malloc`. A bump allocator can only grow or free the last block; an ArrayList grows in place while it is last and must move once something else is allocated. A slab keeps its free list inside free slots. `ArrayList` calls `remap`, not `resize`. `SafeAllocator` panics on any size mismatch at free.

**Fix:** Print real numbers from the library in a probe rather than reasoning from memory.

**Rule:** Pass the exact slice you allocated to `free`; the length is part of the contract.

#### Rust `Drop` becomes an explicit `deinit` that the caller defers

**Seen in:** web-framework-port (once; part of a wider porting pattern)

**What happened:** Upstream ends an unfinished progress bar in `Drop` with "Cancelled: {message}". Zig has no destructors.

**What's beneath:** RAII cleanup runs automatically on every exit path in Rust. In Zig, the caller must write `defer x.deinit()`; if it forgets, nothing happens.

**Fix:** `deinit()` does the Drop work. Every doc example shows `var p = console.progress(...); defer p.deinit();`. A test checks that an early error return prints "Cancelled".

**Rule:** When porting from RAII languages, list each `Drop` impl, give it a `deinit`, show `defer` in every example and test the early-exit path.

### Integers and arithmetic

#### `@min`/`@max` with a constant narrows the result type

**Seen in:** hobby-os-zig (canvas: three bugs in one module; fake touchpad: a runtime panic only an end-to-end test reached)

**What happened:** `panic: integer overflow` in `fillRoundRect(-500, -500, 30, 30, 8, ink)`. Later, `hos-fake-touchpad move 20 0` panicked and the USB test's recorded input was empty.

**What's beneath:** Zig's `@min(w, 1 << 20)` returns the smallest integer type that can hold every possible result. Since the result is at most 2^20, its type is `u21`. `@min(x, 50)` is a `u6` (max 63). Arithmetic on that narrow type stays narrow, so `@min(x, 50) * 5` overflows for any stroke over 12. Rust's `min` keeps the input type, so a port changes semantics without any compile error.

**Fix:** `const r: u32 = @min(w, max_side);` or widen before arithmetic: `@as(i32, @min(...)) * 5`. Then grep the whole tree: `@(min|max)\(.*\)\s*[*+<]`.

**Rule:** Treat `@min`/`@max` with a constant as a narrowing cast; give the result an explicit type.

**Working with the LLM:** Porting Rust tests that feed absurd sizes exposed these bugs. Keep edge-size tests when porting.

#### Signed division and remainder need an explicit rounding choice

**Seen in:** web-framework-port, hobby-os-zig (twice)

**What happened:** `remainder division with 'i64' and 'comptime_int': signed integers and floats must use @rem or @mod`; `division with 'i128' and 'u32': signed integers must use @divTrunc, @divFloor, @divCeil, or @divExact`.

**What's beneath:** For negative numbers, truncating and flooring give different answers (`-7 / 2` is -3 or -4; `-7 % 3` is -1 or 2). C picks truncation silently, Python picks floor. Zig makes you choose. Calendar maths and pixel coordinates usually want floor.

**Fix:** `@mod(@as(i64, month) + 9, 12)`; `@divFloor(x, tile)`. Cast both operands to the same signed type first.

**Rule:** For modular or coordinate arithmetic on signed values, use `@mod` and `@divFloor`.

#### `@sizeOf` is storage size; use `@bitSizeOf` for wire byte counts

**Seen in:** web-framework-port (once)

**What happened:** MySQL packet code that read 3-byte lengths using `@sizeOf(u24)` failed.

**What's beneath:** `@sizeOf` returns the ABI size including alignment padding. A `u24` is stored in 4 bytes. The wire format uses exactly 3.

**Fix:** `const n = @divExact(@bitSizeOf(T), 8);` and `std.mem.readInt(u24, bytes[0..3], .little)`.

**Rule:** Derive wire byte counts from `@bitSizeOf`, never `@sizeOf`.

#### Integer widths are explicit everywhere: literals, optionals, shifts

**Seen in:** hobby-os-zig (several times)

**What happened:** `4 -% 0x20` on literals was rejected; `expected type '?usize', found '?u32'`; `type 'u3' cannot represent integer value '16'` for a shift amount.

**What's beneath:** (1) Wrapping operators need a fixed width; `comptime_int` is unbounded, so there is nothing to wrap at. (2) Coercion happens one level deep: `u32` -> `usize` is fine, but `?u32` -> `?usize` is not. (3) A shift amount must be `std.math.Log2Int(T)` (a `u5` for `u32`); a loop variable inferred too small cannot hold the count.

**Fix:** `@as(u16, 4) -% 0x20`; unwrap before widening (`if (x) |v| @as(usize, v) else null`); give loop variables a proper type.

**Rule:** Give literals a type before wrapping maths, unwrap optionals before widening, and type shift amounts as `Log2Int(T)`.

#### Zero-padding a signed integer prints a sign

**Seen in:** hobby-os-zig (once)

**What happened:** A clock test expected `00:00` and got `+0:+0`.

**What's beneath:** Zig's formatter adds an explicit `+` when zero-padding a signed integer. `@divTrunc` on `i64` seconds gave signed hours and minutes.

**Fix:** After checking the range, `@intCast` each field to `u8`/`u32`, then `{d:0>2}`.

**Rule:** Format clock, date and hex fields from unsigned types.

#### Fix float "noise" at display time, not by switching to decimal

**Seen in:** olap-engine (once, across the .NET, Go and Zig ports)

**What happened:** The cube grid showed `21.599999999999998` for 18 × 1.2. The user asked whether to switch to decimal.

**What's beneath:** All three engines compute in IEEE-754 doubles. 21.6 has no exact binary form; the stored double is the nearest one. A shortest-round-trip printer shows every binary digit. A double reliably holds about 15 significant decimal digits; digits 16 and 17 are representation noise. Decimal would not remove rounding (1/3, SQRT, EXP still round), would be much slower, has no Zig std equivalent, and would make three ports harder to keep identical.

**Fix:** Store full precision. Display at 15 significant digits in every port (Zig `num.display`), with contract checks (`10*0.07` shows `0.7`). Round explicitly only where business rules require it.

**Rule:** Store doubles at full precision; display at 15 significant digits or fewer; round on purpose where money rules say so.

**Working with the LLM:** The model checked how values are stored before answering and pushed back on "use decimal" with reasons.

### Control flow, optionals and errors

#### Brace loop bodies when an `else` follows: `for`/`while` have their own `else`

**Seen in:** web-framework-port (3+ times in one session), hobby-os-zig (once)

**What happened:** (1) PostgreSQL rejected `insert into "qb_users" ("email","name","votes","votes")` while SQLite accepted it. (2) A cache store's `putMany` inserted nothing; a query parser never appended. (3) A clipboard test expected `offer 1 #0 none` and got `offer 1 #0`.

**What's beneath:** In Zig, `for` and `while` take an `else` that runs when the loop finishes without `break`. Without braces, the parser attaches `else` to the nearest construct that accepts one.
- `for (items) |*m| if (eq) { m.* = v; break; } else try append(v);` binds `else` to the `if`, so it appends for every non-matching element. Intended: `for (items) |*m| { if (eq) { m.* = v; break; } } else try append(v);`
- `if (x.mimes) |ms| for (ms) |m| print(m) else writeAll(" none");` binds `else` to the `for`. Intended: `if (x.mimes) |ms| { for (ms) |m| print(m); } else writeAll(" none");`

**Fix:** Add braces so `else` belongs where you mean. Then grep for siblings.

**Rule:** Always brace the body of a loop or `if` when an `else` follows it. Run DB tests on a strict engine (PostgreSQL), not just SQLite.

**Working with the LLM:** The model searched for sibling occurrences after each fix, yet wrote the same bug twice more in the session. A lint (grep for `for (...) |...| if (` with `else` in the same statement) catches it mechanically.

#### Avoid `?void` as a found/missing signal

**Seen in:** web-framework-port (once)

**What happened:** A redirect `fill()` returned `!?void`; tests failed in confusing ways.

**What's beneath:** With `?void`, falling off the end returns `{}` (found) and `return null` means missing. The two are easy to confuse, and readers cannot see the intent.

**Fix:** Return `bool` or a named enum.

**Rule:** Never use `?void`; say what you mean with `bool` or an enum.

#### Explicit error sets must cover everything you `try`; merge with `||`

**Seen in:** hobby-os-zig (once)

**What happened:** `expected type 'error{BadSize,Closed,...}!void', found 'error{BadSize,BadString,Truncated}'`, with "`error.Truncated` not a member of destination error set".

**What's beneath:** An explicit error set is checked: every `try` must propagate only errors in it. Inferred sets (`!void`) are computed and never fail this way.

**Fix:** `const Failure = client.Error || wayland.wire.Error || error{ MissingGlobals, NoPipe };`

**Rule:** Build precise error sets by merging the sets of what you call; don't fall back to `anyerror` (except for recursion, above).

#### `linux.E` is an enum, not an error set: map errno at the syscall boundary

**Seen in:** hobby-os-zig (once, as a pattern for every subsystem)

**What happened:** `expected error set type, found 'os.linux.E__enum_22'` when helpers tried to `try` errno values. Also `testing.expectError(error.Refused, f())` failed with `expected error union type, found 'error{Refused}'`.

**What's beneath:** Raw `std.os.linux` calls return `usize`; `linux.errno(rc)` gives an enum. `try` and `catch` work only on error unions. A function that always fails has type `error{X}` (an error set), not an error union, so `expectError` refuses it.

**Fix:** One wrapper per subsystem: `switch (linux.errno(rc)) { .SUCCESS => {}, .NOENT => return error.NotFound, .EXIST => return error.Exists, else => |e| return std.posix.unexpectedErrno(e) }`. Use `expectEqual(error.Refused, f())` for a bare error value.

**Rule:** Keep errno inside syscall wrappers; above them use only named Zig errors.

#### `std.os.linux` wrappers take non-optional pointers

**Seen in:** hobby-os-zig (several times)

**What happened:** `linux.setgroups(0, null)` failed: `expected type '[*]const u32', found '@TypeOf(null)'`. `wait4(-1, null, ...)` needed `*i32`. `write(1, marker, len)` needed `marker.ptr`.

**What's beneath:** The raw wrappers spell out exact pointer types. Many are non-optional even where C accepts NULL.

**Fix:** `const none: [0]linux.gid_t = .{}; linux.setgroups(0, &none);`, `var status: i32 = undefined; linux.wait4(-1, &status, ...)`, pass `.ptr` for many-pointers. Declare missing uapi structs yourself as `extern struct`.

**Rule:** With no libc, read the wrapper signature in `std/os/linux.zig` and decode every return with `errno()`.

#### Error names are for logs; users get the system's words

**Seen in:** hobby-os-zig (once)

**What happened:** A report tool printed `(cannot be read: AccessDenied)`. The Rust original, its spec and the test expected `Permission denied`.

**What's beneath:** Zig's `{t}` prints the error tag name, an identifier for programmers. Rust's `io::Error` prints the OS `strerror` text, which is what users read and search for.

**Fix:** A small pure function maps errors to `strerror` wording, used wherever text reaches users.

**Rule:** In a port, diff user-facing strings (including error paths) against the original program's output.

#### In a widely used union, add a tag instead of adding a payload

**Seen in:** web-framework-port (once)

**What happened:** Validation needed `uuid:4`. The rule set is a tagged union where `.uuid` is a bare tag used everywhere.

**What's beneath:** Giving `.uuid` a payload turns every existing `.uuid` literal into a compile error, because a bare literal coerces only to a `void` field.

**Fix:** Add `uuid_version: u8` and a builder `rule.uuidVersion(v)`.

**Rule:** Extend public unions with new variants; don't change existing ones.

### Systems programming with std

#### `std.http`: HEAD responses and `BodyWriter.flush` have traps

**Seen in:** web-framework-port (twice)

**What happened:** (1) After adding file downloads, `HEAD /file` printed nothing and the next request on the keep-alive connection got 0 bytes; the server log showed a panic in the connection task. (2) Trickled streaming chunks never left the server.

**What's beneath:** (1) `respondStreaming` with a `content_length` returns a body writer that elides the body for HEAD. Calling `end()` asserts that the promised length was written; for HEAD nothing was, so the assertion killed the task and the connection. (2) `BodyWriter.flush` flushes the connection but not the body writer's own buffer.

**Fix:** `if (body.isEliding()) { response.dropBody(); ... }`. Give producers a sink whose `flush()` flushes both the body writer and the connection. Drive client-side chunk reads with `Io.Reader.readVec`, which returns whatever has arrived.

**Rule:** Smoke-test HEAD followed by GET on the same keep-alive connection for every new response type; check that streamed bytes arrive incrementally.

**Working with the LLM:** Unit tests passed. Only curl against the real binary exposed it. The model's habit of smoke-testing the real server paid off.

#### A Zig library linked into a C program needs its own panic handler

**Seen in:** zig-regex (once)

**What happened:** The C library build (static and shared, with `zig-regex.h`) would not link into a C program with the default panic handler.

**What's beneath:** Zig's default panic handler prints a stack trace, which depends on state recorded by Zig's own `_start` (auxv, static TLS). A C program enters through libc's `_start`, so that state and its symbols do not exist.

**Fix:** In the C API root module: `pub const panic = std.debug.FullPanic(cPanic);` where `cPanic` writes a short message and traps. Audit other `std_options` that assume a Zig entry point. Test from C: correctness cases, out-of-memory at each allocation, and several threads sharing one regex.

**Rule:** When a non-Zig host links your Zig artifact, replace everything that assumes Zig's `_start`.

#### An event-loop UI must never block on a pipe or pty write

**Seen in:** hobby-os-zig terminal port (once)

**What happened:** In the Rust original, keys and pasted text were written straight to the pty. A stopped or busy shell filled the pty buffer, the write blocked, and the whole window froze.

**What's beneath:** A pty or pipe has a small kernel buffer (roughly 4–64 KB). A blocking `write` sleeps until the reader drains it. In a single-threaded event loop, that sleep stops redraws and input.

**Fix:** Keep one outgoing queue. Each loop turn writes only what the non-blocking fd accepts and removes that part. Poll for `POLLOUT` only while the queue is non-empty. For a clipboard paste to a slow reader, write on a detached thread with a small stack that closes the fd when done.

**Rule:** In an event-loop program, every write to a peer you don't control is non-blocking and queued, or on its own thread.

#### KMS rendering: double buffers, flip events, buffer-age damage, comptime ABI checks

**Seen in:** hobby-os-zig (once)

**What happened:** The Rust display server drew into a single dumb buffer. The goal for the Zig port was smooth, tear-free output.

**What's beneath:** Drawing into the buffer being scanned out causes tearing. Waiting for vblank blocks the event loop. Full redraws waste CPU in a software renderer.

**Fix:** Two dumb buffers; draw into the off-screen one; show it with an atomic commit that requests `PAGE_FLIP_EVENT`; start the next frame only when the event arrives on the DRM fd in the poll loop. Damage by buffer age: each buffer redraws this frame's rectangles plus those it missed. Fall back to legacy `SETCRTC`/`DIRTYFB`. Declare ioctl structs as `extern struct` with `comptime assert(@sizeOf(T) == N)`.

**Rule:** Drive a compositor from flip events, track damage per buffer age and assert kernel ABI sizes at comptime.

#### Confine user paths component by component; write via temp file and rename

**Seen in:** web-framework-port (once)

**What happened:** Porting storage disks. Upstream used Rust's `cap_std`, and its tests check that a symlink cannot escape the root.

**What's beneath:** Checking the path string (`..`, absolute paths) does not stop a symlink inside the root that points outside it. A plain write can leave a half-written file.

**Fix:** Open every path component relative to the root's `Dir` without following symlinks (checked against the 0.18 `Io.Dir` open options). Write to a temp file in the same directory, then rename.

**Rule:** Resolve user-influenced paths with no-follow opens under a root handle; every write is temp file plus rename.

### Porting from Rust (and elsewhere) to Zig

#### Decide and document a substitute for each language feature upstream relies on

**Seen in:** web-framework-port (many times)

**What happened:** Upstream used Rust features with no Zig equivalent: `#[listener]` attributes, `#[derive(clap::Parser)]`, async futures, `Drop`, task-local context for `spawn`, extractors like `Authenticated<User>`.

**What's beneath:** A literal port is impossible. Silent approximations confuse later readers and the model in later sessions.

**Fix:** Each feature got an explicit replacement in PORTING.md: attributes become `dispatcher.discover(@import("listeners.zig"))` (comptime reflection over public functions, sorted by name); derives become declared specs plus typed `Args` reflection; `Drop` becomes `deinit` with `defer`; extractors become fallible functions (`auth.user(request)` returns the user or a 401). `spawn` was deliberately not ported, with the reason written down.

**Rule:** Before porting a subsystem, pick and document the substitute for each language feature it uses. "Not ported, because..." is a valid outcome.

#### Durable workflows without async: suspend by returning an error and replay a journal

**Seen in:** web-framework-port (once; about 8k lines of upstream)

**What happened:** Upstream suspends a workflow run by leaving a Rust future pending, and resumes by replaying the handler. Zig has no async, so a stack cannot be parked.

**What's beneath:** Determinism plus a journal turns "resume the stack" into "rerun the function and skip what's done". Error unions provide the early exit that suspension provided.

**Fix:** Each operation (step, sleep, wait) checks the journal; completed ones return the recorded output. The first unfinished one records what it needs and returns `error.WorkflowSuspended`, which the handler must propagate with `try`. Unnamed sleeps are numbered on every replay to stay deterministic.

**Rule:** In a replay design, user code must not swallow the suspend error (`catch {}`) or perform side effects outside journaled steps.

#### Port against the reference's real output, not its docs

**Seen in:** web-framework-port (bcrypt, SCRAM, regex fixtures), hobby-os-zig (argon2) (several times)

**What happened:** (1) PHP bcrypt hashes (`$2y$`) failed to verify with Zig std's bcrypt. (2) A native PostgreSQL client's SCRAM test, using RFC 7677's example, failed twice. (3) Moving password hashing from Rust's `argon2` crate to `std.crypto.argon2` had to keep stored hashes valid.

**What's beneath:** (1) std's crypt-format verify compares the whole string including the prefix; `$2y$`, `$2a$` and `$2b$` are the same algorithm with different labels. Bcrypt also uses only the first 72 bytes of a password. (2) Fixed-size buffers sized for the app's own values: `[32]u8` for the `n=user` message, and a nonce assumed to be 24 chars where the RFC uses 20. (3) PHC strings match only if variant, version, parameter encoding and base64 form all agree.

**Fix:** Normalise bcrypt prefixes to `$2b$` before verify and reject passwords over 72 bytes. Size buffers from the actual input. For argon2, build a throwaway Cargo program offline (the crate was in `~/.cargo/registry`) to make a reference hash and pin it in a Zig test.

**Rule:** When replacing a hashing, encoding or protocol implementation, test against values the old implementation or the spec actually produced.

#### No regex in std: write a linear-time engine that matches the reference dialect

**Seen in:** web-framework-port (once), zig-regex (the whole project)

**What happened:** Validation rules and CORS origin patterns were blocked because std has no regex engine. Upstream used Rust's `regex` crate.

**What's beneath:** The reference crate defines both the syntax (flags, `\p{..}`, Unicode classes) and the guarantees (linear time; no look-around or backreferences). A backtracking engine on user input invites ReDoS (`(a*)*b`).

**Fix:** An NFA simulation that runs in linear time, follows Rust regex syntax and rejects what Rust rejects. `rule.regex(pattern)` checks the pattern at compile time. Port upstream's fixtures. One "failure" was a wrong test: an unanchored pattern means "contains".

**Rule:** A regex for validation must be linear-time and match the reference engine's syntax and rejections; anchor test patterns.

#### Automata with a "give up" path must check it everywhere input is consulted

**Seen in:** zig-regex (once)

**What happened:** One of about 3,000 suite checks failed for the lazy DFA: `\b[0-9]+\b` on Greek beta followed by "123", starting at offset 2.

**What's beneath:** A DFA cannot evaluate Unicode `\b` on non-ASCII text, so such bytes are "quit" bytes and the engine falls back to the PikeVM. The start state is chosen from the byte *before* the search start. That byte was a quit byte, but the code checked quit bytes only during the scan, so it picked a wrong start state and answered confidently.

**Fix:** When computing the start state from `hay[start-1]`, check the quit class and return `error.Quit`, as Rust's implementation does.

**Rule:** List every place input is read (start context, scan, end context) and apply the bail-out rule at each.

**Working with the LLM:** The model filtered the suite to the one test, dumped its JSON and wrote a tiny debug test that printed the byte class. Narrow first, then probe.

#### Generate Unicode and other large tables with a checked-in script

**Seen in:** web-framework-port, zig-regex (several times)

**What happened:** Validation rules needed `\p{L}`, `\p{Lu}`, `\p{N}`. Zig std has no general-category data.

**What's beneath:** Hand-written ranges go stale and cannot be reviewed. A generator documents where the data came from.

**Fix:** `scripts/unicode-categories.py` generates range tables from Python's `unicodedata`; the header records the Unicode version. When replacing a regex with code, copy its line semantics (`.` does not cross line breaks).

**Rule:** Commit the generator next to the generated data.

#### Struct field defaults are not database column defaults

**Seen in:** web-framework-port (once)

**What happened:** A model test failed after NOT NULL columns were added to the test schema.

**What's beneath:** The ORM's insert writes only supplied fields. A Zig default (`= 0`) is never sent, so the database sees a missing NOT NULL column.

**Fix:** Give the columns schema defaults in the migration.

**Rule:** A NOT NULL column that callers may omit needs a database default.

#### Root half-built objects in a hand-written GC

**Seen in:** the Zig guide (once)

**What happened:** A collection that ran while a list was being built freed the half-built list.

**What's beneath:** A tracing collector frees whatever roots cannot reach. Temporaries that live only in native locals during allocation are invisible to it. Recursive marking also overflows the stack on long chains.

**Fix:** Push partial objects onto a temp-root stack while building. Mark with an explicit worklist, setting the mark before pushing so cycles end.

**Rule:** Every allocation that can trigger a collection must see all live temporaries as roots.

### Editing Zig with scripts

#### Python edit scripts mangle Zig's `\\` multiline strings

**Seen in:** web-framework-port (several times)

**What happened:** After a Python `str.replace` edit, Zig multiline string lines (`\\SELECT ...`) became `\SELECT` and failed to compile. A table generator wrote doubled backslashes into doc comments.

**What's beneath:** In a normal Python string, `'\\'` is one backslash. Zig multiline literals begin each line with two. Shell heredocs and Python strings each consume a layer of escaping.

**Fix:** Use raw triple-quoted strings (`r'''...'''`) for replacement text, and `assert old in s` before replacing.

**Rule:** Scripted edits of Zig use raw strings and assert that the anchor matched.

## Checklist

- Confirm every std API against the installed std source (`$(zig env lib_dir)/std`), not memory.
- Keep an "0.18 rules" list in AGENTS.md and paste it into every subagent prompt.
- Grep new or ported code for mixed operators (`<< |`, `% /`, `orelse >`) and parenthesise before compiling.
- Use `@splat` for repeated arrays; never `**`.
- Never name a parameter, local or capture after any declaration in the same file.
- Reference every new module from a root `test` block, and call each public function from a test.
- Pass env-dependent build choices as `-D` options, or use `--cache-poison=poisoned`; never trust env vars for cache invalidation.
- Build and test for every target you ship (native and wasm32).
- Keep file-level `const` initialisers small; put heavy parsing in functions.
- For each returned pointer or slice, answer "where does this memory live, and who frees it?"
- Never return `&.{...}` or a local array slice from a function that may run at runtime.
- Copy union payloads into locals before reassigning the union.
- Put each `defer free` directly after its allocation.
- Write the sentinel before creating a `[:0]` slice.
- In dispatch loops, mark state on error; free buffers only when no handler holds views into them.
- Give `@min`/`@max` results an explicit wide type before arithmetic.
- Use `@mod`/`@divFloor` for signed coordinate and calendar maths.
- Use `@bitSizeOf` for wire sizes.
- Brace any loop or `if` body that is followed by `else`.
- Give recursive functions explicit error sets; merge called sets with `||`.
- Map errno to named errors inside syscall wrappers.
- Only `@ptrCast` between `extern` or bitpack structs; assert ABI sizes at comptime.
- Run tests in a safe build with `std.testing.allocator`; read 0xAA/170 as "undefined memory".
- Smoke-test the real binary (HEAD then GET on keep-alive) for every new HTTP response type.
- Test ported crypto and protocols against values the original implementation produced.

## Rules for CLAUDE.md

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
