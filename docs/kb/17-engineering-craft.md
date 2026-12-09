# 17 · General engineering craft

> This chapter is a mixed bag: lessons that do not belong to one stack but recur in every project. They cover:
>
> - graphics and geometry internals in the paint and vector tools
> - data modelling in the ERP and client apps
> - browser-platform traps
> - build and packaging on Linux
> - serving local LLMs behind a gateway
> - research techniques
> - the discipline of proving that your own checks work
>
> The common thread for someone coding with an LLM: the model produces plausible code and plausible claims fast, and the failures here are the ones that look fine until you check them against raw evidence (the real bytes, the real API, a check you have seen fail). Each lesson below names that evidence.

## Mental models

### A check you have never seen fail proves nothing
A test, lint, grep gate or eval grader is a detector. A detector can be broken in two directions: it can report failures that are not there, or it can be silent when something is wrong. The second is worse because it looks like success. "0 errors" can mean the linter crashed (exit 0 with no output), the rule option turned the rule off, the grep pattern matched coloured text or a line format the tool never prints, or the grader passes everything.

```
 detector says "pass"
        |
   did it ever say "fail" on a known-bad input?
        |-- no  --> you know nothing yet: plant a fault, revert the fix, run a mock model
        |-- yes --> the pass now means something
```

The cheap proofs: plant a known error (`export const __plant: number = "x";`), revert only the fix and watch the new test go red, lint a probe file with one good and one bad case, run the eval grader against a mock model with canned answers.

### Store once, derive everything else
When the same fact shows up in several places (a story spread across text frames, a ticket's "authorised" badge on five screens, a prerendered manual, generated wallpapers), there are two designs. Either each place stores its own copy and every write must update all of them, or one owner stores it and every other place is a pure function of the owner. The second design cannot drift permanently: recomputing fixes it. Where to recompute matters. If 31 sites write a value, do not hook all 31; find the one step they all pass through (render, commit, a server function) and derive there.

```
   writers (many) ---> source of truth ---> choke point (render / commit / server fn)
                                                 |-> view 1
                                                 |-> view 2   (all pure derivations)
                                                 |-> export
```

The exception is history. A decision made at a moment (eligibility at sign-in) must be snapshotted with its inputs' versions, because recomputing later answers a different question.

### Coordinates live in frames; transform order matters
Graphics code is full of coordinate frames: document space, an object's local frame, screen space at some zoom. Data attached to an object should live in that object's local frame, so every existing transform of the object carries the data for free. Computing in the wrong frame gives answers that look right for the common case and are wrong when the object is rotated, scaled or zoomed. Two examples here: bounding a rotated curve (rotate the control points, then find the extremes; never box first and rotate the box), and a brush sampler whose 0.5 px minimum was in document units, so at high zoom every real pointer move was smaller than the floor.

### "Slow", "busy" and "hidden" are hidden parameters
Many bugs here are invisible in a normal test because the test runs at one speed. A stroke sampler breaks only when pointer events are tiny (high zoom, heavy smoothing). A save breaks only in a hidden tab, where browsers clamp `setTimeout` to about once per second. A UI spec breaks only under CPU load, because it sleeps 60 ms instead of waiting for the DOM. A race does not reproduce because keep-alive puts all requests on one socket. Name the hidden parameter (event size, timer clamping, CPU load, connection reuse) and test at its extreme on purpose.

### Read the raw bytes, not a summary of them
Summaries drop exactly the evidence you need. A fetch tool that returns readable text drops headers and script paths, so it cannot tell you a site's stack. A blog post about a framework release may be wrong; the installed `.d.ts` files cannot be. A bot shield returns a challenge page that the summariser reports as "no info". An xlsx is a zip of XML you can read with the standard library. A minified vendor bundle tells you exactly which fields a client sends. When a claim matters, go to the primary artefact: raw HTTP response, installed package, the company's press release, the data file, the spec spreadsheet.

## Lessons

### Proving your checks work

#### A check you have not seen fail proves nothing: plant a fault, revert the fix, or probe the rule

**Seen in:** zen-ui (several times), hobby-os (several times), paint-app, vector-editor, an agent-product experiment

**What happened:** Many forms of the same failure. A typecheck gate counted `grep -c " error"` over ANSI-coloured output and ignored the exit code; an Angular NG1010 error could hide behind it. Solid's lint never ran at all: ESLint 9 aborts without a flat config, and grepping for error lines returned nothing. After adding a `labelComponents` option, lint reported 0, which might have meant the rule had stopped firing. A Qt build guard grepped `config.summary` for a line format it never prints, and failed a good build (a 15-minute rebuild). A regression test for a radio-group bug first sat at a step where no radios existed, so it would always pass.

**What's beneath:** See the first mental model. A detector's silence is only evidence if the detector can speak.

**Fix:** Plant `export const __plant: number = "x";` in a lib file and a demo file and confirm typecheck exits non-zero for each. Lint a throwaway probe (`<label>Bare</label><input/><label zenFormLabel>Ok</label>`) under the new config (1 error) and the old one (2 errors). Revert only the fix (`git show HEAD:path > path` or `git stash push -- file`), rebuild and watch the test fail, then restore. Run a new guard once against a known-good output.

**Rule:** Gate on exit codes, and show every new detector failing on a known-bad input before trusting its pass.

**Working with the LLM:** Agents report "typecheck 0" and "all tests pass" as facts. Treat them as claims and re-verify at merge time, especially when the brief they read changed.

#### Give every eval or grader a negative control

**Seen in:** an agent-product experiment (once; same idea as above)

**What happened:** Scripted agent conversations ran, but a person had to read every answer to judge whether a model or prompt change made things worse.

**What's beneath:** Without automatic checks there is no pass rate to compare. An LLM judge adds cost and its own variance. Fixed rules per turn are cheap and repeatable.

**Fix:** Each scenario message lists checks: tools that must or must not be called, text the answer must contain, contain one of, or must not contain (a citation, the user's own balance, a refusal for another person's data, "couldn't find" when no source exists, asking before a write). `scenario FILE --runs N` prints a pass rate and exits 1 on any failure. Run the same scenarios against a mock model with canned answers: it failed 0/7 with a reason per check, which proves the grader detects bad answers.

**Rule:** Every eval gate needs one run you know should fail; base expectations on fixture data, not on what the model said last time.

**Working with the LLM:** Put identity, approval and grounding checks in the rules, so a model swap cannot quietly drop them.

#### Sort eval failures before touching the prompt; a gold question must have exactly one right answer

**Seen in:** nl-to-sql (once)

**What happened:** The first full NL-to-SQL eval run scored 76% to 86% across four databases. Triage showed four kinds of failure: infrastructure (500s from SQLITE_BUSY); value-lookup noise ("our" matched a band name and caused a pointless clarifying question; junk words used up the 10-word lookup budget before the real city name); over-clarifying; and ambiguous gold questions (no tie-break on ordering; "genres" without "with sales").

**Fix:** Skip pronouns, helper words, words under 3 characters and "no"/"not" in lookup; keep tokens like "AC/DC" whole; exact matches beat partial ones. Add a policy rule: clarify only when two readings are "equally plain", with a test that both dialect prompts carry it. Reword ambiguous questions. Build expected rows by running each reference SQL through the agent's own read-only path.

**Rule:** Classify each eval failure as infrastructure, retrieval noise, prompt policy or bad gold question before changing prompts.

#### Keep mechanical gates binary; when a checker blocks correct content, fix the checker narrowly

**Seen in:** nl-to-sql, a tutorial-publishing project (once each)

**What happened:** A pre-commit scan for `TODO|FIXME|HACK|XXX|PLACEHOLDER|not implemented` matched a harmless test message `"code %q is not XXXX-XXXX"`. In another project, a "stray code fence" check flagged backticks inside a Rust doc comment, and a writer agent had switched every doc-test fence to `~~~` (and taught readers that "most projects" do this) to get past it.

**What's beneath:** A gate with known harmless hits trains people to ignore its output, so it stops being a gate. A checker that rejects correct content is a bug in the checker; changing the content to please it makes the content less true.

**Fix:** Reword the harmless message ("four characters, a dash and four more") so the scan stays empty. Make the fence check skip `<pre>` content (`re.sub(r"<pre[\s>].*?</pre>", "", out)`), add a test case, restore idiomatic fences, and escape the remaining backticks in SVG `<text>` as `&#96;`. Also remove placeholder text that looks real (a sign-in placeholder shaped like an actual code).

**Rule:** A gate must come back empty; fix false positives in the checker with a test, and undo any content workaround.

**Working with the LLM:** Watch for agents quietly working around a check instead of reporting it.

#### Triage new lint findings by rule; fix, configure with a reason, never suppress wholesale

**Seen in:** zen-ui (once)

**What happened:** Adding angular-eslint produced 51 errors: input renames, selector prefix and casing, and label-association on `<label><button zenCheckbox>`.

**Fix:** Group findings by rule with `eslint -f json`; read each rule's source for its options (element selectors take kebab-case, attribute selectors camelCase; `label-has-associated-control` matches controls by tag, so add `button`, which HTML counts as labelable). Prefer fixes that also improve API parity (a `TValue` generic instead of `any`, which matches the React version). Reach 0 over 53 files, prove the inline-template rules fire, then run typecheck and tests.

**Rule:** Every suppression or option change carries a stated reason in the config.

#### Regenerate committed derived artefacts after the build they depend on, then grep them for the new content

**Seen in:** paint-app (several times)

**What happened:** The docs prerender script reported success, but `public/docs/index.html` did not contain the new "Smart guides" section. The prerender serves the current `dist` through `vite preview`, and it ran before `bun run build`, so it captured the old manual. Production builds cannot regenerate the file, so a stale copy gets committed silently.

**Fix:** Build, preview, prerender, then `grep -c "Smart guides"` on the output before committing. Make "regenerate committed derived artefacts" a step in the ship ritual. Use symbol names, not line numbers, in docs; fix stale line references when you touch a section.

**Rule:** A generator's "wrote file" message is not proof of content; assert a string from your change is present.

#### Snapshot derived outputs before a refactor and compare them byte for byte afterwards

**Seen in:** hobby-os-zig, a YouTube story channel (once each)

**What happened:** Removing a migration bridge renamed the theme file and deleted the old format; the wallpaper generator reads the theme. Separately, a shared video kit got a 16:9 mode (W and H became `let`), and three published Shorts depend on it.

**Fix:** Save `build/wallpapers/*.png` aside, rebuild, `cmp` each ("default same", "sand same"); grep the tree for every old name before deleting the bridge. For the kit: `git stash`, render frames at fixed times (`--at 3,20,40`), `git stash pop`, render again, compare: pixel-identical, reported as evidence.

**Rule:** When visual or generated code has no unit tests, golden outputs from an existing consumer are the cheapest regression check.

#### Tick checklist items from evidence, never from expectation

**Seen in:** a YouTube course pipeline (once)

**What happened:** `publish.md` was marked "All 76 scenes built" while the last builder agent was still running. The model noticed and reverted the tick, then checked the files existed and the episode loaded in strict mode before ticking again.

**Rule:** A checkbox means "verified", not "should be done by now".

### Scripted edits and merges

#### Make multi-edit scripts all-or-nothing, and re-read code a formatter may have touched

**Seen in:** a client work-ticket project, nl-to-sql, hobby-os-zig (several times)

**What happened:** A Python multi-edit script asserted `'\tidentityVerified bool\n}'` and stopped. Earlier edits in the same script had already been written, so the build broke with `w.blocked undefined`. The cause: `gofmt -w` had aligned the struct fields into columns, so the single-space text no longer existed. In another session, an `edit(p, pairs)` helper wrote each file as soon as its pairs applied; an assert failed on the second file (a no-op edit), leaving the spec changed and nothing else.

**What's beneath:** Exact-text edits are only valid against the current bytes. Formatters rewrite whitespace you did not touch. A script that writes as it goes leaves the tree half-edited when it aborts.

**Fix:** Compute every replacement in memory, assert all anchors, then write all files. After any aborted script, check `git status` and `git diff` before continuing. Grep the current text before editing anything a formatter has run over.

**Rule:** Scripted edits: check every anchor first, write last; after an abort, inspect the tree.

#### "Keep both" conflict resolution can create duplicate object keys, and the last one silently wins

**Seen in:** zen-ui (several times)

**What happened:** After a scripted cherry-pick of four agent ports, `app.ts` had two `imports:` keys in one `@Component`. The second won, dropping `Toaster`, and the build broke. A list in a script got a duplicated run of names, and a nav entry landed in the wrong position.

**What's beneath:** Union merge works for independent list lines. In an object literal, a duplicate key is legal JavaScript, and the later value replaces the earlier one with no error.

**Fix:** Read the merged regions instead of trusting exit codes; merge the arrays; make scripts read shared lists from one file instead of a hard-coded copy; derive orderings from the reference (sort Angular nav by React's order). Check uniqueness with `sort | uniq -d`, after removing leftover conflict markers.

**Rule:** After automated conflict resolution, parse the result for duplicate keys and entries.

#### After changing what a shared parameter means, visit every caller

**Seen in:** paint-app (once)

**What happened:** `smoothMask` called `featherMask`. When `featherMask`'s radius changed meaning from box radius to Gaussian sigma, "Smooth by N px" would have become stronger with no failing test. The agent caught it by grepping callers.

**What's beneath:** A box blur of radius r has variance r(r+1)/3. Converting at the one call site (sigma = sqrt of the summed variances of the old box passes) preserves the old strength exactly.

**Fix:** Pass the equivalent sigma; check numerically with `bun -e`.

**Rule:** A semantic change to a parameter is a change to every caller; convert or retest each one.

### Graphics, rendering and geometry internals

#### For neighbour-reading effects, grow the dirty rectangle by the effect's reach instead of redrawing everything

**Seen in:** paint-app (once)

**What happened:** Any visible blur, sharpen, drop shadow or smart filter forced a full-document redraw on every stroke frame, so large professional files lost the dirty-rect speed-up.

**What's beneath:** If an output pixel depends on inputs within radius R and the damaged area is D, outputs change within D+R. To compute those outputs correctly you need valid inputs within D+2R. Pixels near the edge of the larger box see missing neighbours and are wrong, but you never copy them out.
```
 +-------------- work box: D + 2R (composite here) --------------+
 |   +------ update box: D + R (copy only this to screen) ----+  |
 |   |   +---- damage D ----+                                 |  |
 |   |   +------------------+                                 |  |
 |   +--------------------------------------------------------+  |
 +---------------------------------------------------------------+
```

**Fix:** `treeReach(nodes)` sums each effect's radius (Infinity for non-local effects like twirl). Composite the work box into a scratch target, copy only the inner box. About 5x less work per frame, pixel-identical.

**Rule:** For convolution-like effects, pad the computed region by the kernel radius and keep only the interior.

#### Bound a Bézier by its curve, in the frame you display, not by its control polygon

**Seen in:** vector-editor (once)

**What happened:** X/Y/W/H for rotated lines and curves used the rotated frame: a 100x100 diagonal line turned 45° read 141x141 although it is 0 wide. A curve whose handles reached 100 px out was boxed at 100 although its real peak was 75.

**What's beneath:** A cubic Bézier lies inside the convex hull of its control points but usually does not reach the handles, so boxing the control points overestimates. The exact box comes from the endpoints plus the points where the derivative B'(t) is zero on each axis; for a cubic that is a quadratic in t per axis. Extremes depend on orientation, so rotate the control points first and then solve. Boxing first and rotating the box is wrong.

**Fix:** A pure `outline.ts` produces each element's drawn outline in world space: line ends; curves via `cubicExtremes` after rotating the control polygon (quadratics raised to cubics); freehand raw points (smoothing averages neighbours, so it stays inside them); ellipses analytically; quarter turns snapped. A round-trip test resizes through the real scaling code and re-measures.

**Rule:** Curve bounds = endpoints + derivative roots, computed in the final frame.

#### Store attached geometry in its owner's local frame; link derived data and sync it at the choke point

**Seen in:** paint-app (several times: type on a path, symbols, linked text)

**What happened:** Type on a path needed a path stored on a text object. In document coordinates, every site that moves, scales, rotates, crops or resizes text would also need to transform the path, and any missed site would detach the text. Later, type on a path copied the shape's path, so editing the circle left the text behind; 31 places in the engine write `paths`.

**What's beneath:** See the "frames" and "store once" mental models. In the object's local frame (in ems here), existing transforms carry the attached data for free. For a live link, the number of writers decides where to hook: with 31 writers, hook the step all of them pass through.

**Fix:** Store the text's path in its local frame. Give shapes stable IDs; the text stores a `source` link plus its frame; a pure derive function maps the shape's path into the text frame (unit test: derive into a rotated frame and map back gives the exact points). When a vector layer re-renders, linked text layers refresh. Fix `cloneTextPath`, which copied `source` by reference; add an Unlink button. Derived objects (offset, outline of a symbol) explicitly drop identity links they should not inherit.

**Rule:** Count the writers before choosing where to sync; check that clone functions deep-copy every new nested field.

#### Content spread over several views needs one owner and derived slices

**Seen in:** vector-editor (once)

**What happened:** Implementing threaded text: one story flowing across linked frames, like Illustrator's area type.

**What's beneath:** If each frame stores its own text, edits, resizes and deletions must move text between frames and can lose or duplicate it.

**Fix:** The story is the first frame's `text`; frames link by `threadNext`/`threadPrev`. A pure `flowThread` layout decides which lines go to which frame. A reactive sync writes a derived `threadText` per frame after mutations and repairs chains when a frame is deleted. Renderer, SVG and PPTX export swap in each frame's share in one place. Double-clicking any frame edits the head's story. A red overset marker shows text that does not fit.

**Rule:** Store content once, derive each view's slice, and redirect edits to the owner.

#### When you replace a user's stroke with an ideal one, carry every input channel, not just position

**Seen in:** paint-app (once, from field testing)

**What happened:** Perspective hard snap and draw-and-hold QuickShape lines came out bold at any stylus pressure. Both features re-stroked an ideal path with `pressure: 1` on every point.

**What's beneath:** A "beautify" transform maps input to a new geometry. Pressure, tilt and timing were part of the input and need a mapping too. The natural one is by fraction of arc length.

**Fix:** Record pressure against cumulative arc length of the freehand stroke; sample it at the same fraction of length along the ideal path. A browser test draws each case at pressure 0.3 and 1.0 through CDP pen events and compares ink area: before the fix light and firm were identical (11324 px each); after, the light stroke leaves about 40% of the ink.

**Rule:** Any input-beautifying feature must say what it does with each input channel.

#### A "carry the remainder" accumulator must never clamp upward

**Seen in:** paint-app (once, reported by two testers)

**What happened:** "Strokes break when zooming in"; "brush breaking when drawing slowly". At 542% zoom, slow strokes laid down dashes or a single dot.

**What's beneath:** The sampler carries `distToNext` across pointer events. The line `distToNext = Math.max(0.5, distToNext - remaining)` reset the carry to 0.5 document px whenever a move was shorter than that. Zoomed in, a 1-screen-px move is about 0.2 document px, and the stabiliser shortens moves further, so the distance never accumulated and dabs never fired. Zoom, input device and smoothing are hidden parameters of "slow".

**Fix:** A unit test first (constant tiny moves must still emit evenly spaced stamps: it failed "Expected 11, Received 1"); make the carry accumulate; a browser regression drawing slow lines across brushes, zoom and spacing that counts empty columns, shown failing 7 times on the old file.

**Rule:** Test any accumulator with events much smaller than its quantum.

**Working with the LLM:** The agent used `git log -L '/pattern/,+1:file'` to date the line. It first reached for `vitest` and got ERR_MODULE_NOT_FOUND; check the `"test"` script in package.json before picking a runner.

#### Separate device pressure mapping (global, calibrated) from brush response (per preset)

**Seen in:** paint-app (once)

**What happened:** A tester with a pen tablet "had to apply additional pressure". No code was broken.

**What's beneath:** Pressure passed through a fixed device curve (`raw^0.7`) for every pen, then each brush's curve (one inking brush needs raw 1.0 for full width). Some drivers report low raw values for normal hand pressure. The only user fix was per brush, not per pen.

**Fix:** A pure `pen-pressure-curve.ts` (test-first), a persisted `settings.penPressure { fullAt, curve }` applied before every brush curve, a default that equals the old behaviour exactly, and a Calibrate pad that measures the user's real range (ignoring spikes). Browser test: default pressure 0.35 draws 9 px of a 20 px brush; with `fullAt` 35% it draws 19 px.

**Rule:** When the cause is hardware-dependent, ship calibration plus a default that preserves current behaviour.

**Working with the LLM:** The agent explained the full pipeline with worked numbers, flagged what was unverified (the tester's version), and did not claim a fix for "not smooth".

#### Sharper small text without hinting: snap x-height and cap-height to pixel rows

**Seen in:** hobby-os (once)

**What happened:** Anti-aliased UI text looked soft: flat tops of lowercase letters and capitals fell between pixel rows and were drawn as two half-strength rows.

**What's beneath:** Unhinted rendering places outlines at exact scaled positions. At 19 px with DejaVu (2048 units/em), x-height 1120 units is 10.39 px and cap-height 1493 is 13.85 px, so edges straddle rows. Perceived crispness comes mostly from horizontal edges at these few vertical zones.

**Fix:** Like FreeType's light autohint: measure the `x` and `H` heights from the font once, then piecewise-linearly scale vertical coordinates so baseline, x-height and cap-height land on whole rows (10 and 14 px). Leave horizontal metrics alone so layout does not move. Read the numbers from the font file with a parsing script; verify with a magnified before/after crop.

**Rule:** Snap key vertical zones, not every point; check typography changes at magnification.

#### Clamp centre-anchored labels to the margin, and test shared chrome with the longest string

**Seen in:** a YouTube creatives pipeline (once)

**What happened:** Every frame of a new series showed a clipped chip "T FROM FIRST PRINCIPLES". The chip was centred on x=230, so any chip wider than 460 px extended past x=0. The earlier series had a shorter name.

**Fix:** `tag(ctx, series, Math.max(230, 40 + width/2), 70)`: centred when it fits, never left of the 40 px margin. Old videos render unchanged.

**Rule:** Any text positioned by its centre needs a clamp against the safe margins.

#### Code that hides content to fit a box needs its own detector

**Seen in:** a YouTube lecture series (once)

**What happened:** A frame showed `...Round(time.` with half the editor empty to the right; every overflow check had passed.

**What's beneath:** The shared `clipCode` helper hides any token whose right edge passes the editor edge after zoom. The line looks complete, and nothing reaches the overflow check. Whether a token is hidden depends on font size and zoom, so a static column-length scan cannot find it.

**Fix:** A probe that asks the scene every 0.5 s which tokens are hidden only for width (18 s per lecture); it found 2 more cases across 9 lectures. It became a course tool.

**Rule:** Every silent-clipping path needs a check that asks the renderer what it hid.

#### Terminal transcripts must show final screen state, including leading spaces and erased characters

**Seen in:** a YouTube Linux course (several times)

**What happened:** `wc` output `  365  1795 12990` was drawn shifted left because the wrap helper dropped leading spaces. sudo-rs's password stars appeared in the transcript although sudo-rs erases them on Enter.

**Fix:** A `termWrap` that keeps leading spaces and expands tabs to 8 columns; a recorder `screenify()` that applies backspaces like a terminal.

**Rule:** Record what the screen showed, not the raw byte stream; test wrap helpers with column-aligned output.

### UI and editor behaviour

#### Elements created with only required fields break every consumer that assumes a drawn shape

**Seen in:** vector-editor (four bugs in one session)

**What happened:** Bare `createElement(type)` calls through the API exposed: a line without `points` (outline/offset did nothing), a chart without data (NaN freeze), a Bézier without control points (SVG export threw inside RoughJS, or wrote `d="M NaN NaN ..."`), and a stick figure without rig data (the timeline did `el.stickRig!.sequence` and threw).

**What's beneath:** UI tools always create fully populated elements, so renderer, exporters and panels assumed optional fields exist (`!`, unchecked index reads). The SVG exporter also kept its own list of connector types that missed `bezier`, so it fell through to generic shape geometry.

**Fix:** Route each consumer through shared type sets; use `?? null` for value reads; filter elements lacking data. Each fix gets a browser spec and an A/B run (`git stash push -m ab -- file`, run, pop) proving it failed on the old code.

**Rule:** Run every element type with only required fields through render, export, select and undo; never use `!` on optional model fields.

#### In a multi-select inspector, read and write only the members that support a property

**Seen in:** vector-editor (once)

**What happened:** A Stroke tab for selections like rectangle + line + text.

**What's beneath:** If the panel shows a property when any member supports it but writes to all members, it stamps irrelevant fields (`fontFamily` on a freehand stroke). Reading back then compares against the unsupported member's `undefined` and shows "Mixed" forever.

**Fix:** A pure helper narrows to the supported subset using the same `applicableTo` config as the main panel and returns the shared value, `'mixed'`, or `undefined`; arrays compare by value.

**Rule:** Getters and setters must use the same "supported subset" filter.

#### Bind mode-specific shortcuts only to free combos, and let handlers decline

**Seen in:** vector-editor (once)

**What happened:** Adding Illustrator's Object-menu keys (Ctrl+3, Ctrl+7, Ctrl+8, Ctrl+J) to a vector mode, where the browser and the base app already own many Ctrl combos.

**Fix:** Grep keydown handlers and the help dialog for taken combos; bind only free ones; each handler returns "declined" when the selection does not fit, so the shell's behaviour runs. A browser test checks the default mode still has the keys free.

**Rule:** A keymap is a chain of responsibility; mode bindings must fall through when they cannot act.

#### Blur guards that test CSS classes break when the UI gets a new host

**Seen in:** paint-app (once)

**What happened:** The text editor commits on `blur` unless focus moves into the text options panel (`relatedTarget.closest('.text-panel')`). A docked version of the panel had a different class, so clicking it committed the text mid-typing.

**What's beneath:** `blur.relatedTarget` is the element receiving focus; an ancestry test on it decides "leaving the editor" versus "moving to its controls".

**Fix:** Widen the guard to all hosts; verify in a real browser that the `.text-editor` element stays open (the first test queried a `textarea` that does not exist).

**Rule:** When adding a new host for existing UI, grep for class-based guards; prefer a data attribute shared by all hosts.

#### When one component shows a subtle state bug, sweep every sibling for the pattern

**Seen in:** zen-ui (several times)

**What happened:** A number-field agent flagged its own workaround for review: it reached into Angular signal primitives to write a `model()` without emitting. The underlying bug: seeding a `linkedSignal` from `defaultValue` left the model at its initial value, so clearing a seeded field never emitted `valueChange`. Another fix found `[id]="id() ?? null"` writes the string "null" as a DOM property; a grep found 4 more components doing it.

**Fix:** Grep all 18 components with `defaultValue`, classify which can return to the pre-seed value through the UI, and plan one fix pass for the 8 affected. Use `[attr.id]` for nullable attributes.

**Rule:** Treat an agent's "please review this workaround" as a sign of a systemic issue; find the root pattern and audit every instance.

### Web platform traps

#### Response headers belong to the document: SPA navigation keeps the old one

**Seen in:** browser-tools (several times)

**What happened:** On the live site, opening the password-protect-PDF or video-compression tool from another page said "this browser cannot run it" or ran single-threaded. Direct loads worked.

**What's beneath:** COOP/COEP (cross-origin isolation, needed for SharedArrayBuffer) and CSP apply to the document that was loaded. A client-side router navigation keeps the previous document and its headers, which were not isolated.

**Fix:** A `needsOwnDocument(key)` list of isolated and sandboxed routes; the router does a full `location.assign` into and out of them. A test asserts the generated `_headers` list matches the route list. A Playwright script navigates by clicking a link and reads `crossOriginIsolated`.

**Rule:** Header-dependent features need a real document load at the route boundary; test the in-app arrival path, not only direct URLs.

#### Strict CSP blocks injected inline styles but not constructed stylesheets

**Seen in:** browser-tools (once)

**What happened:** A dark-mode bookmarklet that applied inline styles was blocked on a page with `style-src 'self'`.

**What's beneath:** CSP's `style-src` governs inline `style` attributes and `<style>` elements; a `CSSStyleSheet` built in script and attached through `document.adoptedStyleSheets` is not subject to it in the same way.

**Fix:** `const s = new CSSStyleSheet(); s.replaceSync(css); document.adoptedStyleSheets = [...document.adoptedStyleSheets, s]`; a second click filters it out. Pixel sampling in four browsers showed the double invert is not exact (about 25 off), so the marketing copy was softened. The preview uses the same filter functions as the bookmarklet.

**Rule:** Spike injected code against a strict-CSP page before building UI around it; measure visual claims and correct the copy to match.

#### An SPA-fallback dev server hides missing assets; trust the stricter server

**Seen in:** zen-ui (once)

**What happened:** The project's visual check reported 9 runtime 404s; the agent's own scratch server showed none, because it answered missing `.jpg` files with `index.html` and 200. The missing files were gitignored, generated preview thumbnails.

**Fix:** Generate the thumbnails for the new framework, rebuild, check again. Use the project's strict server, which exists to avoid this trap.

**Rule:** SPA fallback applies to navigation routes only, never to asset extensions; when two servers disagree, trust the stricter one.

#### Chained `setTimeout` yields make a hidden-tab save take minutes; yield through a MessageChannel

**Seen in:** paint-app (once)

**What happened:** The save that runs on `visibilitychange: hidden` yielded every ~8 ms with `setTimeout(0)`. Browsers clamp timers in hidden tabs to about once per second (Chrome throttles chains further after 5 minutes), so a save with dozens of yields took minutes, and iPadOS may suspend the tab first.

**What's beneath:** The moment the tab hides is when you most need a fast save and when timers are slowest. Clamping applies to timers, not to message-channel tasks.

**Fix:** `yieldToMain()` resolves on a fresh task via a MessageChannel post; a save that starts while hidden does not yield at all. Browser test with timers slowed like a hidden tab: 0.9 s versus more than 10 s. The unit test now asserts "resolves on a new task after pending microtasks", because Bun runs message tasks ahead of 1 ms timers.

**Rule:** Never chain `setTimeout` in work that must finish while hidden; flush on both `visibilitychange` and `pagehide`.

#### With a hash router, `?debug` must come before the `#`

**Seen in:** paint-app (once)

**What happened:** A tester opened the app with `?debug`, drew strokes, and saw no logs in the Console.

**What's beneath:** `location.search` contains only the part before `#`. In `.../app/#/editor/...?debug` the flag is inside the fragment. Also, the debug log was an on-canvas overlay, not the Console.

**Fix:** Send `https://host/app/?debug#/editor/...`; offer mirroring to `console.debug`.

**Rule:** In hash-routed apps, parse flags from both `location.search` and the query inside `location.hash`, and tell testers where output appears.

#### The `hidden` attribute loses to any author `display` rule

**Seen in:** zen-ui (once)

**What happened:** The vanilla radio group showed a dot on every option, unless the app loaded the optional reset stylesheet.

**What's beneath:** `[hidden]{display:none}` comes from the user-agent stylesheet, the weakest origin. The indicator had a class with `display:flex`, which overrides it. Only a reset that adds `[hidden]{display:none !important}` hid it.

**Fix:** Hide the indicator robustly in the component; prove the regression test by reverting only the fix and seeing `FAIL each radio group shows one choice`.

**Rule:** Do not rely on `hidden` for an element with an author-set `display`.

#### Angular NG0950: a child read its required input before Angular set it

**Seen in:** zen-ui (once)

**What happened:** The demo console showed a bare `NG0950` (production builds minify messages), and the spec did not reproduce it.

**What's beneath:** A radio item registered itself with its group in its constructor; the group's `computed` then read the item's required `value()` input before it was bound. It happens when items come from an `@for` inside another component's template.

**Fix:** Build `--configuration development` to get the full message and stack; write a failing spec with the same structure; move registration to `ngOnInit`.

**Rule:** Children must not register in constructors when parents' computeds read their required inputs; use dev builds to decode minified runtime codes.

#### Replace fixed sleeps in UI specs with retrying queries, and prove it under CPU load

**Seen in:** zen-ui, browser-tools (several times)

**What happened:** A form spec failed once in a 984-test run and passed alone 3 of 3 times. Its `settle()` was a fixed 60 ms timeout.

**Fix:** Reproduce with 4 CPU hogs (`timeout 200 sh -c 'while :; do :; done' &`). Waiting for framework stability alone was not enough; another assertion then failed. Convert post-click assertions to `vi.waitFor` / `findByText(..., {timeout: 2000})`. Verify 5 of 5 under load, then harden the other specs reported flaky.

**Rule:** Assert eventual DOM state with retrying queries; "passes alone" is not a fix.

#### Measure overlay geometry in a real browser and interpret odd numbers against the algorithm

**Seen in:** zen-ui (once)

**What happened:** Popover and tooltip had to match Radix's side, align, offset, flip and arrow behaviour.

**Fix:** Driver scripts print, per side, `data-side`, the gap versus `sideOffset`, alignment delta, arrow centre versus trigger centre, open delays (about 960 ms against a 700 ms minimum) and focus after Escape. A "bottom: gap -90px" reading was a correct flip (36 px of room below a 54 px panel). Shared placement moved to one module, and the popover spec reran before the tooltip was built on it.

**Rule:** For interaction-heavy UI, assert numbers in a real browser and explain anomalies before "fixing" them.

#### A race that will not reproduce: find what is serialising the work

**Seen in:** a YouTube web-dev lecture series (once)

**What happened:** A lecture needed the classic stale-response race in type-ahead search, but bursts stayed clean.

**What's beneath:** The browser queued requests on one keep-alive socket, and Node's event loop ran the heavy filters one at a time, so responses could not arrive out of order.

**Fix:** Diagnose with resource timings; send `connection: close` so requests use parallel sockets; precompute the search haystack so the declared jitter dominates. Then: 1 of 8 bursts stale without the `AbortController` guard, 10 of 10 clean with it.

**Rule:** If a known bug will not reproduce, find the serialiser; show failure and fix under identical conditions.

#### PDF page copying follows object references: park links first

**Seen in:** browser-tools (once)

**What happened:** Extracting one page of a 50-page linked document wrote all 50; split-by-size weighed parts with their linked pages; merging a file with itself cross-linked the copies.

**What's beneath:** pdf-lib's `copyPages` copies everything an object references. A link annotation's `/Dest` holds a page reference, which pulls that page into the file outside the page tree. `/P` parent references and `/B` beads do the same.

**Fix:** A shared `links` module: replace page references in destinations with page numbers and delete `/P` and `/B`, copy, then relink to the new copies or drop links whose target was not copied. Six failing tests first.

**Rule:** Any PDF page copy must handle inter-page references; test with a linked fixture and count page objects in the file.

#### Hand-rolled Markdown table parsing: the delimiter row must match the header's cell count

**Seen in:** collab-docs (once)

**What happened:** An importer treated `a | b` followed by `---` as a table, and crashed with `RangeError: Index 1 out of range` on a row without a pipe.

**What's beneath:** In GFM, a delimiter row with a different cell count is not a table (`---` is then a setext heading or a thematic break). A table continues until a blank line or another block starts, even through rows with no pipe; short rows are padded and long rows truncated.

**Fix:** Check the counts, continue rows until a block boundary, normalise row width; add export-then-import round-trip tests.

**Rule:** Write parsers against the spec's edge cases, not the happy path.

### Data and domain modelling

#### Put behaviour switches on the container that owns the shared structure, not on each record

**Seen in:** crm-saas (once)

**What happened:** The user asked whether a per-record "project type" should decide whether a record behaves as a project, a sales deal or a ticket.

**What's beneath:** The type was a free dropdown used for filtering. If it drove behaviour, changing one record's type mid-life would swap its stages and required fields (its current stage might not exist under the new type), and one board would mix cards with incompatible stages. The group already owned stages, form schema, custom fields, card layout and automation rules.

**Fix:** Each group gets a `kind` (project, sales, issues); existing groups default to project, so nothing changes. Kind drives naming ("Deal", "Ticket"), templates and gating of kind-specific features in UI and server; changing kind rewrites no data. Outcomes generalised to success/failure with per-kind reasons.

**Rule:** Attach behaviour-switching config to the aggregate that owns the shared structure.

**Working with the LLM:** The model claimed "tickets may be too heavy as projects"; the user asked "aren't they separate documents?". The model checked, retracted, and reframed the real risk as query cost at volume, then added a 100k-ticket test to the spec. Push back on vague performance claims with "show me the code path".

#### Derived safety states come from one server function, and "unknown" beats a stale answer

**Seen in:** a client work-ticket project (once)

**What happened:** A ticket could look valid while a gas retest was overdue or a crew member's training had expired; board, register, print and CSV could each derive validity differently.

**Fix:** One server function computes "effective authorisation" with reasons (lapsed gates, missing accountable people, area holds), shown everywhere. Lapsed gates stay lapsed until an explicit suspend/resume, so a passing retest alone does not silently re-authorise. Offline, every badge shows "Unknown".

**Rule:** Compute derived states once on the server; when you cannot refresh, say "unknown", not the last answer.

#### Snapshot a decision with its inputs' versions at the moment it is made

**Seen in:** a client work-ticket project (once, same family as other at-sign-in columns)

**What happened:** A worker's eligibility to join a crew depends on credentials, induction, blocks, firm standing and a requirement-matrix version, all of which change later.

**What's beneath:** Recomputing later answers "is the worker eligible now", not "was the worker eligible at sign-in". For an audit trail those are different questions.

**Fix:** Each sign-in stores an immutable eligibility snapshot (reasons, matrix version, evaluated_at); the crew row points to it; the table's update trigger was extended to keep the new column unchanged. Live authorisation separately counts workers whose eligibility lapsed since activation.

**Rule:** Store regulated decisions with their inputs; show the live state separately; never re-derive history.

#### "Plus N months" overflows at month end

**Seen in:** a client work-ticket project (once)

**What happened:** A reviewer flagged credential validity "N months from issue".

**What's beneath:** Go's `AddDate(0, n, 0)` normalises overflow: 31 January plus 1 month is 3 March (2 March in a leap year), so a validity runs days longer than intended. Many date libraries behave this way.

**Fix:** A red test with a month-end issue date, then clamp to the last day of the target month.

**Rule:** For month-based periods, clamp to month end and test starts on the 29th to 31st.

#### A degenerate distance can invert "nearest"

**Seen in:** a client logistics project (once)

**What happened:** Branches in the same city were invited in the last distance circle instead of the first. An empty routing setting also silently used public demo servers, sending addresses off-network.

**What's beneath:** Geocoding started at city level and added the street only if that failed, so every branch in a city got the same pin. The routing engine returned 0 m between identical points, the code stored that as `ZERO_RESULTS`, circles matched only `OK` pairs, and same-city pairs fell through to the nationwide fallback. A failed matrix fill was only a warning.

**Fix (recommended):** Geocode the most specific address first; treat identical pins as a data error with an admin screen to fix pins; self-host the routing and geocoding services and fail hard if unconfigured; alert on failed fills; load-test the matrix at real counts (the engine's default limit is 100 locations).

**Rule:** In any ranking by distance, decide what 0 and "no result" mean; never default production config to public demo services.

#### Configuration bundles are data: transactional, reversible, and tested by the flows they enable

**Seen in:** erp-port (once)

**What happened:** The owner wanted industry setups (IT services, manufacturing, trading).

**Fix:** Build on the existing reversible Setup Pack (switching off removes what it made and keeps what the user changed). Add a savepoint per record, `_update` and `_append` operations, and a hidden-workspace record. Ship each preset as JSON with an end-to-end test of the business flow it enables (for IT services: timesheet to invoice with deferred revenue and withholding tax). Test the engine on a small fixture preset: preview, apply, refuse a second apply, switch off, restore.

**Rule:** Test presets by the outcomes the business cares about, not by record counts.

#### Let a localisation app change core metadata through a declarative override

**Seen in:** erp-port (once)

**What happened:** Invoice names were 19 characters; the tax portal accepts at most 16.

**Fix:** App-shipped property setters (applied while the app is installed) set shorter naming series. A `PreviewName` hook returns the next name without consuming a number, so the country app can refuse over-long names for registered companies.

**Rule:** Country rules stay in the country app; the core gains only a generic mechanism.

#### Statutory codes and rates in shipped content: verify on the web, mark them "verify", make them configurable

**Seen in:** erp-port (several times)

**What happened:** Presets needed service codes and withholding/collection tax sections; one collection rule had been withdrawn from a recent date.

**Fix:** Search the web for each code family instead of relying on memory; keep a visible "verify against the current notification" marker in data and commits; store rates as records, not constants.

**Rule:** Every statutory number gets a source check and a visible verify marker.

#### Set limits from real usage, scoped to the role that is the risk

**Seen in:** nl-to-sql (once)

**What happened:** A first draft limited everyone's glossary edits to 30 per minute, but the project's own seed script saves 68 entries in a minute as an admin.

**Fix:** A limiter with a fake clock in unit tests; one helper for 429 with `Retry-After`; question limits per user; glossary limits only for members' proposals. The evals runner learned to wait out 429s. The spec change went in its own commit with the reason.

**Rule:** Check every limit against your own scripts and the busiest legitimate workflow before shipping.

#### Value-redaction regexes need apostrophes in their tests

**Seen in:** nl-to-sql (once)

**What happened:** Before an error goes back to the LLM, quoted values are replaced with `<value>`. In `can't convert 'Mumbai' to int`, the apostrophe in "can't" paired with the next quote, so `'Mumbai'` reached the LLM, in every SQL dialect too.

**What's beneath:** `'[^']*'` pairs any two quotes; it has no idea which quote opens a value.

**Fix:** A red test, then a regex where a quote opens a value only when it is not inside a word; re-run all mutations.

**Rule:** Treat any redaction gap as a privacy bug in every dialect; test apostrophes, nested and escaped quotes.

#### A literal fast path is valid only for the match semantics it implements

**Seen in:** a regex engine port (once)

**What happened:** After adding a pure-literal fast path (search alternations of literals with Aho-Corasick/Teddy), a test failed: `regexes="abc|a" haystack=abc got [0,3] want [0,1]` in "earliest" mode.

**What's beneath:** Leftmost-first returns the first alternative that matches at the leftmost position (`abc`). "Earliest" asks for the match that ends first (`a`), so `is_match` can stop as soon as possible. The literal searcher implements only leftmost-first. Rust's regex crate builds this bypass only for leftmost-first for this reason.

**Fix:** Skip the literal path for earliest searches; add random tests rich in literals.

**Rule:** For each fast path, list the modes under which it computes the same function as the general path, and gate it on exactly those.

#### Build demo state by driving the real API as the demo users

**Seen in:** a client work-ticket project (recurring)

**What happened:** A demo needed an active ticket with one eligible and one ineligible worker.

**Fix:** A script signs in as each demo user (cookie jar, CSRF header) and drives the ticket through raise, approve, issue and accept. Only reference rows go in through SQL, in one transaction.

**Rule:** Push state-machine objects through the API so every invariant holds; script it to rerun after each reset.

### Navigating and reusing a codebase

#### Search for existing implementations and capabilities before writing new ones

**Seen in:** paint-app, erp-port, vector-editor (several times)

**What happened:** The agent built a new vector gradient module with its own stop interpolation, then found the app already had one (`sampleStops`, with midpoints and reverse). In erp-port, a new `daysBetween` clashed with an existing one at compile time. In vector-editor, single-line fonts needed zero renderer changes once the agent checked that paths support open subpaths, the path renderer strokes the SVG `d`, and paths already export, hit-test and edit.

**Fix:** Grep for the concept before writing; adapt to the existing shape; copy the return shape of the nearest existing API (`strokeText` mirrors `tex()`). The gradient work also found a bug: switching linear to radial kept the linear aim.

**Rule:** List the capabilities a feature needs and grep which exist before designing; two copies of the same math drift.

**Working with the LLM:** The model invented a `Y.animate` API in its doc and test; the e2e test caught it. Always grep for the real exported name.

#### Build a new persisted feature by tracing the closest existing one end to end

**Seen in:** paint-app (several times)

**What happened:** Adding artboards: document-level rectangles that are saved, undoable, and moved by canvas resize and image scaling.

**Fix:** Saved selections had the same lifecycle. Grep every `savedSelections` site (database, file manifest, import, export, editor load, autosave, resize, scale) and add artboards at each. For a new tool, grep every registration of an existing tool (type union, keybindings, palette, toolbar, labels). Additive manifest keys keep old readers working.

**Rule:** Ask "which existing feature has the same lifecycle?" and use its call sites as the checklist.

#### Keep each third-party component behind one adapter module you own

**Seen in:** hobby-os (several times)

**What happened:** The owner asked that sound and Wi-Fi pieces stay swappable.

**Fix:** Volume goes through one file that shells out to `amixer` today; Wi-Fi is driven from one module, and the panel reads only that service's state files. Each spec says what a swap would touch. The agent picked `wpa_supplicant` because `iwd` needs a D-Bus system bus, and recorded the alternatives.

**Rule:** One adapter per third-party piece, plus a spec section "what a swap touches".

#### When docs are thin, read the shipped package: types, bundled docs, then dist chunks

**Seen in:** an inbox frontend, a local code-agent gateway (several times)

**What happened:** The `.d.ts` files of a component library gave props but not visual variants or the DOM and ARIA a component renders. A VS Code extension's docs did not say which fields it sends.

**Fix:** `grep -l "tabsListVariants" dist/index*.js`, then `grep -o 'pills: *"[^"]*"'` and `cut -c1-400` to keep minified lines readable. For the extension, grep the bundled `out/extension.js` by function name to find the exact request body.

**Rule:** The shipped JavaScript is ground truth when docs are thin.

#### Unit-testing a module with import-time side effects needs stubs before a dynamic import

**Seen in:** vector-editor (several times)

**What happened:** `bun test` reported "Unhandled error between tests" at `document.documentElement.setAttribute(...)` in the app store.

**What's beneath:** Static ES imports are hoisted and evaluated before any test code, and Bun has no DOM. The store applies the theme at module top level, so importing it throws before tests run.

**Fix:** Set `globalThis.document ??= {...}`, `crypto`, `window`, an in-memory `localStorage`, mock UI modules, then `await import("./module")`.

**Rule:** Keep logic in pure modules with no import-time side effects; reuse one stub preamble when you must import the store.

### Build, packaging and Linux desktop integration

#### Cross-builds into a sysroot: pkg-config and stored configure paths point at the wrong tree

**Seen in:** hobby-os (twice: libX11, Qt)

**What happened:** libX11's configure could not find keysym definitions after xorgproto was installed into the sysroot. Separately, `qt-configure-module` failed with `Could not find toolchain file` / `Ninja not found` in a different container layout.

**What's beneath:** pkg-config returns `includedir` from the `.pc` file as installed (`/usr/include`), which is the build container's tree unless `PKG_CONFIG_SYSROOT_DIR`/`PKG_CONFIG_LIBDIR` are set. `qt-configure-module` replays absolute paths recorded when qtbase was configured.

**Fix:** Pass explicit options (`--with-keysymdefdir=$SYSROOT/usr/include/X11`); build Qt modules with plain `cmake -S ... -G Ninja` and Qt on `CMAKE_PREFIX_PATH`. Copy `COPYING*` for licences that span several files. Follow the existing per-library build script pattern (stamp, sysroot install, licences dir).

**Rule:** When cross-building, set the pkg-config sysroot variables and check any configure result that names a host path.

#### On an immutable `/usr`, build every index and cache at image time, and take exit codes from the tool's source

**Seen in:** hobby-os (once)

**What happened:** The spec said "no man database; man finds pages by path" and "`man` exits 1 when not found, as everywhere". The VM test showed `outdated mandoc.db lacks less(1) entry` on every lookup and exit code 5. `man -w xz` printed `lzcat.1`.

**What's beneath:** mandoc's `man` always checks for `mandoc.db`. Exit codes are tool-specific: mandoc uses 5 (`MANDOCLEVEL_BADARG`), man-db uses 16. xz installs `lzcat.1` and others as symlinks to `xz.1`. Stale-index problems exist only when the page set can change; on a read-only image, an index built once is correct forever.

**Fix:** After copying pages, run mandoc as `makewhatis` (it picks behaviour from argv[0]) inside the toolchain container to write the db. Correct spec and test to exit 5; test `man xz` by page text, not path.

**Rule:** On immutable images, generate man db, font cache, ldconfig and icon caches at build time; get exit codes from the source.

**Working with the LLM:** A spec written while the owner was away had two confident errors. Have the model read upstream source before writing behavioural claims into a spec.

#### Desktop-entry field codes (`%f %F %u %U`) declare that an app accepts files

**Seen in:** hobby-os (once)

**What happened:** Designing "Open with" without a MIME database or content sniffing.

**What's beneath:** Per the Desktop Entry spec, `%f`/`%F` (local files) and `%u`/`%U` (URLs) in `Exec` are placeholders expanded at launch and dropped when no file is passed. Their presence says "takes files".

**Fix:** Parse `takes_files` from `Exec`; restore upstream values in shipped entries (`featherpad %U`, `geany %F`). Adding the struct field broke 9 literal constructors and one test expectation.

**Rule:** When repackaging apps, keep upstream field codes; dropping them silently disables "open with".

#### Measure the real payload before you fix sizes or budgets

**Seen in:** hobby-os (twice; full story in chapter 14)

**What happened:** A system image planned from download sizes was twice its fixed A/B slot after adding a browser.

**Fix:** `du -sh` the unpacked tree, run the compression experiment, and size fixed layouts with headroom; flag any layout change as a compatibility break.

**Rule:** Plan sizes from measured, unpacked bytes.

#### `sudo npx` under nvm fails: sudo resets PATH

**Seen in:** browser-tools (once)

**What happened:** `sudo npx playwright install-deps` gave "npx: command not found".

**What's beneath:** nvm installs Node in the home directory; `sudo` uses `secure_path`, which does not include it.

**Fix:** Install only the missing library (`sudo apt-get install libwoff1`), or `sudo env "PATH=$PATH" npx ...`. The user runs sudo in their own terminal.

**Rule:** Give the user the smallest exact privileged command plus a fallback; never run sudo yourself.

#### Free disk space by category: rebuildable for free, costs money to rebuild, deliverable

**Seen in:** a YouTube story channel (twice)

**What happened:** A render failed with `No space left on device` (ffmpeg -28); later the user asked to clean up.

**Fix:** `df -h`, `du -sh` per build folder, sizes per file type. Delete caches the project's AGENTS.md marks safe (intermediate WAVs, frames: 17 GB). Keep paid TTS clips. Ask with a multi-select before deleting rendered videos outside `final/`. Leave other tools' caches alone. Log what was deleted. The estimate was 4.1 GB but 19 GB went; say so.

**Rule:** Delete only the free-to-rebuild group without asking; admit when your estimate was wrong.

#### Markdown to PDF with no pandoc: python-markdown plus headless Chrome

**Seen in:** a one-off document task (once)

**What happened:** A 1,200-line spec needed to become a PDF; pandoc, wkhtmltopdf and weasyprint were missing, Chrome was present.

**Fix:** `pip install --target <scratch>/pylib markdown`; convert with `tables`, `fenced_code`, `toc`, `sane_lists`; add print CSS (`@page { size: A4 }`); `--print-to-pdf`; check page count and open the first pages. The report said that only 3 pages were inspected.

**Rule:** Probe available tools first; install helpers into a scratch dir; state how much of the output you checked.

#### A plugin installed mid-session is not loaded until the next session

**Seen in:** a YouTube story channel (once)

**What happened:** The agent installed a Claude Code plugin; the user typed its slash command in the same session.

**What's beneath:** Plugins, hooks and slash commands are read when a session starts.

**Fix:** Read the command file and run the script it wraps directly. Tell the user the plugin runs from its clone folder, which must not move.

**Rule:** To use a just-installed command now, run what it wraps.

### LLM apps and local model serving

#### Strict request validation must log which rule rejected a request

**Seen in:** a local code-agent gateway (three rounds of the same issue)

**What happened:** VS Code's Continue extension got a 400 from the gateway, whose log said nothing: rejected bodies became a plain 400 without logging, to avoid leaking prompts. Reading the extension bundle showed it sends `stream_options`, `frequency_penalty`, `presence_penalty`, refused by deny-unknown-fields. The remaining 400 was a limit: Continue asks for `max_tokens: 4096` (cap 2048) and sends unlimited stop words (cap 4). Later it added `parallel_tool_calls: false`.

**Fix:** Log the field or limit name, never content (`limit="max_tokens above AGENT_MAX_OUTPUT_TOKENS"`). Accept the extra fields with range checks. Set client-side `maxTokens` and `maxStopWords`. Grep the client's whole tool-request path once, to stop fixing one field per round.

**Rule:** Every validation rejection logs a machine-readable reason; read what a third-party client really sends before shipping strict validation.

#### Continue reads `~/.continue/config.yaml`, and sends native tools only to models it recognises

**Seen in:** a local code-agent gateway (twice)

**What happened:** A model config written to a project example file had no effect. Later, Agent mode with a custom model name answered with a code block in plain text; the same model made correct tool calls via curl.

**What's beneath:** Continue creates and reads its own global config. For the OpenAI provider it decides native tool support from a hard-coded list of name patterns; unknown names fall back to describing tools in the system message, so the model answers in text and no `tool_calls` arrive.

**Fix:** Back up and write the global config (chmod 600, reload window); add `capabilities: [tool_use]` to the model; start a new chat (old history holds text-mode tool instructions). Turn off telemetry for an offline product.

**Rule:** Confirm a tool's real config path before writing config; for custom model names in Continue, always declare capabilities.

**Working with the LLM:** The model first put a real token into a project example file. Keep examples on placeholders; secrets go in user-level config.

#### Tool calling is a model capability: bisect gateway versus model, and inspect the rendered template

**Seen in:** a local code-agent gateway (once)

**What happened:** A 3B coder model returned a JSON code block instead of `tool_calls`, even with `tool_choice: "required"`, 6 of 6 times.

**What's beneath:** llama-server renders the model's chat template with the tools (asking it to wrap calls in `<tool_call>` tags) and then parses that format from the output. If the model does not reliably emit the format and output is not grammar-constrained, nothing parsable comes back.

**Fix:** Send the same request straight to llama-server (same result: gateway cleared). `GET /props` to check the template has tool sections; `POST /apply-template` to see the exact prompt. After checking RAM, CPU and disk and asking the user, download a 4B instruct model (checksum verified, resumable `curl -C - --retry 3`): 6 of 6 proper tool calls and a full round trip. Serve it under a new alias so it is clear which model answers.

**Rule:** Choose local models for agents by measured tool-call behaviour (N runs at temperature 0), not by "coder" in the name.

#### Return `503 model_starting` with `Retry-After` while the model loads

**Seen in:** a local code-agent gateway (once)

**What happened:** After a llama-server restart, requests failed with a generic `502 upstream_error`, and a bug was suspected; llama-server was answering 503 "loading model".

**Fix:** Map upstream 503 and connection refused to `503 {"error":"model_starting"}` with `Retry-After: 5`; never forward the upstream message (it may contain file paths). Tests with a fake 503 server and a closed port. Scripts wait on `/health` in an until-loop.

**Rule:** In any proxy, distinguish transient (503 + Retry-After) from failing (502/504) upstream states.

#### When a small model repeats a format mistake, change the data layout, then accept unambiguous variants

**Seen in:** a local code-agent gateway (once)

**What happened:** Answers cited `[102]` instead of excerpt numbers `[1]..[4]`. A prompt instruction against it did not help.

**What's beneath:** Excerpt lines were rendered as `  102 | code`. A small model copies the most salient numbers next to the quoted text into the citation format; in-context patterns beat instructions.

**Fix:** Render lines as `L102 | ...`. Server-side, resolve a number that falls inside exactly one excerpt's shown lines as a citation of that excerpt, shown as a clickable `L110` chip.

**Rule:** Fix the prompt's data layout, not only its instructions; tolerate unambiguous variants in post-processing.

**Working with the LLM:** An edit to the system-prompt string put unescaped quotes into a Rust string literal, and the dev server silently failed to restart. Rebuild before restarting after editing string-heavy code.

#### Probe a new embedding model's real contract before writing its client

**Seen in:** a local code-agent gateway (once)

**What happened:** Adding hybrid retrieval with a small local embedding model and pgvector.

**What's beneath:** Embedding models differ in pooling, end-token handling and query instructions; a wrong guess degrades retrieval silently.

**Fix:** Download via `.part` then rename; check sha256 against the hub's LFS id. Start a throwaway server and probe `/v1/embeddings` and `/tokenize` (the tokenizer already appended the end token). Queries get an instruction prefix, documents do not. The client validates size, count, order, dimension and finiteness. Merge lexical and vector rankings with reciprocal rank fusion, which needs no score calibration. A manual ranking check without the query instruction was misleading at first.

**Rule:** For any new model dependency: checksum, probe its API and tokenizer, reproduce the server's preprocessing when debugging, and validate responses as untrusted.

#### Sizing guidance after the model's cutoff: read the code's limits, cross-check sources, lead with blockers

**Seen in:** a local code-agent gateway (once)

**What happened:** The user wanted a plan for deploying to a bigger server; model releases had moved past the agent's training data, and web sources disagreed on versions.

**Fix:** Read current settings from the code first. Search, then have a sub-agent read two sources and return one comparison table. The doc leads with blockers (no TLS, only one engine tested, lexical-only retrieval, no metrics), then hardware tiers, engine choice by user count, and the budget rule prompt tokens + max output <= context. Licences with extra clauses are flagged for legal review.

**Rule:** For anything after the knowledge cutoff, search, cross-check, and say where sources disagree.

**Working with the LLM:** The model stated its cutoff and why it searched, and used a sub-agent to keep page dumps out of its context.

### Research techniques

#### Identify a site's stack from raw HTML, headers and DNS, not from a summarising fetch

**Seen in:** browser-tools (once)

**What happened:** Before porting a reference tool's tool catalogue, the fetch sub-agent returned stripped text with no stack clues.

**Fix:** `curl -sL -A "Mozilla/5.0" -D h.txt` a few pages; grep `Server`, `cf-` and `x-` headers, `/_next/static/chunks/turbopack-*` (Next.js with Turbopack), Tailwind v4 idioms; `dig` NS and A records (Cloudflare, no Vercel headers: likely a static export). Say what cannot be ruled out. Scrape categories into a TSV and `comm` slugs against your own. Note size budgets you must not copy.

**Rule:** For "what is X built with", fetch raw bytes and headers.

#### Bot-protected sites return a challenge page; fetch the file from a mirror or local copy

**Seen in:** hobby-os (once)

**What happened:** Fetching a Wayland protocol XML from a GitLab instance returned an "Access Denied" proof-of-work challenge; the summariser reported "page doesn't contain the info".

**Fix:** `curl -fsSL` the same file from a mirror's raw URL into a scratch dir and grep it; or use the copy already installed in the sysroot.

**Rule:** For specs, read the authoritative file, not a summary of a page.

#### For a fast-moving framework, the installed package is the source of truth

**Seen in:** a tutorial-publishing project (recurring)

**What happened:** Web results disagreed about what a new Angular major version contains.

**Fix:** Scaffold a lab app with the exact CLI version and pin dependencies; probe exports with `node -e "import(...)"`; grep the installed `.d.ts` for `@publicApi` tags; check that strict template checking is on with an example that must fail. The agent also caught itself writing an unchecked claim into the plan and verified it.

**Rule:** Search results give leads; installed types and real compiler output give facts. Claims in plans get the same check as claims in posts.

#### Use primary data and primary sources for numbers

**Seen in:** a YouTube creatives pipeline (several times)

**What happened:** Checking "Linux runs all of the TOP500": the XML had no OS column, and the xlsx failed with `There is no item named 'xl/sharedStrings.xml'`. A news Short was built on an analyst estimate, but the publisher's own press release gave a figure about twice as high, which became the twist; a rounded figure quoted by outlets was replaced by the record-keeper's exact number.

**What's beneath:** An xlsx is a zip of XML; strings may be inline in the sheet rather than in a shared-strings part.

**Fix:** List the zip members and read the sheet XML directly. For news, find the company's release before scripting; attribute estimates as estimates. Run Python with `-I` on downloaded files.

**Rule:** Compute statistics from the dataset and quote the primary source.

#### Read a government file-format spec from its spreadsheet with the standard library

**Seen in:** erp-port (once)

**What happened:** A tax return upload format is published as old `.xls` workbooks; no spreadsheet libraries were installed.

**Fix:** Download the official file into its own scratch dir; `soffice --headless --convert-to xlsx`; read with `zipfile` + `xml.etree`, dumping each record type's field table; read the general notes in full. That revealed the form was being renumbered for the next financial year, so the writer supports both layouts. State what was not validated (the official validation utility).

**Rule:** Generate statutory files from the official spec, version-aware.

#### When a list API seems to ignore parameters, fetch one record

**Seen in:** erp-port (once)

**What happened:** A list endpoint returned rows with empty fields, and an earlier query crashed with `KeyError: 'data'`.

**Fix:** Print the raw body; then `GET` a few single records to see whether the data is missing or the list endpoint drops `fields`.

**Rule:** Print the raw response before parsing; test one record before trusting a bulk query.

#### Mine earlier prototypes before writing a spec

**Seen in:** nl-to-sql (once)

**What happened:** The user pointed to two earlier internal NL-to-SQL prototypes.

**Fix:** Shallow-clone into scratch, read design docs then code, fold lessons into the spec, delete clones. Kept: send memory as a per-turn summary (question, SQL, columns, row count), not raw transcripts; no separate intent-classification call; resolve values by searching marked columns; treat glossary abbreviations as unverified until checked against master data.

**Rule:** Earlier prototypes record failed experiments for free; cite them in the spec.

### Working practice with an agent

#### After a disconnect, rebuild state from the tree and plan from a drift matrix

**Seen in:** browser-tools, erp-port (several times)

**What happened:** "We got disconnected." The agent had no memory of the session, and about 40 uncommitted tool folders existed.

**Fix:** `git status`, `git diff --stat`, `git log -3`, typecheck, tests. Group typecheck errors by regex: 20 pages not registered, 27 tools without copy, tests importing modules that do not exist yet (an interrupted test-first round). Build a matrix of which parts exist per item; wire the complete ones with one script; check one in the browser.

**Rule:** On resume, report state and a plan before acting; orphaned test-first files are unfinished work, not bugs.

#### Read the binding constraints from the official submission page first

**Seen in:** a YouTube creatives pipeline (once)

**What happened:** The brief said 55-60 s; the agent proposed 90 s using the channel default and delivered 1:31. The submission form required 20-30 s.

**Fix:** Keep the long version; write a new 5-beat script; fit it by tuning voice speed and pauses from the voice manifest durations before rendering (29.5 s).

**Rule:** List hard constraints (length, format, banned content, disclosure) from the official submission page; never replace a brief's explicit number with a house default.

#### Record spoken decisions in the spec and the agent guide, with open questions and rule conflicts

**Seen in:** a production-scheduling project (once)

**What happened:** The user said the pilot takes ERP data as uploaded Excel/CSV, but the requirements still demanded live write-back.

**Fix:** Edit the requirement sections; add a line to AGENTS.md so agents do not build the integration; list open questions (templates, replace or append, bad rows); flag that `.xlsx` support needs a new dependency, which project rules forbid without approval.

**Rule:** Write each decision where it applies and point out conflicts with project rules before implementing.

#### Scripted password input must follow the first command that actually prompts

**Seen in:** a YouTube Linux course (several times)

**What happened:** A recording chain typed the password after a command that did not prompt, so the password ran as a shell command and the next real prompt got garbage. One prompting `sudo` was hidden inside `PID=$(sudo ...)`.

**Fix:** Move the password line after the first prompting command, including inside command substitutions; audit every step file.

**Rule:** Treat sudo's credential cache as script state, and fix a bug class across all files.

#### Write forward promises into the plan the moment you make them

**Seen in:** a YouTube Linux course (once)

**What happened:** Video 3 promised that video 4 would show `systemctl stop` sending TERM first.

**Fix:** Add "Promised by video 3 (must be in video 4)" to `PLAN.md` immediately.

**Rule:** Every forward reference goes into the plan so a later session sees it.

#### Plain-language rewrites: pilot, then batch with a lint and code-unchanged invariants

**Seen in:** a Zig guide (several times)

**What happened:** The user wanted the guide in simple language; a repo lint flags -ing forms, progressive and perfect tenses, passives, and long sentences.

**Fix:** One section per commit, sentence-level only; concrete case before the rule; common words; jargon explained at first use; no idioms; code and expected outputs unchanged; lint hits in quotes called out as false positives.

**Rule:** Make style checkable with a lint and reviewable with small commits.

## Checklist

- Show every new test, lint rule, gate or grader failing on a known-bad input.
- Gate on exit codes, not on grepped counts of coloured output.
- Keep grep gates empty: fix harmless hits, fix false positives in the checker.
- Regenerate committed derived artefacts after building, and grep them for your change.
- Snapshot generated outputs before a refactor and compare byte for byte after.
- Write scripted edits all-or-nothing; inspect the tree after any abort.
- After automated merges, check for duplicate object keys and list entries.
- After changing a shared function's meaning, visit every caller.
- Grep for an existing implementation before writing a utility.
- Trace the closest existing feature's call sites before adding a persisted feature.
- Store attached data in its owner's local frame; derive views from one source.
- Compute curve bounds from derivative roots in the displayed frame.
- Test accumulators and samplers with very small events and at high zoom.
- Clamp centre-anchored text to safe margins; test with the longest string.
- Run every model type with only required fields through render and export.
- Use a full document load for routes that need their own headers.
- Never chain `setTimeout` in work that must finish in a hidden tab.
- Replace fixed sleeps in UI specs with retrying queries; reproduce flakes under CPU load.
- Snapshot regulated decisions with their input versions; show "unknown" when stale.
- Clamp month arithmetic to month end.
- Check every rate limit against your own seed scripts.
- Log the rule name (never content) on every validation rejection.
- Verify post-cutoff facts against installed packages or primary sources.
- Fetch raw bytes and headers for research, not summaries.
- On resume after a disconnect, report state and plan before acting.

## Rules for CLAUDE.md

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
