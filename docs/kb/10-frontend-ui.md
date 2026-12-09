# 10 · Frontend, UI, graphics and design tools

> This chapter covers the browser side of the team's work:
>
> - SolidJS and React reactivity, CSS layout and the cascade, theming and fonts, accessibility, browser testing
> - the zen-ui component library (four bindings plus an Angular port)
> - canvas and WebGL rendering in the paint and vector editors (paint-app, vector-editor, paint-native)
> - collaborative editing with Yjs and ProseMirror (collab-notes/collab-docs)
> - canvas-rendered video (anim-engine) and the hobby-os Wayland display server
>
> Frontend bugs are hard for an LLM to catch, because most of them produce no error. A wrong CSS token, a lost focus ring, a stale reactive read, a blank WebGL readback or a label that names nothing all compile, typecheck and often pass unit tests.
>
> The lessons below show how these failures work, so you can tell when the model's "it works" is only "it compiled", and so you know which measurement will show the truth.

## Mental models

### 1. Fine-grained reactivity: who is listening, and who owns the listener

SolidJS components run **once**. After that, only *tracking scopes* re-run: JSX expressions, `createEffect`, `createMemo`. A scope subscribes to every signal or store field it reads **while it executes**. This includes reads hidden deep inside helper functions. Two consequences follow:

- **Dependencies are dynamic and invisible.** If an effect calls `savePanelOpen()`, and that helper reads `layout.open[id]`, then the effect now depends on the layout. Change the layout and the effect re-runs. `untrack(...)` and `on(dep, fn)` are how you say "only this".
- **Ownership is synchronous.** Every effect and memo is created under the *current owner*, so that it can be disposed later. The owner is a dynamic-scope variable. It is set while `render` or a component body runs, and it is gone after an `await` or inside a `.then()`. Computations created there are orphans. Solid warns: "computations created outside a `createRoot` or `render` will never be disposed".

```
render(App)  ── owner: App
  └ Editor() ── owner: Editor
       createEffect(...)        tracked, disposed with Editor
       await load()             ── owner is now NULL ──
       createEffect(...)        orphan: leaks, warns
       props.name               creates an unowned memo: leaks
```

Equality is by reference. A signal set to a new object literal with the same content still notifies. A store mutated in place keeps the same reference, so code that watches `props.rows` *as a reference* never fires. Solid tracks reads of fields, not identities. React is the opposite model: the component function re-runs on every render, and memoisation depends on referential equality of dependency arrays. `props.events ?? []` creates a new array on every render and defeats `useMemo`.

Identity also controls **DOM lifetime**. `<For>` keys DOM nodes by item reference. If a host re-creates the array of objects, every row is "new" and is disposed and rebuilt. That kills focus, pointer capture, open menus and scroll position. `<Index>` keys by position and keeps the nodes.

### 2. The cascade and intrinsic sizing: why CSS "does nothing"

When two rules set the same property, the browser picks the winner in this order: origin and `@layer` first, then **specificity**, then **source order**. Source order only breaks ties. So:

- A reset rule `[type="button"] { background: transparent }` has specificity (0,1,0), the same as the utility `.zen-bg-primary`. Import the reset *after* the library and every button becomes invisible.
- A more specific rule (`html[data-density=dense] .dock__x`) beats a later, less specific one (`@media (pointer: coarse) .dock__x`). Order does not help.
- The user-agent rule `[hidden] { display: none }` has the lowest priority of all. Any author `display: flex` beats it.

Layout has hidden *minimums*. Flex items default to `min-width: auto` and `min-height: auto`, which means "never smaller than my content". `1fr` means `minmax(auto, 1fr)`. An implicit grid track is `auto`. A percentage height resolves only against a parent with a *definite* height, and `min-height` is not definite. With `box-sizing: content-box`, `width: 100%` plus padding is wider than the parent. Nearly every "it overflows on phones" bug in this chapter is one of these minimums. The fix is to remove the minimum (`min-width: 0`, `minmax(0, 1fr)`, `border-box`) along the whole chain from the viewport root to the scroller.

Silent failures are the norm. An undefined custom property makes the declaration "invalid at computed-value time", so the property falls back to its inherited or initial value. An atomic-CSS class that no preset defines generates no CSS. Neither one produces a warning.

### 3. The GPU is a remote, stateful, asynchronous machine

WebGL is a **global state machine**. Scissor box, viewport, bound framebuffer and blend mode persist until someone changes them. A helper that changes them and does not restore them breaks the next caller. The canvas 2D context works the same way (`textAlign`, `globalAlpha`, `filter`).

The GPU also runs **behind** the CPU in a queue. `gl.readPixels` into client memory forces the CPU to wait until every queued command has finished (a pipeline stall). That costs about 100 ms at 4K. Asynchronous readback (pixel buffer object plus `fenceSync`) avoids the wait.

Cost scales with **pixels touched**. A 3840×2160 RGBA16F target is about 66 MB. A full-document pass per frame at 60 fps is gigabytes per second. A fast desktop GPU hides this. A laptop GPU does not.

Finally, the context can be **lost** at any time (memory pressure, driver reset, iPadOS reclaiming memory). After loss, `gl.create*` returns `null` and `readPixels` returns zeros **without throwing**. Any save that reads from the GPU can therefore write a perfectly valid, completely blank file.

### 4. Coordinate spaces: every number belongs to a space

A drawing app has at least four spaces: document/world, element-local (unrotated frame), canvas-local pixels (after pan, zoom and rotation), and window pixels (`clientX`). The canvas element does not start at (0,0) once docks and toolbars exist. Bugs appear when a value from one space is used in another: overlays offset by the dock width, "the middle of the screen" used as "the middle of the drawing", handles drawn in the unrotated frame while the shape is drawn rotated, a bounding box rotated but not sheared or flipped.

```
world ──elementMatrix(el)──▶ placed shape
world ──view (pan, zoom, rotate, flip)──▶ canvas-local
canvas-local ── + canvasOrigin (dock insets) ──▶ window
```

The rule that fixes this whole class: one function per conversion, named by its *target* space (`worldToWindow`, `toCanvasLocal`), and one matrix function that copies the renderer's exact transform order. Use it in rendering, in the selection overlay and in hit-testing.

### 5. The accessibility tree is what screen readers and test tools see

Browsers compute an accessible name for each node from its own attributes and associations: `aria-labelledby`, `aria-label`, an associated `<label>` (wrapping it, or via `for`/`id`), then its text content. **Layout proximity counts for nothing.** A `<label>` drawn beside an input, an `aria-label` on a wrapper `<div role="group">`, or an `aria-label` on a custom-element host does not name the focusable control inside it.

Headless UI libraries (Kobalte, Radix) usually render a *visually hidden native input* for semantics, and a styled `div` on top for visuals. Playwright's role query finds the hidden input. A click on it is then intercepted by the div, and the click times out after 30 s. "The test cannot find the control" is often a real accessibility bug. "The test cannot click it" is often this hidden-input pattern.

### 6. A CRDT document is its whole history

A Yjs document syncs as one unit. Every client that holds it holds every key, and its update log keeps tombstones of deleted content. This explains four rules: authorise per *document*, not per field; build anything that leaves the collaboration boundary (public link, copy, export) from the *current value*, never from update bytes; implement "revert" as a new forward edit, because swapping state would merge with other replicas; and when compacting a shared log, delete only the rows you actually merged. Yjs updates are idempotent and commutative, so keeping an extra row is harmless. Deleting one you never loaded loses data.

### 7. The rendered output is the product, so a test must prove it can fail

Most frontend checks in these sessions passed while the feature was broken: an equivalence test where the effect changed nothing on screen, a probe that called a helper name that did not exist, a linter rule that was not active, a theme check that preloaded the end state. A comparison is evidence only if the thing under test *changed the output*. The habits that worked were: a positive control ("this config must differ from plain"), a red run on the old code (`git stash push -- <fix files>`, run, `git stash pop`), a scalar that is exactly zero when the bug is present, and looking at the actual pixels (screenshots, contact sheets) and then turning what you saw into a numeric assertion.


## Lessons

### SolidJS and React reactivity

#### Helpers called from an effect add their reads to the effect's dependencies

**Seen in:** paint-app (2×), collab-notes, zen-ui (several times)

**What happened:** In paint-app, docked panels vanished after a workspace switch. The editor called `savePanelOpen(id, open)` from an effect, and the helper read `layout.open[id]`. Swapping the layout re-ran the effect, which wrote the stale UI state back over the new layout. In a second case, a colour picker editing a gradient stop "reverted inside the same call". An effect synced the picker *from* the stop and read the same signals the picker wrote to, so every edit triggered the effect, which copied the old colour back.

**What's beneath:** A Solid effect subscribes to every reactive read made during its run, including reads inside functions it calls. A function that "only writes" but reads first creates a feedback loop. Two-way binding without an echo guard settles on the old value.

**Fix:** Read inside helpers with `untrack(...)`. Narrow a sync effect to its real trigger with `on()`:
```ts
createEffect(on(routeKey, () => {      // runs only when the selected stop changes
  setPickerHsv(untrack(() => stop().hsv));
}));
```
Keep lossy derived forms (hex → HSV loses hue on greys) out of the source of truth.

**Rule:** An effect should track exactly the trigger you mean: use `on(dep, fn)` for "when X changes, sync Y" and `untrack` for incidental reads.

**Working with the LLM:** Claude lost about ten turns blaming "Solid's nested store merge" before it re-read its own effect. When a framework primitive "doesn't work", ask the model to write a minimal `createRoot` + `createEffect` test that reproduces the loop before it changes architecture.

#### Never read props or create computations after an `await`

**Seen in:** an ERPNext port (erp-port), vector-editor, a client project (several times)

**What happened:** A workflow button logged four "computations created outside a `createRoot`" warnings. Code after an `await` read `props.name`, which creates an unowned memo. In vector-editor, `initAutoSave()` created watchers inside `loadAutoSave().finally(...)`, after the render scope had ended.

**What's beneath:** Solid's owner is set only while synchronous component or root code runs (mental model 1). After `await`, there is no owner, so the new computations are never disposed.

**Fix:** Capture what you need before the `await`, or read through a memo the component owns (`docName()`). For setup that must run later, carry the owner:
```ts
const owner = getOwner();
loadAutoSave().finally(() => runWithOwner(owner, initAutoSave));
```
To find the culprit, wrap `console.warn` with `page.addInitScript` so it prints `new Error().stack` for that warning, and count warnings per user action.

**Rule:** Any `createEffect`/`createMemo` or `props.x` read after an `await` needs `runWithOwner` or its own `createRoot`.

#### State you just cleared is gone: capture values before closing a dialog or unmounting a branch

**Seen in:** erp-port, a client project (2×)

**What happened:** In erp-port, clicking Uninstall in a confirm dialog did nothing. The close handler cleared the `pending` signal before the action read it. In a client project, a dialog rendered as `<Show when={editing()}>{(w) => <Dialog onDone={...w()...}/>}</Show>` saved a record (POST 201) but the list never refreshed. `onDone` called `setEditing(undefined)`, which unmounted the branch, then the async callback read `w()`. Solid threw "Attempting to access a stale value from <Show>", and a broad `try/catch` meant for API errors swallowed it.

**What's beneath:** A `<Show>` callback accessor is narrowed only while its branch is mounted. Reading it after the controlling signal changes is an error. A catch-all around UI code turns that error into silence.

**Fix:** `const id = w().id` before closing; refetch before clearing the signal; pass plain values into dialogs. In the catch, rethrow anything that is not an `ApiError`.

**Rule:** Run the action first and close second, or capture every value the action needs before you reset the state that holds it.

#### Solid components run once: a prop used in `onMount` is not reactive

**Seen in:** collab-notes

**What happened:** `BlockEditor` took `editable` but used it only when it created the ProseMirror `EditorView` in `onMount`. When a guest's access changed while the page was open, the editor stayed editable.

**What's beneath:** Props are reactive getters, but only reads inside a tracking scope re-run. A value passed to an imperative constructor is captured once.

**Fix:**
```ts
createEffect(on(() => props.editable ?? true, (e) => view.setProps({ editable: () => e })));
```

**Rule:** For every prop a Solid wrapper passes to an imperative library, decide "mount-only" or "reactive" and document it.

#### Solid stores mutate in place: watch the fields, not the reference

**Seen in:** zen-ui

**What happened:** A calendar "follow the moved item" fix waited for `props.rows` to change. An app that kept rows in `createStore` and updated them in place never triggered it, so the item vanished off the edge. React (new references) and vanilla (explicit `update()`) were fine.

**What's beneath:** A store update keeps the same top-level reference. `on(() => props.rows, ...)` tracks the reference, which never changes.

**Fix:** Inside the effect, read every item's `id` and `start`, so the store tracks those fields. Proof: a fresh consumer on stores passed 4/4 with the fix and 0/4 with the fix stashed.

**Rule:** To react to nested mutation in Solid, read the nested fields inside the tracking scope. When asked "no breaking changes?", test each way a consumer can hold state (plain arrays, stores, imperative updates).

#### A new object is a new value: make state-entering actions idempotent and use memos as firewalls

**Seen in:** zen-ui (2×), collab-notes

**What happened:** A double-click opened a grid cell editor and it closed at once. Two handlers (table delegate and cell `onDblClick`) both ran `setEditingCell({rowId, columnId})`. The second, equal-by-content object re-ran the editor `<Show>`, which removed the focused input. Its blur committed the edit. Separately, DataTable header menus closed on every data change: the columns memo read `props.enableRowOrdering={canReorder()}`, which depended on the data, so TanStack got all-new column objects.

**What's beneath:** Signals compare with `===`. Setting an equal-by-value object still notifies. A `createMemo` that returns a primitive stops propagation when the value is unchanged.

**Fix:** `if (at && at.rowId === rowId && at.columnId === columnId) return;` in `startEdit`, and delete the duplicate handler. Wrap each boolean input in its own `createMemo` before it feeds the column list.

**Rule:** Event delegation plus a per-element handler double-fires; make "enter mode X" idempotent. Put a primitive memo in front of anything expensive.

#### Identity decides DOM lifetime: keep stateful widgets alive across data changes

**Seen in:** zen-ui, collab-notes (several times)

**What happened:** In zen-ui's EventCalendar, a drag got stuck and focus was lost whenever the host re-fetched events. In collab-notes, virtualised grid editing reset the scroll to the top, a field menu closed as soon as the user typed a rename, and newly added columns kept old editability.

**What's beneath:** `<For>` keys DOM by object reference, so new objects mean new nodes. A gesture whose listeners and `setPointerCapture` lived on the removed node never received `pointerup`. In collab-notes, the grid was built by `table(data)`, so every data change created a new DataTable, which dropped its scroll position and mount-time config. A columns memo over every field property rebuilt the column definitions on each rename.

**Fix:** Use `<Index>` for lists with gestures or focus, and listen on `window` for move/up/cancel. Pass data reactively into one long-lived table. Split structure from cosmetics:
```ts
const shape = createMemo(() => fields().map(f => f.id + ':' + f.type).join());
const columns = createMemo(on(shape, () => untrack(fields).map(toColumn)));
// <Show when={shape()} keyed> remounts only when the shape really changes
```

**Rule:** Never recreate a stateful widget because its data changed; rebuild config only on structural change.

#### A controlled component must not echo its value back through `onChange`

**Seen in:** erp-port (2×), zen-ui

**What happened:** A form froze after a RecurrencePicker was added. Counting callbacks showed 614 `onChange` calls: the picker fired `onChange` whenever it received a new `value`, and the form set it again. In another case, zen-ui's `SidebarMenuSub` called `onOpenChange(false)` on every group when the sidebar collapsed to an icon rail. The app stored that as "the user closed it", so groups came back closed.

**What's beneath:** A controlled component's callbacks are a statement of *user intent*. Emitting them for prop changes or internal mode switches creates feedback loops and false state.

**Fix:** Ignore an `onChange`/`onOpenChange` equal to the current value. In the library, give the rail flyout its own state so collapsing never touches the expanded state. Log library bugs in `docs/zen-ui-issues.md` for the owners.

**Rule:** When a form freezes after you add a component, count its callbacks first. Emit change callbacks only for user actions.

#### An errored Solid resource throws on every read, including `.latest`

**Seen in:** a client project, paint-app

**What happened:** One failed 60-second refresh blanked a whole control-room dashboard. In paint-app, one failed IndexedDB list took the whole app to the error boundary.

**What's beneath:** `createResource` in the `errored` state rethrows when read. "Stale data plus a warning" cannot come from the resource alone.

**Fix:** Keep your own last-good copy: `const [last, setLast] = createSignal<Board>()`, set on success, render from `last()`, show "The last refresh failed. This is the board from <time>" with Retry. Test with `vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })`.

**Rule:** A failed refresh or a failed secondary list must degrade to stale-with-warning, never to blank.

#### `structuredClone` cannot copy a Solid store value

**Seen in:** paint-app (twice in one day)

**What happened:** Snapshotting adjustment parameters, and later text-layer specs, for undo threw `DataCloneError`. The second time it silently broke "apply speech balloon", and only the full browser suite caught it.

**What's beneath:** Store values are Proxies, which `structuredClone` refuses. `unwrap()` returns the underlying object, which is still shared and mutated by later store writes.

**Fix:** `structuredClone(unwrap(state.params))`, or a typed clone helper. A JSON round trip is safe only after you check the type for typed arrays, `Map`, `Date`, `NaN`/`Infinity`.

**Rule:** Never `structuredClone` data that may have come from a reactive store; use a typed clone helper.

#### When two guesses at a reactive bug fail, instrument the setter

**Seen in:** paint-app, erp-port

**What happened:** A two-tab test showed "Drawing not found" instead of "open in another tab". The `elsewhere` signal was set and then reset to `null` by a resource refetch on another path.

**What's beneath:** Reactive bugs are ordering bugs: who wrote what, and when the render read it. Reading the code does not show runtime order.

**Fix:** Temporarily wrap the setter:
```ts
const setElsewhere = (v) => { console.log('[dbg]', JSON.stringify(v), new Error().stack.split('\n')[2]); raw(v); };
```
Add a second effect that logs what the render sees. Remove all `[dbg]` lines with a scripted edit that asserts the count.

**Rule:** Log every write with its call site instead of guessing a third time.

**Working with the LLM:** Claude said "I'll check what the render side sees rather than guess again". That is the move to ask for.

#### A restore guard that checks a store which is not yet populated never fires

**Seen in:** paint-app

**What happened:** Reopening a drawing always selected the top layer, although the active layer id was saved. The guard `findLayerMeta(savedId)` read the UI store, which was still empty at mount. The engine pushed layers into it later. Stored layers also lost their ids on load. And a layer picked within the 1.5 s save debounce was lost on tab close.

**What's beneath:** A derived UI store fills after the engine that owns the data. An "exists?" check against it at mount is a lifecycle ordering bug. `visibilitychange` alone does not fire reliably on reload or close.

**Fix:** Validate against the engine (the source of truth). Keep the stored node id in the decoder. Flush debounced saves on both `visibilitychange` and `pagehide`.

**Rule:** When "restore X" silently does nothing, log the guard's inputs at the moment it runs.

#### React specifics worth knowing (measured, late 2026)

**Seen in:** YouTube tutorial projects (several times)

**What happened:** A React tutorial needed verified behaviour, and automation had to drive React inputs.

**What's beneath:**
- StrictMode in development runs effect setup → cleanup → setup, to expose missing cleanups (it found two `keydown` listeners).
- A search box's stale-response race is fixed with an `ignore` flag in cleanup or `AbortController`.
- `fetch` rejects only on network errors, not on HTTP 4xx/5xx.
- `props.events ?? []` makes a new array per render and defeats `useMemo`; use a module-level `const NO_EVENTS = []`. Treat `react-hooks/exhaustive-deps` warnings as real.
- React renders nothing for `true`/`false` children; use `String(value)`.
- Assigning `el.value` from injected JS does not trigger `onChange`, because React tracks the value internally. Call the prototype setter and dispatch `input`:
```js
Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set.call(el, v);
el.dispatchEvent(new Event('input', { bubbles: true }));
```
- `memo` did not stop re-renders when a prop was an inline arrow (30 renders); React Compiler removed them (0 extra).

**Rule:** Record framework behaviour by running it, and capture real console text instead of paraphrasing from memory.

**Working with the LLM:** An independent doc-check sub-agent caught two overstatements in the narration (when `fetch` rejects, "React may render more than once"). Ask for a SUPPORTED / NOT SUPPORTED check on factual claims.

#### Shared UI state opened from several places belongs above all of them

**Seen in:** collab-notes, paint-app

**What happened:** Quick find's open state lived inside the Sidebar, but a new mobile top bar also needed to open it.

**What's beneath:** A Solid signal at module level is a singleton any component can read or set, without a context provider. A dialog mounted once at the app root and opened from many entry points (Help menu, palette, footer) avoids duplicate copies.

**Fix:** `export const [findOpen, setFindOpen] = createSignal(false)` in a module; render the dialog once in `App.tsx`.

**Rule:** Own UI state at the lowest level that covers every place that opens it.

### CSS layout and the cascade

#### Equal specificity is settled by source order: import reset → library → theme → app

**Seen in:** a private code-search console, paint-app, vector-editor (several times)

**What happened:** zen-ui's docs warn that importing `preflight` after `styles` makes every solid `<Button>` invisible. No error, green build. In paint-app, a licence dialog rendered 420 px wide although `.dialog--licence { width: min(480px, 94vw) }` was set: the shared `.dialog` rule had the same specificity and loaded later.

**What's beneath:** The reset's `[type="button"] { background-color: transparent }` is (0,1,0), the same as a utility class. With a tie, the later rule wins (mental model 2).

**Fix:**
```ts
import "<pkg>/preflight"; import "<pkg>/styles"; import "./theme.css"; import "./app.css"; // order matters
```
For a modifier that loses, use a compound selector `.dialog.dialog--licence` (0,2,0) rather than `!important`. `@layer` makes the order explicit.

**Rule:** When a style vanishes without an error, check import order and equal-specificity collisions before you change values.

#### A more specific selector beats every later rule it matches, including ones you did not think of

**Seen in:** paint-app (2×), vector-editor, collab-notes (several times)

**What happened:**
- New `html[data-density="dense"] .dock__...` rules would have shrunk touch targets on tablets. A draft comment wrongly claimed later coarse-pointer rules would win "because they come later".
- A toolbar rule sized every `svg` in an icon button, including nested lock badges, which then covered the tool icons.
- A bare global `select { min-width: 120px }` in one panel's stylesheet widened every select in the app once loaded. `.mni-wrap > input[type=text] { width: 100% }` out-specified a new input rule.
- In collab-notes, `.dt-find [cmdk-item] { display: flex }` beat the library's `hidden` attribute, so quick-find filtering never shrank the list.

**What's beneath:** Specificity is compared before order. Descendant selectors (`.button svg`) match nested decorations. The UA rule `[hidden]{display:none}` loses to any author `display`.

**Fix:** Gate density rules with `@media (pointer: fine)`. Scope child rules (`> svg`) or size badges explicitly. Never ship bare element selectors in component CSS. Next to any `display` rule on library-toggled items, add `[cmdk-item][hidden] { display: none }`.

**Rule:** When adding a more specific selector layer, list every less specific rule it now beats; read computed styles and the winning rule before editing values.

**Working with the LLM:** Claude caught its own wrong "comes later" comment before committing. Ask the model to state the specificity of both rules when it argues about which one wins.

#### Component CSS is global: namespace every rule under a feature root

**Seen in:** vector-editor (two bug numbers, four feature pairs), anim-engine gallery

**What happened:** A Behaviors panel's toolbar sat under its own empty-state box in a 280 px dock. A graph editor's `.bp-empty { position: absolute }` applied there too. Prefix pairs `sp-` (symbols panel and stick-figure panel) and `gs-` (graphic styles and game script) restyled each other depending on load order. An anim-engine demo's `cd-` prefix collided with another demo on the shared gallery page. A global `.active` rule styled new dock tabs.

**What's beneath:** CSS imported by a Vite/Solid component is not scoped. The bug appears only when both features have loaded, so single-feature tests miss it.

**Fix:** Prefix every selector with the feature's root (a Python rule walker did it, then a grep for mangled selectors). A script parses all `**/*.css`, collects top-level class selectors and lists classes defined in more than one file. Use state classes like `is-active`.

**Rule:** Use CSS modules or a unique root class per feature, and run a "class defined in two stylesheets" check in CI.

#### Layout minimums: `min-width: 0`, `minmax(0, 1fr)` and `border-box` along the whole chain

**Seen in:** crm-saas, vector-editor, browser-tools, collab-notes (across projects, many times)

**What happened:**
- crm-saas kanban stages used `max-h-[calc(100vh-320px)]`. Any wrapping toolbar caused a double scrollbar or a horizontal scrollbar off-screen.
- vector-editor dock panels at 280–340 px pushed buttons out; a status bar ran off-screen between 769 and 1250 px.
- browser-tools generator pages scrolled sideways at 390 px; inputs overflowed cards by 26 px.
- An inline database table in a collab-notes document made the whole page scroll sideways.

**What's beneath:** A child's `overflow: auto` scrolls only if its size is bounded. Flex items default to `min-width/min-height: auto` (never smaller than content). `1fr` is `minmax(auto, 1fr)`, and an undeclared grid column is `auto`, so N columns cannot be narrower than their content. `w-full` plus padding with `content-box` exceeds the parent. Each one passes the content's size up to the page.

**Fix:**
```html
<div class="flex h-screen flex-col overflow-hidden supports-[height:100dvh]:h-dvh">
  <main class="flex min-h-0 flex-1 flex-col overflow-y-auto">
    <section class="min-h-0" style="flex: 1 1 360px">  <!-- fill, but at least 360px -->
```
Base grid track `grid-cols-[minmax(0,1fr)]`; `min-width: 0` on flex inputs and embeds; `box-sizing: border-box` globally (the site had no preflight reset). To find the unconstrained ancestor, walk up from the scroller in the browser and print each element's `height`, `min-height`, `overflow` and classes.

**Rule:** Whenever you write `flex: 1` or `1fr`, ask "can this shrink below its content?". Never size scroll regions with `100vh - <guess>`.

#### `height: 100%` does nothing under a parent that only has `min-height`

**Seen in:** a private code-search console

**What happened:** The zen-ui sidebar was 217 px tall instead of full height.

**What's beneath:** A percentage height resolves against a *definite* parent height. `min-height` or `auto` is not definite, so `height: 100%` computes to `auto`.

**Fix:** `.shell > aside { position: sticky; top: 0; height: 100vh; }` (or a flex/grid parent with a definite height). Found by walking from `aside` to `body` with `browser_evaluate`, printing rect height, `display` and `position`.

**Rule:** For full-height app chrome, use viewport units or a definite flex/grid parent; do not chain `height: 100%` through `min-height` ancestors.

#### Sideways page scroll with no overflowing box means unbreakable text

**Seen in:** browser-tools

**What happened:** JWT pages scrolled horizontally, but no element's bounding box exceeded the viewport.

**What's beneath:** A 150-character token without break points spills out of its box without widening the box, so rect checks miss it.

**Fix:** Find elements with `scrollWidth > clientWidth` and `overflow-x: visible`. Put `break-words` (`overflow-wrap: anywhere`) on the shared article renderer.

**Rule:** Any container of technical copy (tokens, hashes, URLs) needs `overflow-wrap`.

#### `overflow: hidden` clips focus rings and underlines; paint effects need a clipping parent

**Seen in:** crm-saas, browser-tools

**What happened:** A tab row's `overflow-hidden` clipped the active tab's `-mb-px` underline and keyboard focus rings. In browser-tools, after a video upload the whole page looked dimmed, but computed colours were unchanged and no overlay element existed.

**What's beneath:** `overflow: hidden` clips everything outside the box, including outlines and negative-margin tricks. The crop tool's `box-shadow: 0 0 0 9999px` "dim outside the selection" mask had no clipping parent, so the shadow covered the page.

**Fix:** Clip only the axis you need (`overflow-x-hidden`), use inset focus rings, and put the border on the row. Add `overflow-hidden` to the crop wrapper.

**Rule:** When "everything looks dimmed" but styles are fine, look for paint-only effects (shadows, filters). Never put `overflow: hidden` on a container whose children draw outside their box.

#### SVG and pseudo-element gotchas: black fills, global ids, `attr()` scope

**Seen in:** a WordPress tutorial site, vector-editor, collab-notes

**What happened:**
- A figure's `<rect class="win">` rendered solid black: `win` was defined only in the animation CSS.
- Pathfinder icons used ids like `` `bool-${op}` `` for masks; with two copies on screen, hiding the first broke the second.
- `content: attr(data-ordinal)` on `.zbe-marker::before` printed nothing; the attribute was on the parent.

**What's beneath:** An unstyled SVG shape defaults to black fill and no stroke, which hides CSS mistakes. SVG `url(#id)` references are document-global and resolve to the first match. `attr()` reads only the element that owns the pseudo-element.

**Fix:** Check classes against the stylesheet that actually applies; generate per-instance ids (`createUniqueId()`); put the attribute on the marker, or use inherited custom properties or counters.

**Rule:** Any component with inline `<defs>` (mask, clipPath, gradient, filter) must generate unique ids per instance.

#### Responsive compaction: a hidden control is a removed feature

**Seen in:** crm-saas, a client project (2×, became a standing rule), paint-app

**What happened:** After a compact one-row toolbar redesign with all 20 scripted checks green, an independent reviewer found six defects: `max-sm:hidden` removed four tools on phones with no replacement; a `shrink-0` toolbar overflowed at 375 px; overflow measurement ran only on window resize, not when labels or fonts arrived late; a truncated description had no way to read the rest; Escape in phone search cleared the term. In a client project, a wide table hid the only "Reinstate" action off-screen behind horizontal scroll at phone width.

**What's beneath:** Responsive hiding is feature removal unless the control moves. DOM measurement must re-run whenever anything that affects layout changes (`document.fonts.ready`, labels, order), not only on resize. Scripted checks test only what you thought to encode.

**Fix:** Move phone-hidden tools into a `⋯` menu. Replace tables with one card per row on phones. Use `repeat(auto-fit, minmax(min(100%, Xrem), 1fr))` with X sized for the longest option. Make each logical group of buttons one flex child so groups wrap as a unit. Detect clipping with `scrollWidth > clientWidth` and offer "Show more".

**Rule:** Design mobile first, then check desktop. Every control hidden at a breakpoint must be reachable another way, and no row's only action may sit in a column that can scroll off-screen.

#### A responsive overflow menu must observe the space it could have, not its own width

**Seen in:** vector-editor

**What happened:** At 1280 px the selection bar moved groups into a "⋯" menu. At 1700 px they stayed hidden.

**What's beneath:** The ResizeObserver watched the bar itself. Once groups were hidden, the bar shrank to fit and never grew again: the measurement depended on the decision it drove.

**Fix:** Observe the flexible parent slot (`.topbar-center`), compute available width as slot width minus other children, and show groups in priority order while they fit.

**Rule:** For priority-plus menus, observe the flexible parent or a hidden measuring copy, never the element whose content you toggle.

#### Derive breakpoints from measured usable space, and share one availability check

**Seen in:** vector-editor, hobby-os

**What happened:** The Vector workspace had to be hidden on small screens. A Playwright script measured canvas width at 800–1280 px (498 px at 1024, 274 at 800), so `minWidth: 1024`. In hobby-os, raising the panel height from 36 to 44 px pushed Firefox's default window off a 1280×800 test screen.

**What's beneath:** Docked panels consume fixed width; a guessed breakpoint is arbitrary. A command that is listed but silently does nothing is a "dead command".

**Fix:** One `minWidth` on the mode definition feeds the switcher (greyed, "Needs a window at least {{width}}px wide"), the API (refuses with the same reason) and the palette (`disabledReason`). Shrinking below suspends to the default mode and restores later. hobby-os shipped 40 px and documented why.

**Rule:** Every entry point to a feature must share its availability check and say why it is unavailable. Let the smallest supported screen bound size choices.

#### Find CSS bugs by scanning computed styles across pages, not by spot checks

**Seen in:** browser-tools, vector-editor, crm-saas, a private code-search console (across projects)

**What happened:** In dark mode, a footer link showed the browser default `#0000EE` on navy (it had `hover:text-accent` but no base colour). A panel sweep and a status-bar sweep found overflow at specific widths.

**What's beneath:** Computed styles show which rule won. A visual check of one page at one width finds one instance; a scan finds the class.

**Fix:** A TreeWalker over link text nodes checking `rgb(0, 0, 238)`; a sweep that opens each dock panel at 340 and 280 px and lists elements with `getBoundingClientRect().right > innerWidth`; prove the spec fails on old code with `git stash push -- <files>`.

**Rule:** For theme and overflow bugs, write a scan with a pass/fail number and run it across pages and widths.

**Working with the LLM:** Ask the model to dump the ancestor chain's computed styles before proposing CSS changes. Guessing values in a loop is the common failure.

### Design tokens, theming, colour and fonts

#### Wrong token, utility and icon names fail silently: diff what you used against what exists

**Seen in:** a private code-search console, collab-notes, nl-to-sql, zen-ui (several times)

**What happened:** New CSS used `var(--zen-border)` and `var(--zen-muted-foreground)`; the real tokens were `--zen-color-border` and `--zen-color-muted-fg`. In collab-notes, `--zen-color-fg`/`--zen-color-bg` were used for `--zen-color-foreground`/`--zen-color-background`, and icons `table`, `user`, `layers` did not exist. In zen-ui, `zen-touch-pan-y` generated no CSS, `zen--translate-y-1/2` was the wrong prefix form (it must be `-zen-translate-y-1/2`), and `zen-bg-zen-accent-orange/10` came out fully opaque.

**What's beneath:** An undefined custom property is "invalid at computed-value time", so the property silently takes its inherited or initial value. An atomic-CSS engine emits rules only for utilities its presets define. An opacity modifier `/NN` cannot be applied to an opaque `var()` colour. TypeScript catches a wrong icon only if the prop is a string-literal union; nothing checks CSS.

**Fix:**
```bash
grep -rhoE -- "--zen-color-[a-z-]+:" node_modules/<pkg>/dist/*.css | sort -u   # defined
grep -oE "var\(--zen-[a-z-]*" src/app.css | sort | uniq -c                    # used
grep -c "touch-action:pan-y" dist-demo/assets/*.css                           # utility emitted?
```
Avoid fallbacks like `var(--zen-radius-md, 4px)` that hide typos. Use `color-mix(in srgb, var(--x) 12%, transparent)` for translucent token colours until the preset supports `/NN`.

**Rule:** Never guess token, utility or icon names. Read them from the library's built CSS and `.d.ts`, and grep the built CSS after adding utilities.

**Working with the LLM:** The model writes shadcn- or Tailwind-style names from memory. In the same session it correctly read `.d.ts` files for props; ask it to apply the same discipline to CSS tokens.

#### Compute contrast for every pair; status colours are for fills, not text

**Seen in:** a private code-search console, nl-to-sql, hobby-os, zen-ui, a client project, YouTube video projects (across projects)

**What happened:** A "hacker" theme risked failing contrast; a border at 1.44:1 was fine as decoration but failed as an input boundary. Amber "lapsing soon" text was hard to read on white. A brand blue `#3b82f6` under white text measured 3.68:1. hobby-os's derived muted text passed on dark schemes and failed on light ones (4.09:1). A lime video sky made white captions unreadable.

**What's beneath:** WCAG contrast is `(L1 + 0.05) / (L2 + 0.05)` with relative luminance from linearised sRGB. AA requires 4.5:1 for body text and 3:1 for non-text UI boundaries (inputs, focus rings). Mixing in OKLab is perceptually even, but its effect on WCAG luminance is not symmetric between light and dark schemes.

**Fix:** A few lines of Python or Node compute every token pair. Use the soft tint (`--zen-color-warning-soft`) as a background with normal foreground text. Choose the darker brand hover colour (`#2563eb` passes). In hobby-os the theme loader checks every pair, corrects failures by moving lightness, logs each correction, and a test asserts that the shipped themes need no correction. To take colours from a reference image without ImageMagick, load it into a canvas in headless Chrome and read pixels at labelled points.

**Rule:** Gate every text-on-colour pair at 4.5:1 and UI boundaries at 3:1 with a script, and fail CI if a shipped theme needs a correction.

#### Theme by attribute: set `color-scheme`, override every token, and never animate the switch

**Seen in:** browser-tools, a Zig guide site, zen-ui, a private code-search console

**What happened:** In a dark theme, the `<input type=date>` calendar icon was dark on dark. A redesign made the e2e contrast gate fail in every palette (`nord light 1.68:1`): cards had `transition: background-color 0.15s` and the checker sampled mid-fade.

**What's beneath:** Native controls, pickers and scrollbars follow `color-scheme`, not your tokens. A theme override that misses some tokens lets light values leak into dark mode. `:root[data-theme="light"]` (0,2,0) beats the library's plain `:root` (0,1,0) without `!important`.

**Fix:**
```css
:root { color-scheme: light } :root[data-theme=dark] { color-scheme: dark }
* { scrollbar-width: thin; scrollbar-color: var(--zen-color-border) transparent; } /* + ::-webkit-scrollbar for Safari */
```
Remove `background-color` transitions on themed surfaces. Override the complete token set of the library's dark theme.

**Rule:** Theme switches are instant, set `color-scheme`, and override tokens by specificity on the theme attribute. Headless Chrome hides scrollbars, so force them on before you screenshot them.

#### Font resolution is global state, and the fallback looks plausible

**Seen in:** YouTube video pipelines (several times), paint-app

**What happened:** Seven finished tutorial videos shipped with half their scenes in a thin fallback font instead of Poppins. A mobile-readability pass had added `measureText` on a scratch canvas at module import, before the renderer called `GlobalFonts.registerFromPath`. Elsewhere, `≈`, `−`, `•` and `$` rendered as boxes (tofu) because the font lacked them.

**What's beneath:** In Skia-based canvases (`@napi-rs/canvas`), an unknown family resolves to a fallback typeface. Registration is process-global, so any text call before it uses the fallback. A review of stills misses a wrong-but-similar sans-serif.

**Fix:** Register fonts at the top of the module that creates canvases, so registration always comes first. Check coverage before you put a symbol on screen:
```bash
fc-query --format='%{charset}\n' Poppins-Bold.ttf
```
Write `अरब डॉलर` instead of `$` when the Devanagari font has no dollar glyph.

**Rule:** Register fonts before any text call, including measurement helpers, and assert the resolved family. Tofu means a missing glyph.

#### Text shaping and variable axes: match what the browser actually does

**Seen in:** YouTube thumbnail pipeline, paint-app

**What happened:** Hindi thumbnails broke under PIL. In paint-app, "Create Outlines" and PDF text took glyphs from a parsed variable font, and bold text never matched the canvas.

**What's beneath:** Devanagari needs complex shaping: conjuncts, reordering vowel signs (matras), ligatures. Basic PIL draws glyph by glyph without a shaper (unless built with libraqm). Skia does the shaping. For variable fonts, fontkit's `create()` returns the default instance, while Chrome draws at the chosen `wght` and sets `opsz` to the font size in CSS px automatically (optical sizing).

**Fix:** Render Indic text with `@napi-rs/canvas` (Skia). Instance variable fonts with `font.getVariation({ wght, opsz, ... })`, clamped to each axis range, and compare outlines to what Chrome's canvas drew using a font with an `opsz` axis.

**Rule:** Check that the render path has a shaper, not only a font with the glyphs, and match every axis the browser sets automatically.

#### Self-host fonts: subset, compress, and ship the font's own licence

**Seen in:** a Zig guide site, browser-tools

**What happened:** A file named `.woff2` was 194 KB and not compressed. A repo's top-level licence said MIT, but the font inside was OFL. browser-tools promises no third-party requests, so Google Fonts could not be linked.

**Fix:** `python3 -m venv venv && venv/bin/pip install fonttools brotli` (PEP 668 blocks `pip --user`), then `fontTools.subset in.woff2 --unicodes="U+0000-00FF,..." --flavor=woff2` (194 KB → 34 KB). Fetch Google's CSS with a desktop user agent to get the woff2 URLs. Ship `OFL-*.txt` beside the files. Put the scale of radii and colours in DESIGN.md and let a lint hook flag stray values.

**Rule:** Measure the file and read the licence next to the font asset; let a hook enforce the token scale.

#### i18n: never split sentences around variables, and check each locale's plural, register and vocabulary

**Seen in:** browser-tools, vector-editor, zen-ui (several times)

**What happened:** A hub showed "1 tools". Code split a translated string around a number to bold it, assuming "{n} tools" word order. Generated translations used general-language words for design terms (French "Bout rond" for a butt cap, where Illustrator uses "Plat"), a soft hyphen hid in a German string, and "Reflect X" meant the opposite of Illustrator's meaning. zen-ui's validator failed `"{count, plural, ...} on {date}"` because it reads a plural to the final brace.

**What's beneath:** Word order, plural categories and formality differ by language. Domain vocabulary must follow the reference product's localisation, not a dictionary.

**Fix:** Add a `...One` key or ICU plural and render the whole phrase. Grep each locale's existing copy for its register before translating. Use direction glyphs (`Flip ↔`) to avoid axis-convention mix-ups. In zen-ui, put the plural last. Write all locales in one data file applied by a script that asserts each anchor exists once. Lexical "hard-coded string" checkers flag CSS values and key names like `"Arrow"`; mark them `// i18n-ignore (reason)` rather than weakening the checker. A ratchet lint ("1494 hard-coded strings, none new") stops debt growing.

**Rule:** Never compose translated sentences from pieces. Check technical terms against the reference app's localisation.

**Working with the LLM:** LLM translations default to one register and to general vocabulary. Ground them in samples of existing copy and the reference product's terms.

### Accessibility, keyboard and pointer input

#### A label names a control only by association, never by proximity

**Seen in:** vector-editor (several times), zen-ui, paint-native

**What happened:** An audit of vector-editor found about 55 property controls announced only as "slider" or "combo box", about 19 icon-only close buttons, and about 20 modals with no dialog role. In zen-ui, a consumer's `aria-label` on Checkbox did nothing in the Solid binding, Slider needed a label on every thumb, and in web components the label stayed on the `<zen-*>` host. In paint-native (egui), painted colour swatches had no accessible label, so the test could not find them; after labelling, identical swatches in another panel collided.

**What's beneath:** The accessible-name computation uses `aria-labelledby`, `aria-label`, `<label>` association and content (mental model 5). In Solid, the props were spread on Kobalte's root `<div role="group">`, not on the native `<input>`. A custom-element host is a generic element. In egui, only widgets that report `WidgetInfo` enter the accessibility tree that kittest queries.

**Fix:** Fix the shared renderer once (associate via `id`, or wrap caption and input in one `<label>`). Forward `aria-label`/`aria-labelledby` to the real control in each binding. Scan statically for icon-only buttons without `aria-label` and modal containers without `role="dialog" aria-modal="true"`. Measure in a real browser: build a page against each binding's built library and count controls whose accessible name equals the probe label.

**Rule:** Test accessibility by measuring the accessible name of the interactive element itself, per binding, and keep a "no unnamed controls" spec per panel.

#### Status is never colour alone; decorative glyphs are `aria-hidden`

**Seen in:** a client project

**What happened:** A spec required "Authorised to work" / "Not authorised to work" in text with an icon. Testing Library then found duplicate text in a column header.

**Fix:** One shared component: `<span aria-hidden="true">{icon} </span><span>{text}</span>`. The words sit in their own element because Testing Library's text matcher compares an element's whole text. Rename the header.

**Rule:** One component per status everywhere; text in its own node, glyphs hidden.

#### Every gesture needs a keyboard path and a touch path

**Seen in:** browser-tools, a React data-table course, zen-ui (several times)

**What happened:** "Drag to your bookmarks bar" was impossible on phones and for keyboard users; the copy-code fallback hid in a collapsed `<details>`. In the data-table course, `onClick` on `<th>` meant "Tab reaches nothing", and drag-and-drop had no keyboard path.

**What's beneath:** Pointer-only affordances exclude keyboard and screen-reader users. The W3C APG sortable-table pattern uses a real `<caption>`, `<th scope="col">`, a `<button>` inside each sortable header, and `aria-sort` on exactly one `<th>`.

**Fix:** On `matchMedia('(pointer: coarse)')`, open the fallback by default. Give drag-and-drop a second path to the same state (Alt+arrows in zen-ui calendars, with `aria-describedby` hints, `aria-keyshortcuts` only when a key can act, and a polite live region announcing each proposal). Put ARIA in headless prop-getters (`getSortHeaderProps` returns `aria-sort`) so every view gets it. Enable `jsx-a11y` and prove it active with a canary file (`<img>` without `alt`), then delete the canary.

**Rule:** Surface the alternative route by input modality; do not bury it. Prove a lint rule is active with a deliberate violation.

#### Hold-to-activate modifiers need your own key state

**Seen in:** paint-app

**What happened:** After holding Alt to eyedrop, the brush sometimes stayed stuck in pick mode until the tester zoomed.

**What's beneath:** (Inferred, not reproduced.) On Windows, releasing Alt alone opens the browser's menu mode, which can swallow `keyup`. Pen events then keep arriving with `altKey=true`. A zoom keystroke resyncs the flag.

**Fix:** `input/alt-key.ts` tracks physical Alt from keydown, keyup and `blur`, ignores a stale `altKey` with no matching keydown, and `preventDefault`s a lone Alt. A test sends a pointer event with `altKey` set and no keydown and asserts that it paints. Similarly, when Shift changes a gesture's meaning, re-apply on Shift keydown/keyup using the last pointer position, because a still mouse sends no move event.

**Rule:** Do not trust `event.altKey` alone for held modes; reset on `blur`.

**Working with the LLM:** Claude labelled the cause as inferred and asked the tester to retry on Windows. Ask for that labelling whenever the model could not reproduce.

#### Bind shortcuts on `KeyboardEvent.code` with exact modifiers, through one registry

**Seen in:** vector-editor, paint-app

**What happened:** In paint-app the palette was a literal Ctrl/Cmd+K check. Rebinding did nothing, another action on Ctrl+K never ran, and the palette opened while typing. Menu items showed `keyFor('id') || 'N'` fallbacks, so rebound actions displayed letters that did nothing. In vector-editor, new transform keys had to avoid a 900-line keydown handler.

**What's beneath:** `e.key` changes with layout and Shift (`[` vs `{`). Loose modifier matching makes `[` also fire on Ctrl+[. Shortcut letters are bound to physical keys and must not be translated.

**Fix:** The handler asks the registry `actionForEvent(e) === 'toggle-command-palette'`; labels read the same registry; drop the fallbacks (40 occurrences removed by regex). Match `e.code` with exact modifier equality. Share one action function between a toolbar button and its key. A binding may return `false` to decline so the shell's meaning still runs. A shared `isTextEntryTarget()` covers text inputs, textarea and contenteditable only, so canvas shortcuts still work while a slider has focus.

**Rule:** Derive both the handler and the displayed label from one registry; grep existing bindings before claiming a key.

#### Global handlers need narrow guards, and modal states block only state-changing actions

**Seen in:** vector-editor (3×), paint-app (3×)

**What happened:**
- A drag handler began with `if (e.target.closest('button')) return;`. Dock tabs are buttons, so tabs could not be dragged.
- A capture-phase global keydown handler saw arrow keys before a focused tab, so arrows switched tabs and nudged shapes.
- New "align anchors" buttons did nothing: a document `pointerdown` handler cleared the node selection (and hid the bar) before `click` ran. The API call worked.
- An open adjustment panel blocked every key, including zoom, which the tester needed to judge the effect.
- A new Alt+drag gesture did nothing because a global Alt-eyedropper took every Alt press.

**What's beneath:** Capture-phase listeners run outermost first. `pointerdown` precedes `click`. Guards keyed on an element type apply everywhere the shared function is reused.

**Fix:** Scope the button check to the title bar's action buttons. Add widgets that own arrow keys (`.dock-tabs`) to the global guard's `closest(...)` list. Exempt new toolbars from "click outside clears selection". Classify actions as state-changing or view-only; a modal state blocks only the former (zoom, fit, rotate, Space-pan pass through).

**Rule:** When reusing an event handler on a new element, re-read its early returns; when adding controls that act on a transient selection, find every "click outside clears" handler.

#### Multi-click and drag gestures collide; enumerate the conflicts and test each

**Seen in:** paint-app (several times), collab-notes

**What happened:** "Double-click a shape to edit points": a double-click on an edge's middle started a resize, and after reordering checks, "click then drag at once" was misread as a double-click. In collab-notes, dragging the block grip did nothing; Playwright saw no `dragstart`.

**What's beneath:** A double-click is two presses, and the second press is also the start of a drag and a hit on any handle under it. Native HTML5 drag begins only after the pointer moves a few pixels with the button down. collab-notes moved the hover-following handle on every `mousemove`, so the first move took the handle out from under the pointer and Chromium cancelled the drag.

**Fix:** Detect a double-click on *release* without movement (time and distance thresholds); let it win over handles only when the press did not drag; add Enter and an "Edit points" button for tablets. Freeze hover-following UI while a button is down. To debug, first prove native DnD works on a bare `setContent` page, then bisect your own handlers.

**Rule:** For every new gesture, write a test for each conflict: handles, click-then-drag, modifiers, touch.

**Working with the LLM:** Claude built a minimal control page instead of blaming Playwright. Ask for that whenever "the tool doesn't fire the event".

#### When a heuristic cannot tell two inputs apart, default to the one that never destroys intent

**Seen in:** paint-app (reported three times across rounds)

**What happened:** "A small unwanted line appears whenever I briefly lift my stylus and touch again nearby." A "dip recovery" heuristic for budget pens joined re-contacts within 500 ms, 40 px and 350 px/s into the same stroke. A deliberate short hop while zoomed in looks the same.

**What's beneath:** Two physically identical inputs cannot be separated by tuning thresholds. Claude read Krita's source (`kis_input_manager.cpp`): `TabletRelease` ends the stroke immediately, with no grace window.

**Fix:** Make recovery opt-in ("Rejoin broken pen strokes", off by default). Tests red first (3 of 5 failed on old code); a browser script drives pen events at 400% zoom with marks 15/25/35 px apart.

**Rule:** Before tuning a heuristic a third time, check whether the reference implementation has it at all.

#### Gestures must survive scroll, resize and RTL: hit-test on every move

**Seen in:** zen-ui

**What happened:** Drag rescheduling in PlanningCalendar had to work under RTL, scrolling and resize mid-drag.

**What's beneath:** Geometry cached at `pointerdown` goes stale when the page scrolls. In RTL, moving left means *later*, so naive `dx` math inverts. `setPointerCapture` throws for synthetic events with no active pointer.

**Fix:** A framework-agnostic `planning-gesture.ts` in core hit-tests the lane under the pointer through the DOM on every move and computes a direction-aware fraction. Listen on `window`. Wrap `setPointerCapture` in try/catch. Test RTL as its own path.

**Rule:** Put gesture math in a shared core with pure-function tests; treat RTL as a separate code path.

#### Never clamp or reformat a text input on each keystroke

**Seen in:** a client project, zen-ui (same bug in three bindings)

**What happened:** With `min=70 max=120`, typing "18" gave "70" then "120"; "7" became 70 so 75 was unreachable. In a client form, "13" became 14 with no message.

**What's beneath:** A partially typed number is routinely out of range (the first digit of a two-digit value). Clamping on input rewrites the field under the cursor. jsdom tests that set the value in one go never see it.

**Fix:** While typing, report only in-range values (or `null` when cleared); clamp on blur or Enter; keep clamping on stepper buttons. Test with `pressSequentially('18', { delay: 50 })` and `inputValue()`. Related: `form.reset()` restores *every* control to its markup default, so clear only per-item fields after submit.

**Rule:** Separate draft text from committed value; validate ranges at commit and show the range in the message.

### Verifying UI: browsers, tests and evidence

#### A test is evidence only if it can fail: add positive controls and red runs

**Seen in:** paint-app (several times in one session), zen-ui, vector-editor, anim-engine, a React course (across projects)

**What happened:** paint-app's `test-zoom-crisp` compared a new region renderer with the old one for many configurations, and Claude reported "smart filter mean 0.24" as proof. But the blurred layer showed only a flat patch, so the filter changed nothing on screen. Shallow knockout looked identical to deep in that scene. The metallic layer stayed on for all later configurations. A probe called helper names (`hasFill`, `selectRect`) that did not exist, and `page.evaluate` failed silently, so the measured change was 0. Elsewhere, a probe fixture with an invalid stroke exported as an image, so `<use>` was never exercised; an anim-engine test asserted the walk's bob phase for running and so locked in wrong physics; a cursor check silently took its skip branch.

**What's beneath:** "Same on both renderers" is trivially true if the feature did nothing. Helpers that are `undefined` inside `page.evaluate` do not raise in your test. A fixture can take a different code path than you think.

**Fix:** Each case must differ from the plain picture *and* from the previous case; reset state between cases; assert that setup helpers exist (`typeof fn === 'function'`) and did something; log a counter proving the path under test ran. Prove a new test catches the bug:
```bash
git stash push -- src/components   # stash only the fix, keep the spec
bun test spec/seed-model.test.ts   # expect named failures
git stash pop
```
Pick a scalar that is exactly zero when the bug is present ("soft pixels: 0"). When a test fails after a correctness fix, check whether the test encoded the bug, or whether its premise is wrong, before changing code back.

**Rule:** For every equivalence or "no change" test, add a positive control; for every regression test, show it red on the old code.

**Working with the LLM:** Claude told the user plainly that the earlier 0.24 result "didn't actually prove anything". Ask the model "what would this test print if the feature were a no-op?".

#### Drive the user's actual path in a real browser, with error listeners attached

**Seen in:** nl-to-sql, erp-port, a private code-search console, a client project, collab-notes (across projects)

**What happened:** Theme screenshots looked right because each one preset the theme in storage before load. Picking a theme from the profile menu crashed with `[kobalte]: useMenuGroupContext must be used within a Menu.Group` (a version mismatch). An accessibility-tree dump showed nothing, because an open menu sets `aria-hidden` on the rest of the page; only `page.on("pageerror")` revealed it. After 51 green unit tests, clicking through admin pages found wrapped names, a generic "service not available" for an empty repository, and buttons the server would refuse. A scripted edit that added `import { Link }` to eleven files missed one; typecheck passed, and the browser console showed `ReferenceError: Link is not defined`. A ProseMirror TDZ error appeared only in the running app.

**What's beneath:** Unit tests check contracts, not judgement calls or wiring. A preloaded end state skips the runtime path.

**Fix:** Click the real control, read computed results, reload to check persistence, and fail on any page error. For destructive flows, check that the backend received the call. Map each distinct server refusal to its own error code, and disable in the UI what the server would reject. Rebuild a library bug against the latest version before "fixing and shipping" it; here it was already fixed upstream.

**Rule:** Always attach `pageerror` and console listeners; after green tests, exercise every new action in the running app.

#### Screenshots at several sizes, contact sheets, and real playback

**Seen in:** paint-app, anim-engine, a client demo deck, a social-media presentation demo (across projects)

**What happened:** A tall "New drawing" dialog was rebalanced by measuring its required height (871 → 696 px) at 1400×900, 1280×720 and 700×900. A `deck.seek()` frame showed a chart bar lagging a figure; it was unclear if that was real. A user reported one speech bubble spilling out of its box.

**What's beneath:** A seek moves only timeline-driven parts; anything driven by `performance.now()` stays put, so a seeked frame can show a combination that never occurs. One reported instance is usually a class.

**Fix:** Define target viewports and measure numbers. For motion, press the real key and capture a burst of screenshots every 600 ms, tiled into one contact sheet with PIL. For "one bubble spills", screenshot every bubble mid-line and tile them (this found two more problems).

**Rule:** Use seek for layout checks and real playback for timing. When a user reports one visual bug, check every instance of that element.

#### jsdom is not a browser: stub what is missing, match the events components listen to, and inspect real DOM

**Seen in:** a client project (several times), zen-ui (Angular port)

**What happened:** zen-ui components crashed under jsdom. `fireEvent.click` on a Kobalte dropdown trigger never opened the menu. Testing Library counted each section `<header>` as a page banner. A component rendered without a Router broke as soon as it contained `<A>`.

**What's beneath:** jsdom lacks `ResizeObserver`, `matchMedia`, `Element.animate`, layout and pointer sequences. Kobalte menus open on `pointerdown` (like native menus), which `fireEvent.click` does not dispatch.

**Fix:** Add stand-ins in test setup. Use `@testing-library/user-event`, or `fireEvent.pointerDown(trigger, { button: 0, pointerType: "mouse" })`. To learn a component's roles, render it once in a throwaway test and write `container.innerHTML` to a file, instead of grepping minified bundles. Wrap router-dependent components in `MemoryRouter`. In Angular, "NG0101: ApplicationRef.tick is called recursively" after `disable()` on a focused field was a harness artifact; confirm such cases in the real demo app, and treat a Vitest "unhandled error" in a green run as a failure.

**Rule:** If a menu or popover will not open in a test, check which event the headless library listens to.

#### Custom checkboxes and radios: assert by role, click the visible label

**Seen in:** erp-port (2×), a client project (2×)

**What happened:** `getByRole('checkbox', { name: 'Select all rows' }).click()` timed out after 30 s although the checkbox was visible. The locator resolved to `<input class="zen-sr-only">`, and the log showed a `...-control` div intercepting pointer events. A `getByLabel('Password')` matched both the input and the show/hide button.

**What's beneath:** Mental model 5. Playwright clicks at the element's centre and only if that element receives the event. A visually hidden input never does, so actionability retries until timeout.

**Fix:** Click the label (`group.getByText('Yes', { exact: true })`) or the visible control, or use `locator.check()` / `click({ force: true })`. Keep role locators for assertions. Target inputs by id when names collide. Reuse the repo's Chromium path logic when `playwright-core` expects a headless-shell build that is not in the cache.

**Rule:** Interact the way the user does (label or visible control); assert with role queries.

#### Measure leaks per round with forced GC, and bisect app versus library

**Seen in:** zen-ui, erp-port

**What happened:** A downstream ERP's leak check (Chromium via CDP, 35 pages × 7 rounds) failed after a zen-ui bump: listeners 1185 → 1401. A harness that counted listeners and DOM nodes per version showed 12.8.2–12.8.3 flat and 12.8.4 growing by 5–10 per round.

**What's beneath:** Since 12.8.4, a sidebar sub-list animated both height and margin and was removed when the *height* animation ended. The margin animation then finished on a detached element. Kobalte keeps a page-wide registry of running animations and clears an entry only on `animationend`, so each closed group leaked a listener and two DOM nodes.

**Fix:** Hold one factor fixed at a time: revert the app file (leak persists), stash the local library change (persists), check out the previous pin (clean). Fix by keeping the element until every transition ends. Sanity-check each run: one run with 23 nodes and 16 listeners meant the app never rendered.

**Rule:** Run the leak check on every UI dependency bump. When animating several properties, wait for all of them before unmounting.

#### Measure performance at the target scale before optimising

**Seen in:** collab-notes, paint-app (several times)

**What happened:** In collab-notes, "load large databases lazily" began with a seed script (3,000 rows through a real sync client) and a bench. The bench never finished. In paint-app, text edits blocked the main thread for 200–290 ms.

**What's beneath:** O(n) echoes and per-row re-renders do not show at a few hundred rows. A CDP CPU profile showed `readPixels` with 1201 ms self time under `setTextStyle`.

**Fix:** Record time to first row, rows drawn and DOM nodes (187 ms, 20, 885). Profile with CDP (`Profiler.enable/start/stop`, aggregate self time per function). For a frozen tab, `Debugger.pause` three times and read the stacks. Throttle grid redraws (100 ms). Paginate board columns (DOM 8,472 → 1,193). Set virtualiser row height estimates from measured rows (49 px, not 41).

**Rule:** Build the seed and the bench first, and keep a before/after table.

#### Use independent, unanchored reviewers; your own green checks miss whole classes

**Seen in:** crm-saas (twice), zen-ui, paint-app

**What happened:** A fresh reviewer told "assume it is broken; prove where" found six real defects after 20 scripted checks were green, and in zen-ui found that `<For>` broke drags when events were re-created.

**What's beneath:** An author's checks encode the author's assumptions. A reviewer without the author's reasoning tests different ones.

**Fix:** Hold the docs commit and "Implemented" status until the review is resolved. Verify every reviewer claim in code or a browser before fixing ("First verify and then fix"), because reviews often do not reproduce.

**Rule:** Run an unanchored reviewer on UI work even when your own checks pass.

### Using and building the zen-ui component library

#### The installed `.d.ts` and dist are the contract; docs and memory are not

**Seen in:** nl-to-sql, a private code-search console, collab-notes, a client project, a client project (recurring)

**What happened:** zen-ui's skill docs describe the React API as the parity reference, but the Solid Checkbox takes `onChange(checked)` and a `label` prop, and the icon set has `users` but not `user`. A Timeline with `density="compact"` silently omitted each item's description, where the test's text lived. TreeTable's `getSubRows` returning `[]` showed a chevron that did nothing; `undefined` marks a leaf. `toast.error()` calls did nothing because no `<Toaster/>` was mounted.

**What's beneath:** Docs generated from another binding describe intent. The compiler enforces the installed declarations. Imperative UI APIs (toast, dialog service, portal) push into a store that only a mounted host renders.

**Fix:** Before writing UI, read the API from installed artefacts while saving context:
```bash
strip() { sed -E 's://.*$::' "$1" | perl -0pe 's:/\*.*?\*/::gs' | grep -v '^\s*$' | grep -v '^import'; }
strip node_modules/<pkg>/dist/components/Checkbox/Checkbox.d.ts
```
Read `cva({variants: ...})` text from the bundle for variants, import `ZEN_ICON_NAMES` for icons, grep `style.css` for tokens. Grep for a host component (`Toaster`) the first time you use an imperative API. When text is "missing", check display-mode props.

**Rule:** Docs are intent and `.d.ts` is truth; take API facts from installed artefacts, not memory.

#### Look for the existing component before building UI

**Seen in:** erp-port (several times), a client project

**What happened:** Adding a notifications bell: `ShellBar` already had `notificationCount` and `onNotificationsClick`, and a `Sheet` was used for side panels. Router anchors on eleven screens used browser-default blue; zen-ui's `Link` with a polymorphic `as` kept router navigation and the library's styling.

**Fix:** `<Link as={A} href={...}>`; a router link styled as a button stays an anchor: `<Button as={A}>` plus `zen-no-underline` (found by checking computed `textDecorationLine`, not class presence).

**Rule:** Read the component's Props interface before writing markup around it; navigation stays an anchor even when it looks like a button.

#### Derive versions from the registry and the peer ranges of the dependency you cannot replace

**Seen in:** a client project, a client project, web-framework-port (several times)

**What happened:** Solid 2.0 had shipped, but zen-ui-solid 14 declares `solid-js ^1.9` and `@solidjs/router ^0.15` as peers. In web-framework-port, no npm Inertia adapter supported Solid 2 yet; Solid 2 renamed `onMount` to `onSettled` and made refs callbacks.

**What's beneath:** An LLM's "latest version" is stale, and "latest" is often wrong anyway: the anchor library's peer ranges define the compatible window.

**Fix:**
```bash
npm view @<scope>/zen-ui-solid@14.2.0 peerDependencies
npm view vitest@4 peerDependencies.vite
```
Pin exactly while a library is in beta. "Latest commit" of a sibling repo may live on a non-default branch: `gh api repos/<org>/zen-ui/commits?path=<artefact>`, then pin by full SHA.

**Rule:** Never write versions from memory.

**Working with the LLM:** Claude said "I need real version numbers, not ones from memory" and caught the Solid 2 trap. Put that sentence in CLAUDE.md.

#### Multi-binding libraries: logic in core, one reference binding, port by behaviour with parity tests

**Seen in:** zen-ui (several times)

**What happened:** zen-ui has Solid, React, vanilla and web-component bindings, plus an Angular port. EventCalendar's React port passed all 78 browser assertions (LTR and RTL) on its first run. The Solid toast had no close button while the other three did. A Radix modal menu hid the rest of the page from the accessibility tree (`hideOthers`), and the Angular port did not.

**What's beneath:** Date maths, overlap lanes, RRULE expansion and the DOM gesture engine live in `packages/core`, so each binding is a thin render layer, and one DOM test parameterised by binding checks parity by behaviour. Controlled-versus-uncontrolled is decided differently per wrapper (key present vs `value !== undefined`), so a pattern can be controlled in one binding and silently uncontrolled in another.

**Fix:** Build Solid first, drive it in a headless browser (geometry, keyboard, RTL, contrast, 48 px touch targets), commit with only `check:parity` red on purpose, then port. Before porting, move binding-independent helpers into core. Drive the port side by side with the reference build and compare JSON (sizes, focus target, typeahead, focus return) and the accessibility tree. Read each wrapper's controlled logic before relying on it. When wrapping a library that lacks a feature (solid-toast), wrap the creation API and check every entry point that bypasses the wrapper (`toast.promise`).

**Rule:** Behavioural parity needs differential testing against the reference, including the accessibility tree.

**Working with the LLM:** Study other codebases for requirements only. zen-ui used an AGPL project as a requirements reference and wrote all code from scratch, because the licences differ. Check licence compatibility first (web-framework-port did not embed zen-ui, PolyForm Noncommercial, into an MIT starter).

#### Callbacks can re-enter synchronously: record state before calling out, and do layout work after attach

**Seen in:** zen-ui (several times)

**What happened:** A calendar "follow" fix recorded its pending state *after* calling `onEventChange`; the demo applied the change synchronously inside the callback, so the follow never fired. In vanilla and web components, week views opened at midnight: the factory set `scrollTop` before the node was attached, read back 0, and saved 0 as the user's position. Rebuilt toolbar buttons dropped keyboard focus to `<body>`. Separately, the component acted optimistically on a proposal and moved the view before the app accepted it.

**What's beneath:** A detached element has no layout, so `scrollTop` clamps to 0, and `getBoundingClientRect`, focus and `offsetHeight` mean nothing. React and Solid attach before effects run, which hid the bug. A factory that rebuilds DOM destroys the focused element.

**Fix:** Set pending state before the callback. Do layout work in `mounted()`. Keep view state that must outlive a render (slot cursor, focused day, scroll) in a root-owned memory object, and rebuild only on data or view change. A "propose, you apply" component acts only when the data really changes. Fix the lower layer in its own release first (vanilla 13.9.1 before web components 13.9.0).

**Rule:** Assume any callback may synchronously re-render; never persist a value read from a detached node.

#### Never fork the render path for a mode

**Seen in:** zen-ui (Solid and React)

**What happened:** With `enableRowOrdering`, the DataTable's context menu opened the browser's menu and keyboard row and cell navigation were switched off.

**What's beneath:** The sortable body was a parallel `<SortableRow>` branch that did not set `data-row-id` on the `<tr>` or receive `menuTargets`, `keyboard`, `cellNav`. The menu trigger uses `closest("tr[data-row-id]")`. Two render paths drift.

**Fix:** Route sortable rows through the same `dataRow(row, index, virt, sortable)` renderer. Guard arrow keys during a keyboard drag (`[data-drag-handle][aria-pressed="true"]`), and prove the guard is needed by deleting it and re-running.

**Rule:** Inject a mode through a wrapper, never a second renderer; mutation-test new guards.

#### Test the packed tarball in a fresh, strict consumer

**Seen in:** zen-ui (several times), a client project

**What happened:** Workspace resolution hid dangling type imports; a strict Solid consumer once showed 69 TS errors. Web components shipped one entry that registered all 146 elements (1,399 kB gzip). A web-components `tsc` failed on a field just added to vanilla's source. "Are we only shipping Solid zen-ui?" needed an answer.

**What's beneath:** Packages consume each other's built `dist` types through `exports`. A subpath pattern (`"./elements/*"`) names no file, so an `existsSync` artefact check cannot validate it.

**Fix:** `npm pack`, install into a fresh app with `skipLibCheck: false`, serve it and drive it in Playwright (which elements register, real words not raw i18n keys, provider import order). Extend the artefact check to expand patterns, require a match and require `types` and `import` to agree; prove it fails by moving a `.d.ts` away. Rebuild a dependency's lib when a type error names something you just added. Answer "what do we ship?" by grepping the production bundle (`react-dom`, `customElements.define`). Angular: `ngc --noEmit` wrote 56 `.js` files beside the sources, so use a dedicated typecheck config and prove it fails on a template error.

**Rule:** "It builds in the monorepo" proves nothing about what users install; verify that a CLI flag is honoured before trusting it.

#### Bundle budgets: exact bytes, measured first, on stable units

**Seen in:** zen-ui (several times)

**What happened:** A rounded figure passed a ceiling of 85 kB at 85.04. The "every export" budget failed simply because more components were ported. Five new strings grew every React bundle by 129 bytes.

**What's beneath:** One shared message catalogue is bundled by every component. Growing aggregates during a port produce noise.

**Fix:** Print bytes; set a loose budget, measure, then tighten with 4–5 kB headroom and a dated comment. Attribute chunk weight with sourcemaps. Turn growing aggregates into info and keep hard budgets plus composition checks on fixed units. Split a feature's strings into a group registered by its component modules (`registerMessages(CALENDAR_MESSAGES)`), with checks that every component registers its group and that the published bundle shows real words. Rebuild dist before measuring.

**Rule:** Find why the bytes are there before raising a limit.

#### A "bug fix" that changes how existing markup looks is a breaking change

**Seen in:** zen-ui

**What happened:** Making `/NN` opacity work on token colours fixed Gantt shift bands, but apps generating their own `/NN` classes would now render faded.

**Fix:** Fix at the preset (the lowest shared layer), measure which component classes change appearance, and ship as a major version (13.0.0). Fix `cn()` (tailwind-merge dropping `zen-outline`) once in core instead of at a dozen call sites.

**Rule:** Fix at the lowest shared layer, and version by visible effect, not by intent.

#### A strict CSP reveals inline styles; relaxing it is the owner's decision

**Seen in:** nl-to-sql

**What happened:** A page served with `default-src 'self'` logged "Applying inline style violates the following Content Security Policy directive" three times on sign-in. The sources were zen-ui's z-index helper and component templates.

**Fix:** Add a `securitypolicyviolation` listener in the browser to find the elements. Ask the owner. The owner allowed `style-src 'self' 'unsafe-inline'` (scripts stay strict); the spec, threat model and header test changed first, then the code. Clear a transitive npm advisory with `overrides` only after grepping the dist to prove the package is never imported.

**Rule:** Check a CSP in a real browser console, not only in a header test.

### Canvas and WebGL rendering

#### Per-frame GPU work must scale with what changed and what is visible

**Seen in:** paint-app (3×, the class recurred), paint-native

**What happened:** An artist saw 1–2 minute stretches of lag on a 4-layer 3840×2160 16-bit drawing. Each stroke frame ran two full-document compositor passes at any zoom: about 0.4 GB per frame. In another round, a brush lagged only while a selection was active: the marching-ants animation marked every frame dirty and re-composited every layer (178 Mpx of fill per idle frame). paint-native did not have the bug: its ants are a time uniform in the view shader, and the compositor receives only dirty-tile programs.

**What's beneath:** Mental model 3. A fast desktop GPU hides gigabytes per second; an integrated GPU saturates and throttles, which looks "intermittent". An always-animating overlay that shares a dirty flag with the scene forces the expensive path every frame.

**Fix:** (1) Track the stroke's damage rect (bounds + taper tail + padding for neighbour-sampling filters) and scissor the composite to it when the layer tree is pixel-local; otherwise fall back. (2) Keep a valid area so pan and zoom reuse drawn regions. (3) Composite at 1/2 or 1/4 size when zoomed out, while export and eyedropper stay full resolution. (4) Cache the last composited stage and draw only the ants on top. Measured "documents of GPU fill per frame": stroke 5.6 → 0.12; idle selection 178 → 2.4 Mpx.

**Rule:** Measure fill area per frame before guessing; any per-frame pass over the full document is a latent bug. Before porting a perf fix, check that the mechanism exists in your architecture.

**Working with the LLM:** Claude stated what it had not proven ("I haven't proven why the lag comes and goes") and marked the Krita/Photoshop comparison as "from what I know, not looked up". Ask for that honesty.

#### Helpers must restore the shared context state they change (GL and canvas 2D)

**Seen in:** paint-app (several times), a client demo deck, a YouTube course renderer

**What happened:** At 400% zoom, part of the picture vanished after hiding a layer: the tile atlas's draw step changed the scissor box and did not restore it. In a demo deck, speech-bubble lines hung half outside their boxes: an earlier chart drawing set `ctx.textAlign = 'center'` and never reset it. A vendored animation library's drawing adapter lacked `globalAlpha`, and a stale value leaked between frames.

**What's beneath:** Both contexts are global state machines. A helper is transparent to its caller only if it restores everything it touched.

**Fix:** Save and restore `SCISSOR_TEST` and `SCISSOR_BOX` along with viewport, framebuffer and texture bindings. Canvas helpers set every text property they depend on (font, align, baseline). When upgrading a renderer library, record every canvas call it makes and compare against your adapter's supported set.

**Rule:** Once you add a new kind of state (scissor), audit every save/restore helper for it; never trust what the previous drawer left.

#### Never read back from the GPU synchronously on an interactive path

**Seen in:** paint-app (3×)

**What happened:** Lifting the pen paused 98–116 ms on a 4K 16-bit stroke because `endStroke` read the "before" pixels back for undo. Text edits read the whole layer twice per change. Any impasto relief change made the next autosave read the entire height field.

**What's beneath:** A synchronous `readPixels` drains the whole GPU queue (mental model 3).

**Fix:** Start asynchronous readbacks (pixel buffer object + `fenceSync`), push a deferred history entry whose byte size is "known later", and compute history totals from live sizes. For layers whose pixels derive from data, undo the data (see the undo lessons). For incremental saves, make the "what changed" API take a region (`bump(layerId, rect)`), defaulting to "everything" for unknown callers so a missed call is slow, not wrong. Result: 1.4–3.2 ms at stroke end; a short stroke's save read 6.5% of the relief.

**Rule:** Budget anything derived from a readback as asynchronous.

#### After context loss, `create*` returns null and readbacks return zeros, so guard every save

**Seen in:** paint-app (several times: iPad, simulated resets, review findings)

**What happened:** An iPad Pro user saw "gl.createShader returned null". Simulated resets showed that a save after a failed restore wrote a 44 KB blank file over the user's drawing, and that leaving the document was refused forever.

**What's beneath:** In WebGL, `createShader` returns null essentially only when the context is lost. iPadOS (every iPad browser is WebKit) drops contexts under memory pressure. Closing a drawing left its context for later GC, so opening several stacked contexts, and a new feature had added about 90 MB of screen-sized buffers. Reading a lost context returns transparent black without error. Browsers do not expose GPU memory, and a refused allocation only sets a GL error.

**Fix:** Call `WEBGL_lose_context.loseContext()` in `dispose`. Throw a typed `GraphicsLostError` when `gl.isContextLost()`, and show "The graphics were reset" with advice instead of a stack. Make the engine throw `EnginePixelsUnavailableError` when pixels are unreadable; skip the save on leave if restore failed; restore from storage at the *stored* size. Estimate memory (w × h × channels × bytes per channel, budget from `navigator.deviceMemory`), warn in the size dialog, and check `gl.getError()` and framebuffer status after large allocations. Test with `ext.loseContext(); ... ext.restoreContext()`.

**Rule:** Treat any null from `gl.create*` as context loss, and never let a read from a possibly dead GPU resource overwrite stored data.

**Working with the LLM:** With no iPad available, Claude reasoned from code and platform facts and said so. When a test showed "no layers at all", it asked "did the app write an empty drawing or is the test misreading?" before touching code; the test helper was at fault.

#### A new render path goes behind an eligibility gate, with the old path as the reference

**Seen in:** paint-app

**What happened:** A "region stage" composites only the visible rect at screen resolution, so vectors are sharp at 800–3200%. Every shader that read a document-sized texture assumed the whole-document stage.

**What's beneath:** Widening coverage exposed one recurring bug class: caches computed at the render *target's* size (feathered-mask blur, smart-filter cache, a metallic texture) put radii in the wrong pixels when the target is a region.

**Fix:** `regionEligible(doc)` admits only trees whose every pass is region-aware; others fall back. A `regionStage = 'force'` debug switch lets tests render both. Widen one feature per patch version, each with an equivalence config that must first change the picture. Compute caches at document pixels. Keep a filter on the old path if the new one would make the screen disagree with export, or if it reads pixels from anywhere (twirl, glitch), and document those as intentional.

**Rule:** Gate fast paths by a conservative predicate, keep the old path as the reference, and make the A/B comparison part of the suite.

#### Downscaling and blurs: sample every pixel, and match the reference app's units

**Seen in:** paint-app (2×)

**What happened:** A 64×48 navigator thumbnail of a 1600×1200 drawing lost a 14 px stroke entirely. Raising the test wait from 600 to 1200 ms did not help. Selection feather 50 looked like feather 0 for fills, and was half as soft as Photoshop's.

**What's beneath:** Bilinear filtering reads the 4 nearest texels; at 25:1 about 99% of the source is never read, so thin features alias away. The feather was applied only to the brush's copy of the mask; about nine other consumers read the raw mask. One box blur is roughly half as soft as a Gaussian with sigma = radius, which is how Photoshop's number behaves.

**Fix:** Reduce in steps of at most 2× (a mip chain) or with a box filter. Expose one `selectionCoverage()` accessor and switch every consumer to it. Use three box blurs whose combined variance matches the Gaussian (central limit theorem, O(n) per pass with running sums), computed on a crop to the selection bounds (2.5 s → 0.35 s).

**Rule:** For downscales beyond 2×, never use one bilinear sample. If a longer timeout does not fix a check, stop tuning timing and look for a logic bug.

#### Know your compositing semantics: group isolation and effects over transparency

**Seen in:** paint-app (2×)

**What happened:** Grouping a Color Dodge layer turned a teal glow dark; ungrouping restored it. An artist reported "Bloom does nothing", though the shader read as correct.

**What's beneath:** An isolated (Normal) group blends its children into an empty intermediate buffer, then blends that onto the canvas, so backdrop-dependent modes (Color Dodge, Screen, Overlay) see transparency, not the painting. Pass Through composites children directly onto the backdrop and is Photoshop's and Procreate's default for new groups. Bloom was masked to opaque pixels, but artists put highlights on their own layer over transparency, which is exactly where a glow must spread.

**Fix:** Default new groups to Pass Through; saved files keep their stored mode. A test asserts "grouping changes no pixel" and was red with the old default (40,320 channel values differ). Let the glow spill into transparent pixels (screen blend `1 − (1 − base)(1 − glow·k)`, alpha from the glow), verified with before/after screenshots over a dark background.

**Rule:** Reproduce with the user's actual layer setup before reading more shader code.

**Working with the LLM:** Claude extracted frames from the user's screen recording with ffmpeg (`fps=1`, `tile=`, crops) to read the blend-mode badges, and proved "not a regression" with `git log -S`.

#### Native Skia (`@napi-rs/canvas`) panics on NaN with no JavaScript stack

**Seen in:** YouTube video pipelines (recurring)

**What happened:** Renders died with `thread panicked at src/sk.rs:3166: called Option::unwrap() on a None value`, no JS stack. Causes found: face or pose objects written as `{ ...FACES.neutral, lid: 1 }` that lacked fields the head code used (NaN geometry), `ctx.filter = 'blur(..)'`, and seconds passed where the audio API wanted milliseconds.

**What's beneath:** Native renderers unwrap invalid paths instead of throwing. NaN propagates silently through geometry until Skia hits it.

**Fix:** Bisect by time with a log line flushed before each frame, then by component with a probe that draws one part at a time. Build objects with the helper that fills every field. Fake blur with offset ghost copies. Put probe scripts inside the project tree, because Node ESM resolves bare imports from the script's folder, not the working directory.

**Rule:** Validate numbers before drawing; check the units of every API that takes time.

#### Persist float layers losslessly: nothing 8-bit on the save path

**Seen in:** paint-app

**What happened:** Drawings at 16- or 32-bit float depth were saved through PNG-8 tiles. 0.5 and 0.5001 both became byte 188, and values above white were clipped on every reload.

**What's beneath:** Converting a GPU float texture to a 2D canvas quantises to 8 bits and clamps to [0, 1].

**Fix:** A tile codec of raw half-float or float32 bytes, compressed with `CompressionStream` (deflate) and tagged `fmt: f16|f32`. Tests round-trip every half value. Unchanged PNG tiles stay PNG. Claude measured the size cost first (16-bit about 2–2.5× bigger, 32-bit about 5×) and told the user.

**Rule:** Test persistence with values 8-bit cannot represent (above 1.0, near-equal pairs).

### Paint and vector editors: geometry, state and undo

#### Name every coordinate conversion by its target space, and grep the family when one is wrong

**Seen in:** vector-editor (several times), paint-app (2×), hobby-os

**What happened:** A floating toolbar sat about 46 px left and 52 px up from its selection. Fit, Zoom to Selection and script-inserted mind maps centred on the *window*, so with a 480 px dock the drawing landed partly under the panel. On a rotated canvas, a selection marquee was drawn by mapping two corners and drawing an axis-aligned box. In hobby-os multi-monitor bring-up, the panel was centred across both screens because layer drawing took its width from the canvas, now the sum of two screens.

**What's beneath:** Mental model 4. Overlays in a fixed window-space layer used `worldToScreen` (canvas-local) without adding the canvas origin. Centring used `window.innerWidth / 2`. A correct helper existed but was not used. A doc-space rectangle is a rotated quad on screen.

**Fix:** `worldToWindow = worldToScreen + canvasOrigin`; `viewCentreWorld()` from the canvas area; map all four corners through `documentToScreen` and draw a polygon. Audit with `grep -rn "window.innerWidth\|viewState.panX"` and review each hit. In hobby-os, pass the screen size explicitly and add a pixel check per screen. Prove regression tests fail on old code with `git stash`.

**Rule:** Never use `window.innerWidth` for "visible drawing area". When you introduce a second coordinate system, grep every use of the old name.

#### Render, selection overlay and hit-testing must share one transform

**Seen in:** vector-editor (several times)

**What happened:** Typing X/Y/W/H for a curved arrow moved the arrow but left its bend behind; mouse dragging was fine. A rotated line drew its bend handle where the unrotated line would be, and grabbing the empty spot bent the curve. The selection box ignored flip, shear and render scale.

**What's beneath:** The model mixed frames: path points are origin-relative, but connector `controlPoints` are absolute world coordinates. Each path re-implemented transforms: the drag handler moved `controlPoints`, the numeric path did not; the renderer rotated the line, the handle renderer and hit-tester did not. The renderer applies `translate → rotate → scale(flip) → shear → scale(renderScale)` about the frame centre, so a box computed with rotation alone is a different map.

**Fix:** One `elementMatrix(el)` that mirrors the renderer's order, used for bounds, handles and hit-testing. Convert the pointer into the element's local frame (`unrotatePoint` about the *live* frame centre, recomputed mid-drag). Make every move and resize path update absolute sub-geometry. The strongest test: "a corner of a sheared, turned, flipped frame lands where the combined map sends it".

**Rule:** One local↔world function per element type; when a field is stored in absolute coordinates, grep every move and resize path for it.

#### Rotated and stroked shapes: show the visible box, allow only representable edits, and name which bounds

**Seen in:** vector-editor

**What happened:** A Vector bar showed the unrotated frame for rotated objects, unlike Illustrator and Inkscape. An Illustrator-style "preview bounds" toggle needed stroke-aware boxes.

**What's beneath:** An element stores an unrotated frame plus an angle; the user sees the axis-aligned bounding box (AABB). Changing only the AABB width of a shape rotated by a non-right angle is a shear in the shape's frame, because non-uniform scale does not commute with rotation or shear (A·S ≠ S·A). A stroke's edge is the centreline offset by r = width/2: curve extremes offset along the normal, caps (butt adds nothing, square adds r along the tangent, round adds a disk), and joins (miter extends to r / sin(θ/2) up to the miter limit, then bevel).

**Fix:** Compute bounds as the AABB of rotated geometry; for free rotations, force the aspect lock and scale uniformly. Show the forced lock with `aria-disabled` and a tooltip, because a `disabled` button gets no pointer events and hides its tooltip. Store outlines as runs of connected segments so joins and caps are known. Keep the preview-bounds toggle in local preferences, not the document.

**Rule:** Display geometry in the user's frame and restrict edits to transforms the model can represent.

#### Every hand-written copy of the state shape is a place a new field goes missing

**Seen in:** paint-app (several times), vector-editor

**What happened:**
- Mirror canvas: a vertical flip at 0° never redrew, because the redraw effect tracked the viewport through explicit reads (`void viewportState.offsetX; ...rotation`) and nobody added `flipX/flipY`. About 20 sites hand-composed the view transform.
- Text Balloon "sometimes responds": the select path copied every style field except `balloon`, and the change comparison also skipped it.
- "None" for background deleted the key (`bgColor: undefined` omitted), and a patch with an absent key does not overwrite the old value.
- `isPathLayer` was `paths && paths.length > 0`; deleting the last path set `paths = undefined`, silently turning a vector layer into a paint layer, and serializers normalised `[]` to `undefined`.
- A new freeform gradient fill had to be added to every place that listed `'mesh', 'pattern'` (renderer, SVG, PPTX rasterise check).

**What's beneath:** Explicit dependency lists, field lists, clone helpers, serializers and type enumerations are second copies of the schema. Intermittent bugs usually mean hidden state that depends on what happened before.

**Fix:** Grep for a sibling field (`rotation`, `offsetX`, `'mesh'`) to find every manual consumer. Derive field lists from one constant. Send explicit `undefined`/`null` for "remove", never omit the key. Make kind explicit state, not inferred from emptiness, and audit every serializer for `x?.length ? x : undefined`. Test each variant separately (H and V, 0° and rotated).

**Rule:** When adding a field or a type, grep for a sibling and update every list; for "clear", send the key.

#### Visibility state must be shared by drawing and picking

**Seen in:** vector-editor, paint-app (2×)

**What happened:** In mind-map focus mode, dimmed elements outside the branch were still selectable and draggable. Canvas scrollbars below 100% zoom flickered and vanished under the pointer while dragged. A hidden layer group still moved its children.

**What's beneath:** A canvas app has two consumers of "what is interactive": draw and pick. The focus set was computed inline in the render effect only. Scrollbars hid when the document fit, but panning allowed a margin, so dragging the thumb pulled the canvas back and hid the bar. `transformableIds` checked `visible` on leaves only.

**Fix:** Extract `focusBranchSet` into a module the canvas publishes once per render, and make hit-testing decline inert elements. Show a scrollbar whenever anything can scroll, margin included, and keep it visible for the whole drag. "A hidden group hides everything in it."

**Rule:** Any mode that changes what the user sees must also be checked against selection, hit-testing and keyboard paths; never hide a control while it is being dragged.

#### One geometry function for the screen and every exporter, and change writer and reader together

**Seen in:** vector-editor (several times), paint-app

**What happened:** The ink brush's variable width showed on canvas and PNG, but SVG export drew an even-width curve: the width logic was a private renderer method. Symbol copies were to be exported as `<symbol>` + `<use>`, but the app's own SVG importer did not understand `<use>`.

**What's beneath:** Two implementations of one shape always drift. A richer export that your importer cannot read breaks your own round trip.

**Fix:** Extract `inkbrush-geometry.ts` (pure, unit-tested) used by both renderer and exporter; screenshot-compare canvas output before and after the refactor. Add import support before changing the exporter, and test the round trip.

**Rule:** If a shape appears in more than one output, its geometry is a shared pure function.

#### Extract logic from event handlers before adding a second caller

**Seen in:** paint-app (2×), vector-editor

**What happened:** The scripting API refused wet and fluid brushes because the dry/wet/fluid routing lived inline in the pointer handler. After extraction, `Stroke Path` was found painting watercolour as hard dry stamps: a third, older copy. A plan routed API calls through UI stores, but the stores were one-line dispatchers to handlers the canvas registered. In vector-editor, a command registry could not be imported in a unit test: under bun, solid-js resolved its server build, and importing the store pulled icons that called client-only APIs.

**What's beneath:** Logic embedded in a UI handler cannot be reused, so each new caller re-implements a subset. A module that cannot be imported headless is an architecture signal.

**Fix:** `routeBrush` in its own module, called by pointer, API and Stroke Path; a test records which route each stroke took and failed on the previous commit. The API takes the engine as an injected dependency (33 unit tests with a fake engine). vector-editor's command core injects history and notifications through a UI port filled in `onMount`.

**Rule:** When a second caller needs logic from a handler, extract it first; grep callers of the lower-level primitive for silent duplicates; verify a plan's cited code paths before implementing.

#### Per-endpoint effects do not apply to closed paths; navigation follows geometry

**Seen in:** paint-app, vector-editor

**What happened:** A G-pen circle had a gap at its right edge, measured 0 px wide at the joint vs 16 px elsewhere. In vector-editor, after the default mind-map layout became "balanced", arrow-key navigation was backwards on the left half.

**What's beneath:** The closed shape was stroked as one stroke starting and ending at the same point, so both tapers met there. Navigation hard-coded Left = parent, which is only true for one layout.

**Fix:** `withoutTaper(brush)` for closed outlines (also arrowheads, caps). `nextMindmapNode` picks the parent, child or sibling that lies in the pressed direction from current positions.

**Rule:** When you change a default, grep for code that assumed the old default.

#### One user action is one undo step, routed through one choke point

**Seen in:** paint-app (several times), vector-editor

**What happened:** Undo was disabled while an adjustment panel was open; toolbar buttons computed "can undo" in eight places. Adding a named layer through the API took two undos. A Fill FG/BG switch (a setting for new shapes) pushed an empty undo step. Each colour-picker drag move was its own step. Deleting a mind-map node left orphan children and a connector into empty space.

**What's beneath:** The panel's live preview writes into the layer, so a document undo under it would corrupt state. Undo snapshots are taken once at the top of an operation, so all the effects of one action must happen inside it.

**Fix:** The panel gets its own coalesced edit stack; all undo paths go through `history-store`, which steps the panel first; an engine guard refuses undo under a live preview; every button reads `canUndo()`. Wrap multi-step calls in `engine.batchHistory(fn)`. Push a step only for fields that affect the selection, and make the bar reflect state after undo. Debounce commits during drags. Expand deletes with `withHierarchyDescendants(ids)` inside the single `pushToHistory()`, after checking `parentId` has no other users. Merge non-adjacent layers by moving them together first, all in one undo group.

**Rule:** Test "each control change is one undo step" and "after undo, the UI shows the current state".

#### Undo derived layers by their spec, and prove the re-render is deterministic

**Seen in:** paint-app

**What happened:** Text and vector layer undo read the whole layer back from the GPU and diffed tiles, which was slow and restored pixels but not the editable text spec.

**What's beneath:** For layers whose pixels derive from data, the spec is the source of truth and tiny. But replay is only safe if rendering is a pure function: unseeded brush jitter would make undo draw a different picture.

**Fix:** History entries store specs before and after and re-rasterize. Claude first grepped `rasterizePathSpec` for `Math.random`, confirmed a fixed seed, and added a bit-exact test with a jittered brush.

**Rule:** Before replacing stored results with recomputation, prove determinism with a bit-exact test.

#### Simulated or deferred state needs an explicit "settle" before undo and export

**Seen in:** paint-app

**What happened:** A fluid stroke via the API "reported success but nothing showed up in the export".

**What's beneath:** A fluid brush deposits into a drying simulation; paint keeps moving after pointer-up and is committed to history and the layer only when it dries. The composite excludes wet paint.

**Fix:** Dry before export or undo; `Stroke Path` dries at once; API `undo()` dries then undoes.

**Rule:** For anything asynchronous or simulated, define what "done" means for undo and export, and test after it settles.

### Persistence and data safety in browser apps

#### Re-validate after every `await`: walk a frozen snapshot and discard stale results

**Seen in:** paint-app (2×)

**What happened:** Autosave yields every ~8 ms so drawing stays smooth. Deleting a layer mid-save left storage missing a *different* layer, and in another path `GL_INVALID_OPERATION: glReadPixelsRobustANGLE` appeared because the save read a layer whose textures had just been deleted. A save timer during video export wrote the recording's state over the real drawing.

**What's beneath:** Single-threaded JavaScript protects you only between `await`s. A `splice` during the walk shifts indices, so the iterator skips one element and visits another twice.

**Fix:** `snapshotTree(layers)` before the walk; `sameTree(snapshot, live)` after; on mismatch throw a stale-save error and retry. Check the layer still exists before each strip readback. Refuse to save while replay or export holds the engine, and have them await any in-flight save. Test by deleting at +0/+40/+100 ms during a save.

**Rule:** Any async function that iterates shared mutable state needs a snapshot, a lock or a version check.

#### Never turn a load error into an omission that the next save writes as a deletion

**Seen in:** paint-app (several times), olap-engine

**What happened:** A layer could vanish on open, and the next autosave made it permanent. `Promise.all` over 256×256 tile decodes rejected on one bad tile, the decoder returned `null`, and the loader filtered nulls out. Separately, one failed `indexedDB.open` took the whole app to the error boundary. In olap-engine, saving a TM1-style rule silently replaced the user's stored input values.

**What's beneath:** Decode failures are often transient (memory pressure, bitmap limits). Dropping the item makes the in-memory state "agree" with the loss, so a later save destroys the original.

**Fix:** Decode tiles independently (settled semantics) and report damage per part; always keep the layer. Before opening a damaged drawing, write "<name> (original)" from the untouched stored bytes. One shared `openIdb()` with an in-memory `fake-indexeddb` fallback and a visible "Autosave is off for this session" card. In olap-engine, Save returns 409 while rules would overwrite input cells; the page shows "Replace N cell(s) and save", and the confirmation carries the count so a changed set asks again.

**Rule:** Preserve the source copy before any write that may overwrite it; any operation that can replace user data needs a preview and a confirmation bound to that preview.

#### Every exit from a stateful screen needs the same save gate

**Seen in:** paint-app

**What happened:** Switching drawings saved first, but the gallery button, Back, closing the last tab, an app-update reload and closing the browser tab did not.

**What's beneath:** Save-before-leave was implemented in one remembered path, not as a property of leaving. `vite-plugin-pwa` with `registerType: 'autoUpdate'` reloads as soon as the new service worker activates, with no hook to defer (found by reading the plugin's `register.js`).

**Fix:** `leave-gate.ts` plugged into Solid Router's `useBeforeLeave`; a failed save cancels navigation and keeps the editor usable. Hold update reloads until the pen is up and the drawing is saved. Prompt in `beforeunload`. A one-shot "reload once on chunk load failure" guard must re-arm after a successful load, or the second failure hangs the tab.

**Rule:** List every way a user can leave (navigation, tab close, update reload, crash recovery) and test each.

#### Locks for UX, revision checks for correctness

**Seen in:** paint-app, collab-notes

**What happened:** Two tabs could open the same drawing, and the later save silently replaced the other tab's strokes. In collab-notes, every tab opened its own sync socket and drifted.

**What's beneath:** IndexedDB serialises transactions, not read-modify-write cycles that span them. Browser tabs share storage but not memory.

**Fix:** Take a Web Lock (`paint-app-doc:<id>`, `ifAvailable`) *before* reading; a second tab shows "open in another tab" with "Edit here instead" (BroadcastChannel `release`/`ack`, "Take over" after 3 s). Backstop: a `rev` counter checked at write time (`putDocument(meta, data, { expectRev })`); the loser is saved as "(conflict copy)". collab-notes elects one leader tab with `navigator.locks.request(name, ...)` held for the tab's life; only the leader opens the socket, and a `BroadcastChannel` relays updates tagged with a `FROM_TAB` origin so they are not saved twice.

**Rule:** Any record more than one tab can write needs a version check at write time; never destroy the loser's data.

**Working with the LLM:** Claude asked which second-tab UX the user wanted before building, then wrote the pure logic with fake lock managers so it was unit-testable without a browser.

#### Saved files store parameters: version the math, keep golden renders, and keep UI state out of the document

**Seen in:** paint-app (several times), vector-editor, nl-to-sql

**What happened:** A Hue/Saturation fix to Photoshop-style Lightness would have lightened every existing layer with positive Brightness. In vector-editor, a workspace mode stored in `globalSettings` would have been copied into every document. In nl-to-sql, a changed default view did not reach a browser that had already stored the old value.

**What's beneath:** Changing the formula behind a stored parameter changes every old file on next open. Without a per-object marker, new and old objects cannot be told apart after the change ships. A stored preference overrides a new default.

**Fix:** A math-version marker per layer (new and imported layers get new math; unmarked keep old) plus an explicit migrate switch. A render-compat test reopens four small drawings saved by the current version and compares with reference PNGs; prove it can fail by changing the old math by 10%. Fixtures may be regenerated only to *add* drawings. Keep UI modes and toggles in localStorage, and test that the saved document is byte-identical in any mode. Version preference keys (`.v2`) when everyone should get a new default.

**Rule:** "An update never changes how an existing drawing looks." Add a version marker whenever the formula behind a saved setting changes.

#### Temporary replace-then-restore must round-trip through the lossless format

**Seen in:** paint-app

**What happened:** After timelapse replay or video export, pixels moved past the canvas edge, impasto relief and PSD data were gone.

**What's beneath:** The replay snapshot used the cropped on-canvas serialisation, which never held off-canvas data.

**Fix:** Flush saves, play or export, then reload layers from that save. Test with a layer half off-canvas.

**Rule:** Never restore from a convenience snapshot; test with data outside the visible area.

### Collaborative editing: Yjs, ProseMirror and local-first

#### Anything that leaves the collaboration boundary is built from the current value, not from update bytes

**Seen in:** collab-notes (publish and duplicate)

**What happened:** "Publish to the web" and "Duplicate page" were being built.

**What's beneath:** A Yjs/yrs update or state holds the edit history, including tombstones of deleted content (GC may not run, for example when snapshots are kept). Sending raw doc bytes to an anonymous reader, or cloning them, carries text the author deleted (mental model 6).

**Fix:** The server converts the current doc to ProseMirror JSON in Rust and serves only that JSON from `GET /api/public/{slug}`. Duplicate rebuilds a new `Y.Doc` by walking live values (maps, arrays, `XmlElement`/`XmlText`) and remapping ids. Tests check that deleted text appears in neither.

**Rule:** Public links, exports and copies come from the live structure, never from history.

#### Authorise CRDT data at document granularity; finer views are server projections

**Seen in:** collab-notes

**What happened:** Guests should see only pages shared with them, but the page tree lived in one folder doc per workspace.

**What's beneath:** A CRDT doc syncs as a whole and cannot be redacted per reader, so sending the folder doc would leak every page name.

**Fix:** Guests never attach the folder doc. The server computes a `SharedView` from the guest's grants and sends it over REST; the socket allows attaching only granted doc ids. Renames trigger `tree_changed`; revocation sends `AccessChanged{can_read:false}` and closes the page.

**Rule:** Design document boundaries around who can read them.

#### Compacting a shared append-only log must delete only the rows it merged

**Seen in:** collab-notes

**What happened:** With two tabs on one profile, one tab could delete the other's edits permanently.

**What's beneath:** Each tab appended Yjs updates to one IndexedDB log. `compact(oid, state)` encoded *this tab's* doc and replaced the whole log, deleting rows another tab had appended but this tab had never loaded.

**Fix:** `load` returns keyed rows; `append` returns the key; `compact(oid, state, replaces: key[])` deletes only those. A two-tab regression test runs against memory and IndexedDB stores.

**Rule:** Never "truncate and write a snapshot" over a log others can append to.

**Working with the LLM:** Claude found this while designing multi-tab sync, by re-reading the storage contract under a new concurrency model. Ask the model to re-check storage contracts whenever concurrency changes.

#### Overlays on shared text use relative positions and decorations, never edits

**Seen in:** collab-notes

**What happened:** Comments had to follow edits, survive reloads, and work for read-only guests.

**What's beneath:** An absolute offset goes stale with every remote edit. A mark changes the shared document, which a read-only guest cannot do.

**Fix:** Store anchors as two encoded Yjs relative positions (y-prosemirror's `absolutePositionToRelativePosition`), and draw highlights as ProseMirror decorations. The resolver needs the sync binding's mapping, which is ready only once the view exists, so refresh decorations when the view is set.

**Rule:** Presence, comments and highlights are view-only overlays on CRDT-relative positions.

#### Side effects of document changes run only on the client that made them

**Seen in:** collab-notes (2×)

**What happened:** Deleting a sub-page block should trash the child page, and undo should restore it. Run on every client, remote updates and initial loading would trash pages too. When tables and columns introduced nesting, the sub-page watcher scanned only top-level blocks, so dragging a sub-page into a column looked like a deletion.

**What's beneath:** Remote updates and loading arrive through `applyUpdate`, which is not local. A "flat document" invariant was spread implicitly across commands, ids, export, server indexing and watchers; a destructive reconciler (trash-on-missing) is the most dangerous one to miss.

**Fix:** Reconcile only when `tr.local && canEdit()`. Keep the pure diff logic in a `.ts` module with tests for undo and remote deletion. When nesting arrived, grep `depth !== 1|doc.forEach|doc.child(|childCount`, add `blockListAt`/`readingOrder` helpers, make the watcher scan deeply, and add per-cell separators in server search text.

**Rule:** Guard CRDT-triggered side effects to the originating client; when you break an invariant, grep client, server, export and watchers.

#### Normalising plugins must join the undo group of the change that triggered them

**Seen in:** collab-notes

**What happened:** Ctrl+Z did not undo a duplicated block or an Enter split, though it undid other edits.

**What's beneath:** An ids plugin used `appendTransaction` to give new blocks ids. y-prosemirror records or skips whole transaction groups by the `addToHistory` meta, so the follow-up transaction broke the grouping.

**Fix:** Read `y-prosemirror/src/plugins/sync-plugin.js` in node_modules, then copy the triggering transaction's history setting onto the ids transaction. Test "new ids join the change's history unless the change stays out of it".

**Rule:** When undo "doesn't work", first rule out lost focus and an intervening change, then read the binding's source.

#### Revert is a new forward edit plus a safety snapshot

**Seen in:** collab-notes

**What happened:** Page version history needed list, preview and restore.

**What's beneath:** Swapping a CRDT doc's state would merge old and new histories on other replicas.

**Fix:** The compactor saves versions in its transaction (rate-limited, latest few kept). Restore first saves the current state as a version, then rewrites content as a normal synced edit. Preview is a read-only editor over the version's JSON.

**Rule:** Never replace collaborative state in place.

**Working with the LLM:** Claude noticed its own doc comment ("can itself be undone the same way") was false and corrected it before committing.

#### Presence belongs to a connection; clean it up on the server

**Seen in:** collab-notes

**What happened:** After leader handover no cursors showed anywhere; closed tabs' cursors stayed visible.

**What's beneath:** `awareness.setLocalStateField(k, v)` updates a field of the existing local state; after `setLocalState(null)` it silently does nothing. Awareness is relayed, never stored; a dead connection's state lingers until the 30-second timeout, or forever if the relay never forwards a removal.

**Fix:** `awareness.setLocalState({ ...(awareness.getLocalState() ?? {}), user: me() })`. The server parses enough of the awareness encoding to remember client ids per connection and broadcasts a removal (clock + 1, state `null`) when it closes. Clients say goodbye on `pagehide`.

**Rule:** Treat ephemeral presence as owned by a connection.

#### Sync at scale: echoes plus serial processing plus timeouts make reconnect loops

**Seen in:** collab-notes

**What happened:** A 3,000-row database "never opened"; the socket reconnected about every 15 s.

**What's beneath:** (1) After syncing each row, the client sent back its whole delete set: `Y.encodeStateAsUpdate` always includes all deletions, and every overwritten cell leaves one. (2) The server handled a socket's frames serially, so replies queued behind 3,000 attaches and the client's 15 s ack timeout restarted the connection. (3) Opening a doc wrote to Postgres. (4) The grid re-rendered per arriving row.

**Fix:** Skip updates that only repeat deletions just received (tested so offline deletions still go out); read-first `ensure_collab`; a `SyncBatch` frame of up to 500 docs; throttled redraws. From "never" to first rows in about 3 s.

**Rule:** Reconnect loops often mean a timeout plus serial processing; look for the work the queue waits on.

#### ProseMirror traps: `this` in dispatch, one namespace for nodes and marks, and keys that must be swallowed

**Seen in:** collab-notes

**What happened:** `ReferenceError: Cannot access 'view' before initialization` in `dispatchTransaction`; `RangeError: code can not be both a node and a mark`; Tab moved focus out of the editor when a block could not indent.

**What's beneath:** `const view = new EditorView(el, { dispatchTransaction(tr) { view.updateState(...) } })`: y-prosemirror's sync plugin dispatches during the constructor, while `view` is in the temporal dead zone. Node and mark names share one namespace. A keymap command returning `false` means "not handled", so the browser runs Tab's default.

**Fix:** `dispatchTransaction(tr) { this.updateState(this.state.apply(tr)); }`; rename the mark `inlineCode`; `Tab: chainCommands(shiftIndent(1), () => true)`.

**Rule:** Callbacks passed to a constructor must not close over the variable receiving its result.

**Working with the LLM:** Unit tests on `EditorState` alone could not catch the TDZ error; only opening the app and reading the console did.

#### A reusable editor hosts app content through reference-only nodes and adapters

**Seen in:** collab-notes

**What happened:** The block editor had to stay reusable for zen-ui while the app needed inline databases and image uploads. Markdown export split a Shift+Enter callout into two blocks.

**What's beneath:** If the editor imports app concepts it cannot move. A hard break is `\n` in a text node; written as-is, it starts a new paragraph when read back. CommonMark markers count only at line start.

**Fix:** An `embed` node `{kind, ref}` with a NodeView that sets `stopEvent`/`ignoreMutation`; the app supplies `embeds: Record<kind, EmbedRenderer>` (Solid `render(...)` returning dispose) and a `files` handler (`upload`, `resolve`); the image block is inserted only after upload succeeds. Escape only at line start; write in-block newlines as `<br>`. Test Markdown by round trip. For offline attachments, let the client choose the file id, queue bytes in IndexedDB, flush under a Web Lock, and make the server idempotent on the id; test with `context.setOffline(true)` and a second browser context.

**Rule:** Enforce "no app imports" in a reusable editor package. When a round-trip test fails, first ask whether the expectation is wrong.

### Canvas-rendered animation and video (anim-engine and the video pipelines)

#### Measure what reaches the screen by instrumenting the lowest drawing call

**Seen in:** a 7-episode code tutorial (saved as a standing rule)

**What happened:** Code panels looked fine on a monitor but were unreadable on phones. Nobody knew how small the text was, because panel and screenshot scales changed per scene.

**What's beneath:** `fontSize: 30` in source is not the size on screen. Panels are scaled to fit, 1600×900 screenshots are drawn into smaller boxes, and the canvas transform multiplies everything. Only the transform at draw time tells the truth.

**Fix:** A probe loaded with `node --import probe.mjs render.mjs --stills` wraps `fillText`/`drawImage`, multiplies `getTransform().a` by the font px, and writes one JSONL row per still. Code was 13–24 px; phones need about 32 px at 1080p. After the fix, all 619 stills measured code 26–32 px. The probe also found unsuspected small text (a 19 px address bar).

**Rule:** For "is it readable", instrument the renderer and set a numeric threshold.

#### Bind animation to content, not positions, and check sync mechanically

**Seen in:** YouTube video pipelines (several times)

**What happened:** Inserting one narration line broke a render (`line 4: no "panics" #0 in ...`), and elsewhere a figure wrote code at the wrong moment because `beats[4]` should have been `beats[6]`. The picture lagged the voice: a typing animation ran at a fixed rate, so the coach said "it throws" before the `throw` line appeared. In sequential beat scripts, a filler `stand` pushed a pointing action 1.57 s late.

**What's beneath:** Index anchors shift when lines are inserted; a word lookup fails loudly, a beat index fails silently. In a sequential model, `start = max(at, prevEnd)`, so a long previous beat drifts every later one regardless of `at`.

**Fix:** Prefer anchors that name the text and throw when missing. Drive visual events from cue words in the voiced timeline (`c.highlight(n, { at: cueTime(word) })`), show listings whole, and pad cached voice clips with silence for read-time holds (no re-voicing). Diagnose with `ffmpeg -af silencedetect=noise=-40dB:d=0.35` against caption starts, then frames at caption times. Extend the frame checker to report "beat N starts 1.57 s after its cue". After any wording change, build all stills before a multi-hour render; stills sample a few times per line, so helpers with time-gated returns (a `None` before drop time) still need guards.

**Rule:** Encode the visual invariants of generated media as build-time checks, and give preview tools that degrade gracefully a strict mode (`STRICT_CHAPTERS=1`).

#### Check library vocabularies before you use them

**Seen in:** YouTube video pipelines (several times)

**What happened:** `Unknown mood "excited". Known: neutral, happy, joyful, ...`; a whole scene used invented expressions. A new scrolling code window built and passed checks but never moved.

**What's beneath:** The model writes plausible enum values instead of reading the exported keys. The renderer interpolates only keys present in the target's `props`; a track on an undeclared property compiles and is ignored.

**Fix:** `node -e "import('./kit.mjs').then(K => console.log(Object.keys(K.EXPRESSIONS)))"` before writing scenes, and put the list in sub-agent briefs. Declare custom animated properties (`c.target.props = { ...c.target.props, scroll: 0 }`) and verify with a mid-animation frame.

**Rule:** Print the valid set; verify with a frame from mid-animation, not "it built".

#### Find spatial bugs by rendering frames and looking, then lock them with a number

**Seen in:** anim-engine (across sessions), site-rebuild, game-demo-3d

**What happened:** "The door is opened from the wrong side?" The code looked plausible. A first fix turned the door edge-on at the demo's camera angle, so it disappeared. In a gait review, the run looked like stiff scissors.

**What's beneath:** Side, direction and depth order depend on camera and timing; they cannot be seen in code. The run used the walk's bob phase: a walk vaults over a straight leg (highest at mid-stance), a run is a spring (lowest at mid-stance, airborne with legs apart). An existing test asserted the wrong phase.

**Fix:** A throwaway `src/zz-*.test.ts` draws chosen frames with `@napi-rs/canvas`, PIL tiles them into a contact sheet, and the model reads the PNG. Then add a numeric test (which side the handle is on per `hinge`/`opens`) and delete the throwaway files. The Playwright MCP server writes only inside its allowed roots, so save screenshots under `.playwright-mcp/` and gitignore it.

**Rule:** For visual or motion changes, render before and after sheets, then turn what you saw into an assertion. Name physical claims in motion tests ("airborne with legs apart").

#### Rotations: avoid gimbal lock and compose in the parent's frame

**Seen in:** anim-engine

**What happened:** A seated figure could not open its knees; arms held forward could not bring hands together; `spread` did nothing.

**What's beneath:** Each joint had two Euler angles: `Direction = Rz(spread) · Rx(swing) · rest`. When swing points the limb straight forward, it lies on the spread axis, so rotating about it does nothing. That is gimbal lock: two axes align and a degree of freedom disappears. Child bones *added* angles as if all shared the body frame.

**Fix:** Treat swing and spread as one tilt (axis-angle from the rest direction), whose singularity sits at the pose opposite rest, which poses rarely use. Compose each bone in its parent's frame. For IK with two solutions, pick the one closest to the current angles. Dump every saved pose's joint positions before and after and diff them.

**Rule:** Put a rig's singularity where poses rarely go, and prove which saved poses a rotation change moves.

**Working with the LLM:** Claude first declined the change ("it would move every saved pose"), shipped safe fixes, and did it later with a before/after dump. Good conservative behaviour.

#### Deterministic rendering: hidden state still affects pixels

**Seen in:** a YouTube course renderer (several times)

**What happened:** Hidden glow and sparkle shapes kept their last positions at opacity 0, which changed antialiasing of nearby pixels depending on the previous frame. A shard check failed with 71,853 px differing at one frame. Several parts had worked around a caret bug separately.

**What's beneath:** "Invisible" geometry can still touch rasterisation. The size of a pixel diff separates a real state leak from raster noise.

**Fix:** Park hidden shapes in the kit's hide path; list all differing DOM nodes (`TRIAGE_ALL=1`); fix the carets at the source. For a library upgrade inside a deterministic renderer: pin, side-load, test that sampling is pure (same `t` gives the same pose regardless of prior samples), and record API calls against your adapter.

**Rule:** When two consumers work around the same bug, fix it in the shared kit.

#### Motion design: gate scaled content by scale, and never dissolve two texts in one place

**Seen in:** YouTube video projects (several times)

**What happened:** In a "zoom through scale" scene, inner labels showed as giant text mid-zoom. A dissolve between two code files in the same spot showed a ghost of both.

**Fix:** Tie label opacity to zoom depth (`alpha = 1 - span(depthAt(t), 1.0, 1.08)`); use a hard cut between different texts. Fix rendering details (tab expansion, wrapping at spaces) once in the shared terminal helper and check that rejoined lines equal the recorded output.

**Rule:** Anything drawn inside a scaled layer is gated by the layer's scale, not by time alone.

#### Headless GUI and long renders: remove every route to the real desktop, and detach long jobs

**Seen in:** vector-editor (VS Code tests, then Inkscape), YouTube pipelines (several times)

**What happened:** Under `xvfb-run`, Inkscape screenshots were blank and two windows appeared on the user's real desktop. Renders queued in the session's shell died when the session restarted.

**What's beneath:** `xvfb-run` only sets `DISPLAY`. GTK prefers Wayland when `WAYLAND_DISPLAY` is set, and the snap launcher re-points apps at the session's Wayland socket unless `DISABLE_WAYLAND=1`.

**Fix:**
```bash
timeout 140 env -u WAYLAND_DISPLAY xvfb-run -a -s "-screen 0 1600x1000x24 -nolisten tcp" bash shoot.sh
# inside: DISABLE_WAYLAND=1 GDK_BACKEND=x11 inkscape sample.svg &
#         ffmpeg -f x11grab -video_size 1600x1000 -i $DISPLAY -frames:v 1 out.png
```
Poll `xdotool search --class` instead of sleeping. Run long renders as `systemd-run --user` units and keep all inputs on disk so a restart costs only compute.

**Rule:** Check with one quick launch that nothing appears on the real screen before a long capture.

**Working with the LLM:** This recurred despite a memory note "GUI apps only under xvfb-run", because the note had the command but not the mechanism. Memory rules need the why.

### Display server and toolkit bring-up (hobby-os)

#### A compositor must honour the client's buffer format and never map memory a client can shrink

**Seen in:** hobby-os, hobby-os-zig

**What happened:** GTK 3 menus showed a thick black border. Porting the shm module raised the question of `mmap` versus copying.

**What's beneath:** GTK draws client-side shadows in a transparent margin. The server read every shm buffer as XRGB and copied it opaquely, so transparent pixels became black. Wayland buffers declare their format: `ARGB8888` has premultiplied alpha, `XRGB8888` does not. If the server `mmap`s a client's memfd, the client can `ftruncate` it, and the server's next access past the new end raises SIGBUS and kills the compositor.

**Fix:** Blend ARGB buffers with premultiplied "over" (`dst = src + dst·(1 − a)`); keep XRGB as the opaque fast path. Read rows with `pread` at `offset + y·stride` with checked arithmetic, and treat short reads as a protocol error for that client (or seal the memfd with `F_SEAL_SHRINK`).

**Rule:** Branch on buffer format; never `mmap` memory an untrusted peer can resize.

#### Protocol servers: log why you drop a client, version new events, and give every wait a no-op path

**Seen in:** hobby-os (several sessions)

**What happened:** The `foot` terminal "did not appear" with no message. Super+Right did nothing after Super+Left tiled a window. New panel features had to keep old Rust clients working.

**What's beneath:** The server dropped foot for an "invalid pool size": an arbitrary 256 MiB cap that protected nothing, since the server only copies from validated buffers. The compositor moved a window only after the client committed a buffer at the new size; both tile halves requested the *same* size, the terminal had already answered it, so it committed nothing and the move waited forever. A Wayland client binds a global at `min(advertised, supported)`, and the server may send only events of the bound version.

**Fix:** Log every `wl_display.error` with object, interface and reason. Grep the client's source for the globals it requires and build exactly those. Track the size each client last answered and place immediately when a request equals it. Add events by bumping the interface version and sending them only to clients that bound it.

**Rule:** Limits must protect a real resource; test the same request twice in a row.

#### Use the protocol's ordering barrier, not clocks, and keep hot keys in the compositor

**Seen in:** hobby-os-zig, hobby-os (several times)

**What happened:** If the compositor stalled while a key was held, the client's repeat timer fired before the delayed release arrived, typing extra letters. Volume keys needed to work.

**What's beneath:** A Wayland client runs key repeat from its own timer and cannot tell "still held" from "release not delivered". The only reliable order is the order of events on one connection. A global shortcut implemented by a client that reads every key is a keylogger.

**Fix:** The server delivers all pending input before serving requests each loop turn, so a `wl_display.sync` reply always follows queued key events. Clients send `sync` after the repeat delay and repeat only if the key is still held when `done` arrives. The compositor recognises media keys, never forwards them, and sends a content-free event on a versioned private protocol. Animations paced by frame callbacks need a time-based fallback to their end state, a reduced-motion switch, and bounded maths (an integer ease overflowed for absurd durations).

**Rule:** For "is X still true across a stalling peer", use sync or ping; shortcuts are the compositor's job.

**Working with the LLM:** Claude said the stall case could not be reproduced in the VM, so only unit tests covered it. That honesty is what you want.

#### Toolkit bring-up on a minimal sysroot: find hard-coded data paths and missing symbols

**Seen in:** hobby-os (several times: xkb, locale, fonts, Firefox)

**What happened:** Geany died with `Gdk-ERROR **: Failed to create XKB keymap`. Firefox's `libxul.so` would not load against a Wayland-only GTK.

**What's beneath:** GTK's Wayland backend still builds a default keymap via libxkbcommon at init, which needs the xkeyboard-config database at a compiled-in path (found with `strings libxkbcommon.so`); foot and Qt tolerated its absence. `libxul.so` imports 18 `gdk_x11_*` functions and is linked `BIND_NOW`, so every symbol is resolved at load time even if the X11 path never runs.

**Fix:** Install a pinned, checksum-verified `xkeyboard-config`. Build GTK with both backends and diff `nm -D --undefined-only libxul.so` against the libraries' exports; add a build assertion for one key symbol. Read the *first* ERROR lines, not the last fatal one.

**Rule:** `strings` a library for hard-coded data paths; compare a prebuilt binary's undefined symbols with your exports before running it.

#### Make startup races converge, and do not ship protection that is not protection

**Seen in:** hobby-os

**What happened:** A theme screenshot showed the terminal flush under the panel instead of with the usual gap. A taskbar protocol was planned for "system programs only".

**What's beneath:** Terminal and panel start concurrently; whichever maps first decides placement. Every program in the session runs as the same uid, so a uid- or name-based check can be impersonated.

**Fix:** A window pushed out from under a newly reserved zone lands where a newly opened window would. Compare new screenshots with the last committed ones (`git show HEAD:docs/screenshots/x.png`). Drop the fake check and document the gap until application confinement exists.

**Rule:** Make the later event produce the state the earlier order would; name the isolation mechanism before adding an authorisation check.

### Product and UX patterns

#### The URL is the list state: remember it, validate it, and restore defaults with `replace`

**Seen in:** crm-saas, erp-port

**What happened:** In crm-saas, "← Projects" and delete redirects returned to an unfiltered list, because links were rebuilt from ids. In erp-port, a per-user default view that opened automatically made Back bounce to the bare list, and would have overridden a shared link with filters.

**What's beneath:** The URL already encodes search, sort and filters. A stored return URL is untrusted input (an open-redirect or cross-group leak vector). Auto-applying a default by navigation pushes a history entry.

**Fix:** Each list page stores its own current URL. `resolveReturnHref(stored, expectedPath, groupContext, fallback)` returns it only if same-origin, on the expected path and in the same group. Apply a default view only when the URL has no list state, with history `replace`.

**Rule:** Validate stored return URLs before redirecting; automatic state restoration uses `replace` and yields to explicit URL parameters.

#### The server owns permissions; the UI renders what the server says

**Seen in:** a client project, a private code-search console

**What happened:** Role checks like `holds(me, ticket, "area_owner")` were spread across components and would diverge from a configurable server matrix. An admin UI offered actions the server would refuse.

**Fix:** `/auth/me` returns computed permissions (`{site_id, area_id, permission, own_only}`); one `permissions.ts` (`may`, `mayOnSite`) replaces role checks. Disable controls the server would reject, and give each refusal its own error code ("The repository has no commit to index yet", not a generic 503).

**Rule:** Never invent a client-side rule table; mirror the server's decisions.

#### Defaults and metadata: enumerate what a generic mechanism will touch

**Seen in:** erp-port (several times)

**What happened:** A Country picker on a new Company showed the newest of 250 countries, not the site's. Making report pages apply declared param defaults would also activate defaults like "Today" as literal text. A field `description` sent by the API was rendered nowhere, for every DocType. Currency formatting on every number column would mislabel quantity targets.

**What's beneath:** A generic mechanism activates every existing declaration, not only the new one. Real data often lacks the "obvious" settings (no country in System Settings on the dev site).

**Fix:** Rank empty pickers by context: the user's permission default, then the site default, then the companies' own values, then recency. End default chains with a data-derived fallback (the country most companies are in), after checking live data with curl. List every declared default before enabling the mechanism. Add `description` to the frontend type and show it on focus. Format as money only when the field is money in every mode.

**Rule:** Before turning on generic behaviour, list all inputs it will now act on; when a feature depends on metadata, verify the frontend type and renderer consume it.

#### One source for every representation of the same fact

**Seen in:** browser-tools (several times)

**What happened:** BreadcrumbList JSON-LD said "Home › full page title" while the visible trail said "Home › Category". After OCR was removed, privacy and how-it-works pages in 12 locales still described an "OCR language pack". SEO variant pages risked becoming near-duplicates.

**Fix:** One `Crumbs` component and a prerender helper generate both the trail and the JSON-LD, with a translated `aria-label` and an RTL check. Removing a feature means grepping its vocabulary in every locale, policy page, article and config, then `npm uninstall` and re-grep. SEO variants are thin routes over one shared panel with a starting option, each with its own title, FAQ and example; land the refactor as its own commit.

**Rule:** Structured data mirrors the visible UI; a removed capability left in legal copy is a false claim.

#### Embedding an app in a host (VS Code webview): audit eval, paths, workers, downloads and keys

**Seen in:** vector-editor

**What happened:** `.vector-editor` files had to open in a VS Code custom editor tab.

**What's beneath:** The webview URL is `vscode-webview://.../index.html`, so pathname routing breaks and relative `history.replaceState` throws with a cross-origin `<base>`. The CSP blocks `eval`/`new Function`, which the app's plot tool and scripts need. The service worker and IndexedDB autosave must be off, because the file on disk is the document. VS Code's host page (`webview/browser/pre/index.html`, `isUndoRedo`) intercepts Ctrl+Z and forwards it to the workbench, so a page that also handles it undoes twice.

**Fix:** A `vscode-bridge` gated on `isVSCode()`, mirroring the existing Tauri bridge; route downloads to the host's Save dialog via `postMessage`; reuse autosave's "what counts as an edit" list for dirty tracking; a unit-tested CSP builder; a real-VS Code test asserting one keystroke = one undo.

**Rule:** Before embedding, grep for eval, absolute fetches, service workers, history API, downloads and global key handlers, and read the host's key-forwarding source.

#### A chat-shaped UI promises memory and scope it may not have

**Seen in:** a private code-search agent

**What happened:** A user asked the sidebar "what this repo is all about" and got an answer about a different, indexed repository. Follow-ups like "and where is it called from?" could not resolve "it".

**What's beneath:** The extension picked the server repository whose name matched the folder, else all repositories; the repo was never enrolled. Retrieval runs on the literal question, so pronouns retrieve nothing.

**Fix:** Show which corpus and commit an answer came from, and warn when open folders have no indexed repository. For follow-ups, rewrite the question into a standalone one before searching, then answer with history.

**Rule:** If a UI looks like chat, either support follow-ups or make single-shot obvious.

#### Navigation and presentation follow the user's mental model

**Seen in:** erp-port, vector-editor, browser-tools

**What happened:** The user asked whether the ERP sidebar should become a deeper tree. Going back to a previous slide replayed its build steps. A file dropped on a start page had to reach only the tools it was dealt to.

**Fix:** Keep two levels plus search; fix long lists with sub-headings and collapsible sections (validated server-side) and an icon rail with flyouts. On ← show the slide fully built (`buildAll()`), and add a "behaviour unchanged" control test (forward still reveals one step at a time). Restrict cross-page hand-off of user files to the dealt tools; store tool names, never files.

**Rule:** Fix long lists before adding depth; include a control test that proves unchanged behaviour stays unchanged.

## Checklist

- Before writing UI with zen-ui, read the installed `.d.ts`, built CSS tokens and icon list; grep for an existing component.
- Pin framework versions from `npm view` and the peer ranges of the library you cannot replace.
- For every Solid effect, name its trigger; use `on()` and `untrack` so helpers do not add dependencies.
- Capture values before `await`, before closing a dialog, and before changing the signal that controls a `<Show>`.
- Use `<Index>` and `window` listeners for lists with drags, focus or menus; never recreate a stateful widget on data change.
- Make controlled components emit change callbacks only for user intent, and guard handlers with an equality check.
- Import CSS in the order reset → library → theme → app; prefer compound selectors and `@layer` over `!important`.
- Put `min-width: 0` / `min-h-0`, `minmax(0, 1fr)` and `border-box` along the chain from the viewport root to each scroller.
- Diff the CSS custom properties and utilities you used against what the built CSS defines.
- Compute contrast for every token pair: 4.5:1 for text, 3:1 for UI boundaries; set `color-scheme` per theme; do not transition theme colours.
- Register fonts before any canvas text call; check glyph coverage with `fc-query`; use a shaping engine for Indic scripts.
- Check every screen at 390 px; every control hidden at a breakpoint must be reachable another way.
- Measure the accessible name of each interactive element in a real browser; label icon-only buttons and give modals `role="dialog"`.
- Give every drag or gesture a keyboard and touch path; bind shortcuts on `e.code` with exact modifiers through one registry.
- Prove each new test fails on the old code (path-scoped `git stash`), and add a positive control to every equivalence test.
- In browser checks, attach `pageerror` and console listeners and drive the user's real path, not a preloaded end state.
- Click a custom checkbox or radio's visible label; keep role locators for assertions.
- Measure GPU fill per frame; keep animating overlays off the scene's dirty flag; scissor to damage rects.
- Restore every GL or canvas 2D state a helper changes.
- Never call synchronous `readPixels` on an interactive path; never save from a lost or unrestored context.
- Use one transform function per element type for render, overlay and hit-testing; name conversions by target space.
- When adding a state field or a paint type, grep for a sibling field and update every hand-written list.
- One user action is one undo step; route undo through one store function.
- Re-validate captured references after every `await` in yielding saves; never turn a load error into a missing item.
- Gate every exit path (navigation, tab close, update reload) with the same save, and flush on `visibilitychange` and `pagehide`.
- Add a version check to records more than one tab can write; keep the loser as a copy.
- Build public links, copies and exports of CRDT docs from the current value; run CRDT side effects only on local transactions.
- Test packaged libraries from the packed tarball in a fresh strict consumer.

## Rules for CLAUDE.md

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
