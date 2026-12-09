# 08 · TypeScript, JavaScript and Node tooling

> This chapter covers the layer between the TypeScript you write and the JavaScript that runs: the type checker, the Vite dev server, Node's module resolver, bundlers and npm packaging, and the runtime boundaries where types vanish.
>
> An LLM writes plausible TypeScript quickly. Most of the bugs in this chapter were not in that code. They came from:
>
> - stale dev-server state
> - a module loaded twice
> - a type check that never ran
> - a package that resolved differently for a consumer
> - JSON that lost its meaning on the wire
>
> If you know these mechanisms, you can tell "the code is wrong" from "the tool is showing me old code" quickly. That is most of the debugging work here.

## Mental models

### The dev server is a cache, and module identity is a URL
In development, Vite does not bundle. The browser asks for each module by URL. Vite reads the file,
transforms it (TypeScript, JSX) and caches the result in its module graph. The cache is invalidated
by **file-watcher events**, not by browser reloads. Separately, the browser's ES module loader caches
each module **by its full URL**. `/src/store.ts` and `/src/store.ts?t=1796...` are two different
modules with two different copies of any state they hold.

```
disk file --(watch event)--> Vite transform cache --(HTTP)--> browser ESM cache (keyed by URL)
     ^ what you edited            ^ what is served                  ^ what actually runs
```

Each arrow can be stale. HMR swaps one module but leaves old instances alive in modules that
imported it. A write that truncates first can be cached empty. A failed import stays cached. So when
the browser disagrees with the source, ask "which layer is stale?" first: `curl` the served module
and compare it with the file. Restart the server when in doubt. A test result counts only if the
server started after the last source edit.

### Types are erased: three tools, one of which checks
TypeScript types do not exist at runtime. `tsc` checks them. Bun, esbuild, Vite and Node 24's
built-in type stripping only *delete* them and run the rest. So `bun test` can pass while `tsc`
reports twenty errors, and a server can return a shape the types never allowed. Two consequences:

1. "Done" for a TS change means the project's type check passed, not only the tests.
2. Every place data crosses into your program (HTTP response, JSON attribute, `postMessage`, file
   load, database read) needs a runtime decoder. A type annotation on `await res.json()` is a
   promise you made to yourself, not a check.

### How a bare import is resolved
`import x from "pkg"` is resolved relative to **the importing file**, not the current directory.
Node walks up from that file's folder looking in each `node_modules`. `NODE_PATH` does not apply
to ESM. Inside the package, the `exports` map picks a file by **condition** (`node`, `browser`,
`import`, `default`, or custom ones passed with `--conditions`). Bundlers do the same walk, and
they must resolve **every** bare specifier in the code they include, even inside a `try/catch`
around a dynamic `import()` that never runs. Finally, `package.json` `sideEffects` tells a bundler
which files it may drop when nothing uses their exports. A file that only registers something
(custom elements, polyfills, CSS) is dropped if it is not listed.

### TypeScript is structural, inferred and variant
Three behaviours explain most surprising type errors:
- **Inference picks the narrowest type it can see.** `as const` data gives literal types, so
  `TABS.length` is `12`, not `number`, and a signal initialised from it can only hold `12`.
- **Function parameters are contravariant.** A function that accepts only `ClassValue` cannot stand
  in for one that must accept `unknown`. A function returning `Promise<number>` is not a
  `Promise<void>` function (the "void is lenient" rule applies only to plain `() => void`).
- **Narrowing follows the guard you wrote, literally.** `x is T` returning false means "not T". If
  `T` is the whole type, the else branch becomes `never`. A boolean flag does not narrow a union of
  typed arrays; `instanceof` does.

### A reactive graph only sees what it tracks
Signals, memos and effects (Solid, and in a similar way React hooks) recompute when a **tracked**
input changes. A DOM measurement (`getBoundingClientRect`), a module variable or a store read too
shallowly is a snapshot taken once. If "nudge the view and it fixes itself", a dependency is
missing from the graph. Two caches built from one source must list the same inputs, or one goes
stale.

### Copies are implicit whitelists
Every function that builds an object field by field (`clone`, `transform`, serializer, loader,
`duplicate`) is a list of fields that survive. Adding a field to a type does not add it to those
lists, and TypeScript does not complain, because the field is usually optional. The same holds for
JSON: a load/dump round trip keeps the data but not the formatting, and JSON itself has no `Date`,
no `undefined`, no exact decimals and no distinction between `[]` and `null` for a Go nil slice.

## Lessons

### The Vite dev server and stale state

#### A browser test counts only if the dev server started after the last source edit

**Seen in:** paint-app (many sessions, at least 8 failed runs in one session), collab-docs, a lesson
video project with React (across projects, several times)

**What happened:** Known-good tests timed out waiting for selectors (`TimeoutError: waitFor: Timeout
30000ms exceeded ... locator('.brush-lib')`). Debug probes read store values that contradicted the
UI. After reverting a fix to prove a test fails, the test failed for a different reason. After a
file split, HMR logged "Failed to reload /src/links/subpages.tsx" (404). A React pager kept 10 rows
per page after a page-length prop was added.

**What's beneath:** HMR replaces an edited module with a new instance, loaded under a new URL
(`?t=<timestamp>`). Modules that already imported the old instance keep it. Singletons and stores
now exist twice, and the app runs a mix of old and new code. A probe that does
`await import('/src/state/dock-store.ts')` without the timestamp gets yet another instance with its
own state, because ESM caches by URL. React HMR also preserves component state, so `useState(initial)`
keeps the value it read before the new prop existed. A cold server adds a separate problem: the
first page load compiles and pre-bundles dependencies and can exceed a test timeout.

**Fix:** Kill and restart the dev server before a browser run, warm it, then test:
```bash
setsid nohup npx vite --port 5173 < /dev/null > vite.log 2>&1 &
until curl -sf http://127.0.0.1:5173/ >/dev/null; do sleep 0.5; done
```
For A/B checks (revert, prove failure, re-apply), give each variant a fresh server on its own port
and kill it by PID. After renaming or splitting modules, do a full reload instead of trusting HMR.

**Rule:** If an old, known-good test fails after heavy editing, restart the dev server and rerun
before debugging the code.

**Working with the LLM:** Claude learned in-session to "restart first after any store edit". Put
that in CLAUDE.md so it does not have to relearn it each session.

#### Treat the working tree as read-only while a test suite runs against it

**Seen in:** paint-app (several times, including Claude breaking its own rule twice)

**What happened:** During a 30-minute browser suite, the user reported a bug. Claude investigated
read-only and held the fix until the suite finished. Later, Claude wrote *new* files under `src/`
during a run. `test-tile-roundtrip` failed with "Execution context was destroyed, most likely
because of a navigation", and its retry took 68 minutes. Run alone, it passed in 1 minute. Editing
`package.json` mid-suite made Vite restart the whole server.

**What's beneath:** The dev server watches the tree. Any change, including a new file, can trigger
a hot update or a full page reload inside a running test. A test result is evidence only for the
exact tree it ran on. HMR silently mixes trees.

**Fix:** Queue changes until the run ends, or use a separate checkout. If an edit slipped in, say
that results after that point cannot be trusted, stop, and rerun. Bump `package.json` versions last.

**Rule:** While tests run against a working tree, do not create, edit or format files in it.

**Working with the LLM:** The model wants to be helpful immediately. Tell it explicitly that a
running suite freezes the tree, and to answer "investigated, fix planned, applying after the run".

#### "Execution context was destroyed by a navigation" means Vite reloaded the page

**Seen in:** paint-app (several times), browser-tools

**What happened:** The first browser test of Create Outlines failed with that message. In another
project a check of an ffmpeg.wasm engine hung for 30 minutes with no output, then (after a rewrite
with per-step timeouts) showed `The file does not exist at node_modules/.vite/deps/worker.js?worker_file&type=module … Try adding it to optimizeDeps.exclude`.

**What's beneath:** At startup Vite pre-bundles the dependencies it finds by scanning your imports
into `node_modules/.vite/deps`. A package reached only through a dynamic `import()` inside a lazy
chunk is discovered late. Vite then re-optimises and forces a full page reload, which kills a live
Playwright session. The opposite problem hits libraries that start a Web Worker from a file next to
their own entry: pre-bundling moves the entry into `.vite/deps` but does not copy the worker file.

**Fix:**
```ts
// vite.config.ts
optimizeDeps: {
  include: ['fontkit'],                       // only reached via dynamic import: pre-bundle at start
  exclude: ['@ffmpeg/ffmpeg', '@ffmpeg/util'], // spawns a worker relative to its own URL
},
```
Write a comment next to each entry explaining why.

**Rule:** List lazily imported dependencies in `optimizeDeps.include`; exclude libraries that load
workers or wasm relative to their own URL. When a check hangs silently, rewrite it with explicit
timeouts and a log line per step.

#### A cached failure outlives its cause: restart before debugging further

**Seen in:** crm-saas

**What happened:** "Web is not loading". Server functions returned 503 with
`Error: transport invoke timed out after 60000ms ... "fetchModule" ... /node_modules/lucide-solid/dist/source/icons/...`.
After the machine's load dropped, the same 503 still came back in 0.004 s.

**What's beneath:** In dev, every module is transformed and fetched on demand, one request at a
time (for SSR through Vite's `vite:invoke` `fetchModule` transport). `import { X } from "lucide-solid"`
loads the barrel file, which re-exports about 1,700 icon modules. The first evaluation of a server
function therefore needed about 1,700 fetches. With a load average near 50 on 12 cores from
unrelated jobs, one fetch took longer than 60 s and the transport timed out. Vite's module graph
cached the failed import, so the error persisted. Production bundlers tree-shake barrels, so this
hurts only in dev and SSR.

**Fix:** Restart the dev server. Then rewrite barrel imports to per-icon deep imports
(`import X from "lucide-solid/icons/x"`, 262 imports in 43 files) with a codemod whose
name-to-file map was generated from the installed package (aliases such as `AlertTriangle` ->
`triangle-alert`). Compare the `tsc --noEmit` error list before and after.

**Rule:** In Vite dev and SSR, import big icon sets and utility libraries per file, not from the
barrel; an error that persists after its trigger is gone is a cached failure.

**Working with the LLM:** Claude diagnosed in layers (ports, IPv6, curl status, load average, error
body) and built the alias map from the installed package, not from memory. Memory would have
produced wrong icon names.

#### A blank page with "Expected a JavaScript module script but the server responded with text/html" is a compile error

**Seen in:** crm-saas, a client project

**What happened:** After a small edit the board stopped rendering. The console said
`Failed to load module script: Expected a JavaScript-or-Wasm module script but the server responded with a MIME type of "text/html"`.
In another project the console said `ReferenceError: React is not defined` in a Solid app.

**What's beneath:** When Vite fails to transform a module (here a duplicate import), it answers that
module's URL with an HTML error page. The browser's strict MIME check for module scripts rejects
it, and nothing below that module in the import graph runs. The page itself returns 200. In the
second case, a stray `frontend/.vite/` cache and a running server with stale transform state made
esbuild fall back to its default React JSX transform, so `curl /src/main.tsx` showed
`React.createElement(...)` even though the config used the Solid plugin.

**Fix:** In a headless script, listen to `response` events and filter script requests whose
content type contains `html` (skip `304` responses, which carry no content type). `curl` that URL
to read the error. For the JSX case, check the running server's cwd (`readlink /proc/<pid>/cwd`),
kill it by PID, `rm -rf .vite dist`, restart.

**Rule:** When the browser disagrees with the source, `curl` what the dev server serves before you
edit any config.

#### Write files atomically under a watching dev server

**Seen in:** collab-notes (several times: Python edits, Prettier runs)

**What happened:** After a Python script edited `RowSheet.tsx`, the app showed a blank body:
`SyntaxError: The requested module '/src/database/RowSheet.tsx?t=1796663221286' does not provide an export named 'RowSheet'`.
A full reload did not help, and the `?t=` timestamp never changed.

**What's beneath:** `open(p, 'w').write(s)` truncates the file and then writes. The watcher fires on
the truncate. Vite reads an empty file, transforms it, and caches the result. No later event
invalidates it, and a browser reload only asks for the cached transform again. `prettier --write`
can race the same way.

**Fix:** `touch` the file to send a fresh change event, then confirm what is served:
`curl -s http://localhost:5173/src/database/RowSheet.tsx | grep -c RowSheet`. Better: write to a
temporary file and `os.replace()` it, which is an atomic rename.

**Rule:** After scripted edits or a formatter run under a dev server, touch the files and curl the
served module before testing.

**Working with the LLM:** Claude first blamed HMR and reloaded. The unchanged timestamp was the clue
that the cache, not the code, was stale.

#### Compare the served asset with the file when styles vanish

**Seen in:** code-agent

**What happened:** After renaming `cloud-*` CSS classes, a panel lost its border and grid.

**What's beneath:** The running Vite still served the old `app.css` (`curl /src/app.css` showed
`cloud-detail`). This is the same stale-cache family as above, for CSS.

**Fix:** Check computed styles in the page, curl the served CSS, diff with disk, restart only that
service. After a bulk rename, re-check every page that used the old names.

**Rule:** Diff served asset against source before touching code that "should" work.

#### Do not share `node_modules` between Vite apps

**Seen in:** course-videos (video tutorial states)

**What happened:** Each tutorial state symlinked `node_modules -> ../../app/node_modules`. The
browser then logged `504 (Outdated Optimize Dep)` many times.

**What's beneath:** Vite stores pre-bundled dependencies in `node_modules/.vite`, keyed by a hash of
the lockfile and config. Several projects sharing one `node_modules` overwrite each other's cache.
The browser asks for a bundle whose hash is stale, and Vite answers 504.

**Fix:** Give each project a real `npm install`. To save disk, use pnpm, whose content-addressed
store still gives each project its own `node_modules`.

**Rule:** One `node_modules` per Vite project.

#### Start detached dev servers with no stdin and stop them by process group

**Seen in:** nl-to-sql, paint-app, a client project

**What happened:** The dev server silently died. Its log ended in `Error: read EIO … syscall: 'read'`
from a readline `Interface`.

**What's beneath:** Vite reads keyboard shortcuts from stdin. When the controlling terminal goes
away, the read fails, the error is unhandled, and the process exits. `npm run dev` also spawns
children, so killing the npm PID can leave Vite running.

**Fix:** `exec npm run dev < /dev/null` (or `setsid nohup ... < /dev/null &`). Record the process
group id and stop with `kill -- -PGID`. Note that `ps -g` selects by session, not process group;
use `ps -eo pid,pgid,args | awk '$2==PGID'`.

**Rule:** Background dev servers get `< /dev/null` and are killed by process group.

#### "curl works but Node fetch hangs": check what `localhost` resolves to

**Seen in:** crm-saas

**What happened:** `curl http://localhost:3000` returned 200, but a Node crawler's
`fetch('http://localhost:3000')` timed out. `ss -ltnp` showed only `127.0.0.1:3000`.

**What's beneath:** `localhost` can resolve to both `::1` and `127.0.0.1`. Since Node 17, Node
uses the OS resolver order and may try `::1` first. curl uses "happy eyeballs" and falls back
quickly. A server that listens only on IPv4 loopback is reachable from one client and not the other.

**Fix:** Use `127.0.0.1` in scripts, or bind the server to both families (`--host`, `host: true`).
Check with `getent ahosts localhost` and `ss -ltn`.

**Rule:** When one client connects and another does not, compare the listening address with the
resolved address before debugging app code.

#### Keep API and UI path prefixes disjoint in the dev proxy

**Seen in:** code-agent

**What happened:** Navigating to `/health` in the app gave a 404 instead of the Health page.

**What's beneath:** The Vite proxy key `"/health"` is a prefix match, so the browser's page
navigation went to the API, which only has `/health/live` and `/health/ready`.

**Fix:** Proxy `"/health/"` and `"/v1/"` with trailing slashes, and rename the UI route to `/status`.

**Rule:** Put all API paths under one prefix (`/api/`, `/v1/`) and include the trailing slash in
proxy keys.

#### Preview and deploy builds carry a base path: match the config to the build

**Seen in:** zen-ui (several times, all four bindings)

**What happened:** `vite preview` returned `net::ERR_HTTP_RESPONSE_CODE_FAILURE` for a demo route.
After `deploy.sh --publish`, local previews and visual checks showed blank pages.

**What's beneath:** The package has two builds. Plain `vite preview` serves the library `dist`, not
the demo in `dist-demo` (configured by `vite.config.demo.ts`, base `/builder/`). The deploy script
rebuilds demos with the GitHub Pages base `/zen-ui/...` and leaves them in place, so asset URLs no
longer match the local server.

**Fix:** `npx vite preview --config vite.config.demo.ts --port 4392 --strictPort`. After a deploy,
rebuild every demo and confirm with `grep -o 'src="[^"]*"' packages/*/dist-demo/index.html`. Open
the screenshot: "no runtime errors" can still be a blank page.

**Rule:** After any deploy, rebuild local artefacts before browser checks, and reuse the preview
command that worked for a sibling package.

#### A page served at two URLs needs root-relative asset paths

**Seen in:** paint-app

**What happened:** In-app manual screenshots at `/app/#/docs` showed only alt text. The prerendered
`/docs/` page was fine.

**What's beneath:** `./docs/x.png` resolves against the page URL. From `/app/` it became
`/app/docs/x.png`, which the SPA answered with its HTML shell and status 200. Checking the status
code proves nothing for an SPA.

**Fix:** Build URLs from the site root (`/docs/x.png`). Verify with
`curl -s -o /dev/null -w "%{content_type}"` that each returns `image/png`.

**Rule:** Test assets by content type, not by status code.

### The TypeScript type checker

#### Run the project's type check, not only the test runner

**Seen in:** collab-notes, paint-app, course-videos, zen-ui (across projects)

**What happened:** A new Markdown converter passed `bun test` but failed `bun run check` with about
20 errors: `TS2532 Object is possibly 'undefined'`, `TS2722 Cannot invoke an object which is possibly 'undefined'`
for `CLOSE[m.type.name](m)`. In other sessions a sed or Python edit silently dropped a neighbouring
entry and only `tsc` noticed.

**What's beneath:** Bun, esbuild and Vite strip types without checking them. With
`noUncheckedIndexedAccess`, every `arr[i]` and `record[key]` has type `T | undefined`, which the
stripper does not care about.

**Fix:** `(counters[indent] ?? 0) + 1`, `CLOSE[name]?.(m) ?? ""`, and `!` only where a loop bound
proves the index. In tests, a helper such as `const n = (name: string) => schema.nodes[name]!;`.
Run `tsc --noEmit` after each small batch of edits.

**Rule:** A TypeScript change is done when `tsc --noEmit` (or the project's `check` script) passes.

#### Type lookup tables by the union, so a new member is a compile error

**Seen in:** paint-app (status bar labels, dock panels), vector-editor (locale dictionaries)

**What happened:** The status bar showed raw ids such as `vselect` because
`TOOL_LABELS: Record<string, string>` fell back silently. Adding a dockable panel needed entries in
five places.

**What's beneath:** `Record<string, V>` accepts any key and promises every key exists. `Record<Tool, V>`
where `Tool` is a union requires one entry per member. Add a member, and `tsc` lists every map that
lacks it (`TS7053`, `TS2741`). Typing each locale file as the full `Dictionary` does the same for
translations.

**Fix:** `const TOOL_LABELS: Record<Tool, string> = { ... }`. To add a new kind of thing, find the
commit that added the last one (`git log -S"'properties'" -- dock-store.ts`), copy its file list,
then let `tsc` tell you what is still missing.

**Rule:** Maps keyed by a closed set use `Record<Union, V>`; the compiler becomes the checklist.

#### A type guard `x is T` on the full type turns the else branch into `never`

**Seen in:** paint-app

**What happened:** `isPlainStroke(s): s is PathStrokeStyle` caused
`Property 'brushId' does not exist on type 'never'` in the other branch.

**What's beneath:** A predicate tells the compiler "false means not T". When `T` is the declared
type itself, "not T" is impossible, so the else branch is `never`. The guard tested a field's value,
which is a boolean question, not a type question.

**Fix:** Return `boolean`, or model the variants as a discriminated union and guard on the variant.

**Rule:** Use `x is T` only when `T` is a strict subtype of `x`'s type.

#### Initialising generic state from `as const` data fixes the type to a literal

**Seen in:** crm-saas

**What happened:** `setFitCount(n)` failed:
`Argument of type 'number' is not assignable to parameter of type '12 | ((prev: 12) => 12)'`.

**What's beneath:** `TABS` was declared `as const`, a readonly tuple, so `TABS.length` has type `12`.
`createSignal<T>(value: T)` inferred `T = 12`.

**Fix:** `createSignal<number>(TABS.length)`.

**Rule:** Annotate the type parameter of `createSignal`, `useState` or `ref` when the initial value
is a constant and the state will change.

#### Variance explains "not assignable" errors on function types

**Seen in:** paint-app, zen-ui (twice)

**What happened:** (1) `Type '(meta, data, opts?) => Promise<number>' is not assignable to type '(meta, data) => Promise<void>'`
after a function started returning a revision number. (2) `TS2345: Argument of type '(...inputs: ClassValue[]) => string' is not assignable to parameter of type '(...c: unknown[]) => string'`.

**What's beneath:** (1) TypeScript lets a function with any return type stand in for `() => void`,
but `Promise<void>` is an ordinary generic type and `Promise<number>` does not match it.
(2) Parameters are checked contravariantly. The slot promises callers they may pass any `unknown`;
`cn` accepts only `ClassValue`, so it cannot fill that slot.

**Fix:** Type injected dependencies as `Promise<unknown>` when the result is ignored. Do not pass a
module-level helper like `cn` as a parameter at all: import it where it is used.

**Rule:** Fix type mismatches at the interface, not with casts; "I ignore the result" is
`Promise<unknown>`.

#### Narrow unions of typed arrays with `instanceof`, and declare reassigned buffers as plain `Uint8Array`

**Seen in:** paint-app, vector-editor

**What happened:** `Argument of type 'Uint8Array | Float32Array' is not assignable to parameter of type 'Float32Array'`.
In another file: `Type 'Uint8Array<ArrayBufferLike>' is not assignable to type 'Uint8Array<ArrayBuffer>'`.

**What's beneath:** A separate boolean (`!mask`) says nothing to the compiler about `px`. Only a
check on `px` itself (`instanceof`) narrows it. Since TypeScript 5.7, typed arrays are generic over
their buffer. `let x = new Uint8Array(arrayBuffer)` infers the narrow `Uint8Array<ArrayBuffer>`, and
a later value that might be backed by a `SharedArrayBuffer` does not fit.

**Fix:** `px instanceof Float32Array ? ... : ...`. `let docBytes: Uint8Array = new Uint8Array(bytes);`
(plain `Uint8Array` defaults to `ArrayBufferLike`).

**Rule:** Narrow by testing the variable itself; annotate reassigned byte buffers with the wide type.

#### Star re-exports of the same name are an error (TS2308)

**Seen in:** anim-engine (course-videos)

**What happened:** `Module './cosmic' has already exported a member named 'shade'.`

**What's beneath:** Two `export * from` lines in one index both provide `shade`. TypeScript refuses
to pick one.

**Fix:** `export { shade as cosmicShade, parseRgb } from './cosmic-utils'`.

**Rule:** Prefix kit-specific helpers or export them by name; grep the public exports before adding
a generic name.

#### Polymorphic components lose ref and event types

**Seen in:** zen-ui

**What happened:** `<Dynamic component={href ? "a" : "button"}>` produced TS2322 on the ref and
TS7006 (implicit any) on handler parameters.

**What's beneath:** The props become a union of the anchor's and the button's props. No single
variable type fits the ref union, and handler parameters lose their contextual type.

**Fix:** `ref={(el: HTMLElement) => (main = el)}` and explicit `(e: PointerEvent)` parameters. Also
`draggable={href ? false : undefined}` so the native link drag does not fight the component's own.

**Rule:** With polymorphic elements, use callback refs and annotate event parameters.

#### Check the library's `.d.ts` before calling an API you "remember"

**Seen in:** a client project using zen-ui toast; SolidJS 2 course (course-videos)

**What happened:** Claude wrote `toast.warning(...)`. The typings had only `success`, `error`,
`promise` and plain `toast()`. In a Solid 2 project, `tsc` reported
`Module '"solid-js"' has no exported member 'JSX'`, `aria-pressed` rejected a boolean, and a keyed
`<For>` index compared as always false.

**What's beneath:** A model's memory blends similar libraries (react-hot-toast, sonner) and older
major versions. Solid 2.0 (released 17 Nov 2026) moved the DOM layer and the `JSX` type to
`@solidjs/web`, writes attributes exactly as given (so enumerated ARIA needs `"true"`/`"false"`),
passes the keyed `For` index as an accessor `i()`, and replaced `createResource`, `Suspense`,
`ErrorBoundary`, `onMount` and `Index` with async `createMemo`, `Loading`, `Errored`, `onSettled` and
`For keyed={false}`. A bound `value={x}` on an input is re-applied when `x` changes and wipes typing;
edit forms should use `defaultValue`/`defaultChecked`/`defaultSelected`. An effect tracking a store
must read it deeply (`deep(store)`) or it never reruns.

**Fix:** `grep` the package's `.d.ts`. For Solid 2, the shipped `node_modules/solid-js/CHEATSHEET.md`
was the most reliable reference. Run every snippet before teaching it.

**Rule:** For any API not already used in the repo, read its installed typings first; after a major
release, trust the shipped docs over training data.

**Working with the LLM:** This is where model memory is most often wrong. Tell the agent to cite the
`.d.ts` line it relied on.

### Runtime boundaries: where types disappear

#### Decode every API response into a typed value or a named error

**Seen in:** nl-to-sql, code-agent, a client project (across projects)

**What happened:** Without decoding, a renamed backend field shows up as a blank cell or `NaN`
far from its cause. With the server killed, a console showed an odd generic error because the Vite
proxy answered 502.

**What's beneath:** Types are erased, so `res.json() as Report` checks nothing. A reverse proxy that
cannot reach the upstream returns 502 (bad gateway) or 504 (timeout). Those bodies come from the
proxy, not your API, and will not match its error schema.

**Fix:** One client function per endpoint that decodes the body and throws
`DecodeError(path, reason)` on mismatch; the UI shows its error state. Check `status === 502 || 504`
first and report "API unavailable". With zod, use `.strict()` schemas with bounded lengths. To prove
the decoders catch drift, run mutation tests (all 6 mutants were caught in nl-to-sql).

**Rule:** The frontend trusts the backend no more than the backend trusts user input: decode at the
boundary, and test the "server down" path.

#### Trace every consumer before changing a response shape

**Seen in:** erp-port, a client project with a Go backend

**What happened:** (1) A report wanted to send `columns` beside `data`, but the frontend's
`request()` helper returns only `json.data`, so the field would never arrive. (2) A Go handler
built `var out []Hold`; with no rows it marshalled as `null`, and the client's strict `listOf(...)`
decoder failed with `ApiError: unexpected response ... (kind malformed, status 200)`.

**What's beneath:** An envelope helper is an implicit filter. In Go, a nil slice encodes as JSON
`null` and an empty slice as `[]`. The project already had a `collect[T]` helper that started with
`[]T{}`; the new code wrote its own loop.

**Fix:** Put dynamic columns inside `data` or in report metadata. Start every Go list field as
`[]T{}`, or reuse the existing helper.

**Rule:** Before adding a field to a response, read the client helper and every parser that reads
it; empty lists are `[]`, never `null`.

#### JSON numbers are floats: keep decimals that matter as integers or strings

**Seen in:** a client safety app (Go + TypeScript), erp-port (Go port of ERPNext fixtures)

**What happened:** Gas-test limits such as O2 19.50% had to compare exactly. In a separate port,
tax descriptions are built from the rate as written ("VAT 7.5%").

**What's beneath:** Binary floats cannot represent most decimals exactly (`0.1 + 0.2 !== 0.3`), and
every JSON number becomes a float in JavaScript. Go's `encoding/json` also decodes numbers to
`float64` by default, and printing it back can change the text (`7.50` -> `7.5`, `1e+06`).

**Fix:** Store hundredths as integers (`1950`), send `"19.50"` as a string, reject a number on the
wire, and parse with a regex that allows at most 2 decimals. In Go, when the text matters:
`dec := json.NewDecoder(r); dec.UseNumber()` and keep `json.Number`.

**Rule:** Money and safety limits use integer minor units in code and decimal strings on the wire.

#### Decide which layer serializes JSON, or it is encoded twice

**Seen in:** obs-saas, site-rebuild (across projects)

**What happened:** An observability backend stored events and the app's ORM reads looked fine, but
`envelope->'data'->>'level'` returned NULL. `select jsonb_typeof(envelope)` returned `string` for all
128 rows.

**What's beneath:** drizzle-orm 0.30's `jsonb` column calls `JSON.stringify` on write. The
postgres-js driver also serializes json/jsonb parameters, so it stringified the string again.
Postgres stored a jsonb *string scalar* containing JSON text. Drizzle's read path parses strings
back, which hid the bug from everything that went through the ORM.

**Fix:** Configure postgres-js to pass drizzle's strings through unchanged for json/jsonb. Repair
rows with a rerunnable migration:
```sql
UPDATE events_raw SET envelope = (envelope #>> '{}')::jsonb
WHERE jsonb_typeof(envelope) = 'string';
```
Before changing the write path, grep for readers that may depend on the string form.

**Rule:** After adding a jsonb column, check `jsonb_typeof(col)` on a fresh row; an ORM round trip
is not proof, because it can undo its own bug.

#### JSON has no `Date`: revive dates on every path that feeds data in

**Seen in:** zen-ui (web components, twice)

**What happened:** After porting calendars to custom elements, the page crashed with
`TypeError: t.end.getTime is not a function` inside `update()` after the first change.

**What's beneath:** HTML attributes are strings, and JSON encodes dates as ISO strings. The
element's `factory` revived them on first build, but the `update()` path (property or attribute
changes after mount) passed raw strings to the vanilla component. Sibling elements already revived
in both paths and documented why.

**Fix:** One revive function used by both `factory` and `update`. Test "set the property, then
change it again", not only the first render. Prefer setting object data as a property
(`el.rows = [...]`) over a JSON attribute.

**Rule:** Every lifecycle path into a component goes through the same normaliser; read the sibling
wrapper before writing a new one.

#### Never `eval` user expressions: write a small recursive-descent parser

**Seen in:** vector-draw -> paint-app (numeric fields), collab-notes (formula fields) (across projects)

**What happened:** Number fields accept `200-50%`, `*2`, `(4+1)*8`. Database formula fields compute
values from other fields and sync to every collaborator.

**What's beneath:** `eval` or `new Function` would run any text as code, and for synced formulas,
any peer's text on everyone's machine. A grammar can only produce what it describes:
```
expr   := term (('+'|'-') term)*
term   := factor (('*'|'/') factor)*
factor := ('+'|'-') factor | '(' expr ')' '%'? | number '%'?
```
A parser you own also gives clear errors ("The formula ends too early") and a typed result.

**Fix:** A separate module (`formula.ts` with `compileFormula`, `formulaError`), unit-tested before
any UI. Compile once per field and cache the evaluator.

**Rule:** User-typed or synced expressions go through a closed grammar, never `eval`.

#### Escape values interpolated into CSS selectors

**Seen in:** paint-app

**What happened:** `'link[data-hp-font=""UbuntuVar""]' is not a valid selector`. Adding any Google
Fonts stylesheet had failed for about 230 versions without a report.

**What's beneath:** The family name was stored with quotes and pasted straight into the selector.

**Fix:** ``document.querySelector(`link[data-hp-font="${CSS.escape(f.family)}"]`)``

**Rule:** Always `CSS.escape` values in selectors; features that can fail silently need a test that
runs them.

#### Keys with dots need bracket access

**Seen in:** course-videos

**What happened:** `SAMP.samples_T0.9` for the key `"samples_T0.9"` was a syntax error.

**What's beneath:** A dot ends an identifier, so the parser reads `samples_T0` and then `.9`.

**Fix:** `SAMP['samples_T0.9']`, or avoid dots in keys you access from code.

**Rule:** Use bracket access for any key that is not a valid identifier.

#### A webview is a separate, untrusted browser app

**Seen in:** code-agent (VS Code extension), vector-editor (VS Code custom editor)

**What happened:** `tsc` reported `Cannot find name 'document' ... include 'dom'` for webview code.
Embedding the Vector-draw web build as a VS Code custom editor needed changes to routing, storage,
downloads, shortcuts, theme and CSP.

**What's beneath:** The extension host is Node (no DOM types); the webview is a browser. One
tsconfig cannot type both. The webview is served from `vscode-webview://...`, cannot download
files, has no backend, and VS Code owns the document lifecycle (dirty state, save, revert, backup).
It also renders model or user content, so it must treat it as untrusted.

**Fix:** Two tsconfigs (webview: `lib: [es2023, dom, dom.iterable]`), shared *types only*, strict
validation of every message in both directions, rendering with `createElement` and `textContent`
(no `innerHTML`), CSP with nonce scripts. For the custom editor: one bridge module that exchanges
"load bytes", "edited", "get bytes for save", theme and "save this export" through `postMessage`.
Grep for `new Function`/`eval` before writing the CSP (`'unsafe-eval'` was needed), and grep
`params.get(` to avoid collisions with VS Code's own query parameters.

**Rule:** Before embedding a web app in a host, list every host assumption (URL, storage,
downloads, keys, theme, eval under CSP) and route each through one adapter.

#### Wrap a host platform's SDK in one adapter and test with a mock host

**Seen in:** game-demo-3d (YouTube Playables)

**What happened:** Checked against the current certification pages, a Three.js game had 7
blockers: no `ytgame` SDK calls, pause via `visibilitychange`, best score in `localStorage`, an
in-game mute button, `preventDefault()` on Esc, absolute asset paths, broken extreme aspect ratios.

**What's beneath:** The host runs the game in an iframe and owns pause, audio and saving. It shows
a spinner until `firstFrameReady()` and `gameReady()`. Pausing must stop the `requestAnimationFrame`
loop, not only game logic.

**Fix:** `src/platform.ts` holds every SDK call and does nothing when `window.ytgame` is missing.
Call order: `firstFrameReady` -> `loadData` -> `gameReady`. `base: './'` in Vite. In Playwright,
`page.context().addInitScript(() => { window.ytgame = /* mock that logs calls */ })` runs before
page scripts; then check the call log, frozen frames on pause, saved JSON and screenshots at four
aspect ratios.

**Rule:** Read the platform's current rules first, wrap its API in one adapter, verify the call
sequence with a mock.

**Working with the LLM:** Claude read the live requirements through a fetch agent instead of
memory, and stated what it had not tested with the real SDK.

### Module resolution, packaging and bundles

#### Scratch scripts outside the project cannot import its packages

**Seen in:** erp-port, zen-ui (several times)

**What happened:** `Error [ERR_MODULE_NOT_FOUND]: Cannot find package 'playwright-core' imported from .../scratchpad/shots/snap.mjs`.
A Vite config in a scratch folder failed with `handleInvalidResolvedId` and then
`Cannot find module .../out.js.map` because the build died before writing output.

**What's beneath:** Bare specifiers resolve from the importing file's directory upward. A scratch
folder has no `node_modules`, and `NODE_PATH` does not apply to ESM. Vite configs resolve plugins
the same way, from the config's location.

**Fix:** Put probes inside the repo in a gitignored folder (`mktemp -d .zen-size-probe-XXXX`), or
import by absolute path (`import { chromium } from "/abs/frontend/node_modules/playwright-core/index.mjs"`).
Check the build's exit code before reading its outputs.

**Rule:** Scripts that use project dependencies live under the project; delete them afterwards.

#### Export conditions decide which build of a package you get

**Seen in:** crm-saas, zen-ui SSR (several times)

**What happened:** A Node helper script that imported `lucide-solid` crashed:
`Error: Client-only API called on the server side` from `solid-js/web/dist/server.js`.

**What's beneath:** `solid-js` ships several builds selected by `package.json` `exports`
conditions. Plain Node matches the `node` condition, which is Solid's SSR build, where DOM APIs
throw. The icon module touches the DOM at load. zen-ui needed the same mechanism in reverse: a
`"node"` condition pointing at an `ssr: true` build so server rendering works.

**Fix:** `node --conditions=browser script.mjs`.

**Rule:** For isomorphic UI libraries, choose the export condition that matches the environment
you simulate.

#### Declare lazily imported packages as optional peers, and test the packed tarball in a clean app

**Seen in:** zen-ui (jodit, katex, leaflet: same defect several times), nl-to-sql (consumer side)

**What happened:** A consumer's `vite build` failed: `Rollup failed to resolve import 'jodit'` (and
later `Rolldown failed to resolve import "leaflet"`) from inside zen-ui's `dist`. A CRM had a
`build.rollupOptions.external: ["jodit","katex"]` workaround "even though it never uses RichText".
Marking it external fixed the build but the dev server still returned 500. An alias to
`/src/not-installed.ts` then crashed esbuild with `Cannot read file: /src/not-installed.ts`.

**What's beneath:** zen-ui does `await import("leaflet")` inside a `try/catch`, only in its Map
component. The root module re-exports every component, so importing only `PlanningCalendar` still
includes that code. A bundler must resolve every bare specifier in included code, even code that
never runs. Vite and Rollup tolerate a missing package only if the library declares it in
`peerDependencies` with `peerDependenciesMeta: { leaflet: { optional: true } }`. The monorepo never
saw the bug because every optional package was installed there. esbuild treats an alias target as
a filesystem path, not a project-root path.

**Fix (library):** declare the optional peer, and add a guard that scans `dist/*.js` for
`import("<bare>")` and fails on any undeclared package. Prove it with the exact tarball in an empty
Vite app with none of the optional packages installed.
**Fix (consumer, until the library is fixed):** a stub module that throws, aliased by absolute path:
```ts
alias: { jodit: fileURLToPath(new URL("./src/not-installed.ts", import.meta.url)) }
```
Check both `vite build` and the dev server in a browser.

**Rule:** Every bare import in a library's `dist` is a dependency or a declared (optional) peer;
test libraries from the packed tarball, never only from inside the workspace.

**Working with the LLM:** Claude turned a workaround comment in a consumer into a clean-room repro
instead of copying the workaround. Encourage that: ask "why does this workaround exist?".

#### A file that registers something on import must be listed in `sideEffects`

**Seen in:** zen-ui

**What happened:** `import "@algorisys/zen-ui-web-components"` bundled to 540 bytes and defined 0
of 5 `<zen-*>` tags.

**What's beneath:** Custom elements register with `customElements.define` at import time. That is
a side effect. `sideEffects` listed `./dist/elements/**`, but the entry `dist/index.js` that imports
them matched no pattern, so bundlers treated the whole package as removable and dropped the bare
import. The in-repo demo consumed source, so it never showed the bug.

**Fix:** Add `"./dist/index.js"` (and the source entry) to `sideEffects`. Test the built package
from a clean consumer bundle.

**Rule:** Packages whose modules self-register (elements, polyfills, CSS) declare those files in
`sideEffects`.

#### Tree-shaking needs pure top-level code

**Seen in:** zen-ui (Angular package)

**What happened:** A consumer app with one Button pulled in other components' code.

**What's beneath:** The Angular Package Format ships one module per entry point, so `sideEffects`
cannot drop anything inside it. A top-level `var x = cva(...)` is a call, and a minifier must keep
calls it cannot prove pure. esbuild had renamed `cva` to `cva2`, so a regex that added pure marks
caught only 5 of 8. `[...].join(" ")` inside variant tables is another call that must be kept. In
the same build, esbuild escaped non-ASCII by default, so `ɵɵngDeclareComponent` became
`ɵɵngDeclareComponent` and an assertion reported "0/3 partial declarations kept".

**Fix:** Add `/*#__PURE__*/` with a regex that allows a numeric suffix (`(?:cva|cn)\d*\(`), declare
`pure: ["cva", "cn"]`, replace `.join(" ")` with plain arrays, and prove the refactor by snapshotting
all 3,838 variant combinations (byte-identical). Use esbuild `charset: 'utf8'`. Post-build scripts
assert their invariants ("0 core imports left, N/N declarations kept").

**Rule:** Top-level initialisers in a library are pure or marked pure; bundlers may rename
identifiers and rewrite their bytes, so match loosely and assert results.

#### Measure bundle size by bytes per source, and distrust tiny numbers

**Seen in:** zen-ui (several cases), vector-editor

**What happened:** (1) A web-components size check "passed" at 47 bytes. (2) An EventCalendar case
measured 71,867 B gzip, far more than expected. (3) vector-editor's cold-load budget (eager JS under 900 kB
gzip) failed at 925 kB.

**What's beneath:** (1) The probe's import was dropped by tree-shaking, so it measured an empty
module. (2) Importing from the package root pulled in large shared chunks. (3) Anything statically
imported from the startup graph lands in the eager chunk. Culprits: a mode-only UI, `opentype.js`
reached through a static import in the store, and a 140 kB release history pulled in because the
status bar imported a dialog module just to read `hasUnseenWhatsNew`. A source map lists a module
even when only a few bytes of it survive, so a module list is not a size attribution.

**Fix:** Start with an impossible budget, measure, look inside (esbuild metafile, or sum bytes per
source with `source-map-js` after `vite build --sourcemap`), then set the ceiling with about 5%
headroom and a comment: `// Measured 2026-11-30 (solid 13.9.0): 71,867 B gzip`. Use `lazy()` for
mode-only UI, dynamic `import()` inside already-async functions, and split small state ("is it
open, is there something new") from heavy content. Add a negative control: plant a probe and confirm
the check fails naming it.

**Rule:** A suspiciously small or zero measurement is a harness bug; Rollup can only split at
dynamic import boundaries.

**Working with the LLM:** Claude said "47 bytes means the import was dropped, so this pass measures
nothing" instead of reporting green. Reward that behaviour.

#### Peak build memory is the whole process tree, not the V8 heap

**Seen in:** vector-editor

**What happened:** The build ran with `--max-old-space-size=1536`; CLAUDE.md said the peak was
"~1.65 GB" but nobody had measured it. A host OOM had killed builds without logs, and a later
unrelated failure was misdiagnosed as OOM.

**What's beneath:** `--max-old-space-size` caps only the JS heap. RSS also includes native memory,
code and buffers, so the Vite process alone reached about 1,780 MB. The OOM killer sees the sum of
npm -> node -> vite -> workers (measured 2,013 to 2,084 MB). `/usr/bin/time` reports only the
largest single child.

**Fix:** A script samples `VmRSS` from `/proc/<pid>/status` for every descendant, prints the peak,
and fails over a budget (measured + about 15%). It prints two different messages: "over budget"
versus "the build failed well under budget, so memory is NOT the cause". Keep it out of
`npm run build` so deploys do not depend on it.

**Rule:** Capacity numbers in docs come from a script that re-measures them; record ranges and
widen them honestly.

#### A build-time `define` global is undefined in unit tests

**Seen in:** paint-app

**What happened:** A module reading `__APP_VERSION__` threw `ReferenceError` under `bun test`.

**What's beneath:** Vite's `define` is a text replacement done only in Vite builds.

**Fix:** `typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : 'dev'`.

**Rule:** `typeof`-guard every build-time global so the module can be imported by tests.

#### Derive versions and install lines from `package.json` at build time

**Seen in:** zen-ui (landing page)

**What happened:** The landing page had hand-written versions, and every card still said "Not on a
public registry" after the packages were published.

**Fix:** The landing `vite.config.ts` bakes a `__ZEN_VERSIONS__` map read from each package's
`package.json`. Install lines became `npm i @algorisys/zen-ui-<binding>`. A missing utility class
(`ml-1.5`) had no effect, so a text separator ` · v...` replaced it.

**Rule:** When a state changes (published, renamed), grep docs and landing pages for claims that
depended on the old state; derive volatile values from the manifest.

#### Verify deploys where the artefact really is

**Seen in:** paint-app (twice), vector-editor (several times), zen-ui

**What happened:** A "is it live yet?" watcher grepped `/app/assets/app-*.js` and silently polled
for 13 minutes. In vector-editor, a build succeeded even though a publish filter had stripped runtime data
(`articles/` once, then fonts). After a minified release, `grep -rl "inRange" dist` found nothing in
any tarball.

**What's beneath:** The page at `/app/` loads its bundle from `/assets/`. With code splitting,
feature strings live in lazy chunks, not the entry. A build verifies compile-time imports, not
URLs fetched at runtime. Minifiers rename files (`index78.js`) and local identifiers; string
literals and event names survive.

**Fix:** `curl -s .../app/ | grep -oE 'assets/[^"]+\.js'`, fetch the entry, then the chunk with the
feature. For runtime assets, `curl -w "%{http_code} %{size_download} %{content_type}"` each file on
the mirror and the live host. In minified output, grep a user-facing string (`numberField.decrement`)
to find the chunk, then grep the new logic there.

**Rule:** Test a watcher's pattern once against the live site before polling; when a verification
grep finds nothing, suspect the grep first, then the artefact.

**Working with the LLM:** Claude corrected the wrong path in CLAUDE.md after the user asked. Make
the real asset paths part of the ship instructions.

### Data shape, state and reactivity

#### A new field is silently dropped by every field-by-field copy

**Seen in:** paint-app (several times: `id`, `paths`, `vectorTree`, `fillRule`)

**What happened:** After shapes gained a stable `id` for text-on-path links, moving the circle moved
the text by (0, 0), scaling did nothing, and reopening lost the link. Later, autosave kept groups and
clipping masks but exported `.paint-app` files lost them.

**What's beneath:** `clonePathSpec` and `affinePathSpec` rebuilt specs field by field, and every
store copy, undo snapshot and transform passed through them. The file writer
`serializeLayersForFile` listed `paths` but not `vectorTree`. Each copier is an implicit whitelist.
The opposite rule also applies: duplicates and geometry results must *not* keep the id.

**Fix:** Grep every function that constructs the type (spread vs explicit fields, loaders,
serializers, `JSON.parse(JSON.stringify())`, destructuring like `{ subpaths, id, ...style }`) and
decide keep or drop for each. Write one unit test that threads the new field through clone,
translate, scale, affine and a save/load round trip. The structural guard that later worked: one
module declares `OBJECT_SPEC_FIELDS`, and a test asserts that this list equals exactly what the
copy functions carry.

**Rule:** When you add a field, write the round-trip test first and list every copier.

#### Separate "does it exist?" from "give me the resource" when a getter has a cost

**Seen in:** paint-app

**What happened:** A test "thumbnails and a full save densified none" failed intermittently with one
densify.

**What's beneath:** `layer.maskTexture` had become a lazy accessor that converts a tile-packed mask
into a full GPU texture. Dozens of call sites did `if (layer.maskTexture)` only to ask "has a
mask?". Each read paid the full cost, and the layers panel did it on every refresh.

**Fix:** Record `new Error().stack` in the densify counter so the failing test names the caller. Add
a side-effect-free `hasMask(layer)` and sweep truthiness checks with
`grep -E '(!|!!|&&|\?) *\w+\.maskTexture'`.

**Rule:** When a property becomes a costly getter, grep every read and give existence checks their
own predicate.

#### Reactive caches go stale when an input is not tracked

**Seen in:** vector-editor (two bugs in one slice)

**What happened:** (1) A gradient overlay drew its handle at canvas-local (60,60) instead of window
(106,112); switching functions "changed nothing". (2) After turning on Dev Mode, a command was listed
in the palette but greyed as "unknown command" until reload.

**What's beneath:** (1) The memo called `getBoundingClientRect()`, which is not a signal. It ran once
at mount, when the canvas was still at (0,0), and nothing it tracked changed later. (2) The display
list rebuilt on every search, but the runnable registry was rebuilt only in
`createEffect(on(currentLocale, ...))`, so it never saw `isDevMode`.

**Fix:** (1) Make the position depend on a signal that changes after layout (view state, a
ResizeObserver signal), or measure at use time. (2) List every condition:
`createEffect(on([currentLocale, isDevMode, activeWorkspaceMode], () => registerPaletteCommands(), { defer: true }))`.

**Rule:** DOM measurements inside a memo need a reactive trigger; "nudge the view and it fixes
itself" means a missing dependency.

**Working with the LLM:** Claude did not keep editing on the "no change" screenshot. It checked the
served code, then called the function directly in the page, then tested the timing. Ask for that
ladder.

#### Find the single source of truth for an ordering before adding UI that changes it

**Seen in:** vector-editor (mind map)

**What happened:** Dragging a node above a sibling seemed to work, then snapped back on the next
reflow. Keyboard navigation and layout disagreed about "next sibling".

**What's beneath:** `buildTree` keeps children in store-array order, so sibling order *is* array
order. A drag wrote x/y, which layout overwrites. Navigation sorted by `y`, a second notion of order.

**Fix:** Swap the two elements' array indices and reflow; name moves by sequence
(`'earlier' | 'later'`), and map screen directions to siblings geometrically.

**Rule:** Change the source of truth, not a derived value that layout recomputes.

#### An rAF loop driven by event coordinates needs an "input gone" condition

**Seen in:** crm-saas

**What happened:** After a refactor, dragging a card out of the browser window made the board keep
scrolling while the button was held.

**What's beneath:** `tick()` runs every animation frame using the last pointer position from
`dragover`. Outside the window, `dragover` stops firing, so the position freezes at the edge. The
deleted old hook had an edge check.

**Fix:** A `dragleave` on `document` with `relatedTarget === null` marks the pointer as outside and
pauses scrolling; `dragover` resumes it. Write the failing test first.

**Rule:** When deleting old code in a refactor, list the edge cases it handled.

**Working with the LLM:** A reviewer agent briefed "You are reviewing a change you did not write.
Assume it is broken and try to prove it. Do not edit files." found this regression in Claude's own
work.

#### Do not let a `catch` turn an exception into a valid-looking empty result

**Seen in:** vector-editor (Outline Stroke)

**What happened:** Outline Stroke on a right-angled line did nothing. No error anywhere.

**What's beneath:** The code unions rectangles with `polygonClipping.union`. At right angles, offset
edges are nearly coincident and carry float noise (about 6e-16). The sweep-line algorithm threw,
and the surrounding `catch` returned `[]`, which the caller read as "nothing to outline".

**Fix:** Reproduce with a 10-line probe that logs the thrown message. Snap coordinates before the
union: `ring.map(([x, y]) => [Math.round(x*1e6)/1e6, Math.round(y*1e6)/1e6])`.

**Rule:** Snap inputs to a grid before robust-geometry libraries, and never swallow an exception
silently.

#### Put units in names

**Seen in:** a riddle video channel project

**What happened:** All 83 review stills showed frame 0.

**What's beneath:** Line times were in seconds, the timeline in milliseconds.

**Fix:** Read from the normalized timeline object (ms).

**Rule:** Name values `startMs`/`startS`, or normalize units at one boundary.

#### Look up generated steps by name, not by index

**Seen in:** tutorial-channel video project

**What happened:** After adding a "leap" action, `a.beats[2]` pointed at the wrong beat.

**Rule:** Find compiled sub-steps by kind or name; an inserted step shifts every index after it.

#### Before widening a synced union type, try an existing shape plus a codec

**Seen in:** collab-notes (CRDT database)

**What happened:** A checklist field had to fit a `CellValue` union already used by sorting,
filtering, sync and storage.

**What's beneath:** Every new union member ripples through readers, comparators, filters and the
CRDT encoding.

**Fix:** Store items as `string[]` with `x:`/`o:` prefixes behind `readChecklist`/`writeChecklist`.

**Rule:** Check whether an existing shape plus a helper will do before adding a union member.

#### Spend a file format's flag bits on day one

**Seen in:** paint-app (`.paint-app` container)

**What happened:** The format had a reserved flags word, no integrity checks, and no way to mark
must-understand features. The user asked for flags and per-chunk CRCs without breaking old files.

**What's beneath:** Without rules for unknown bits, every new feature must bump the version and
lock out old readers. Compatibility comes from *position* (put new data where old readers never
look) and *explicit semantics for unknown bits*, as in PNG's critical/ancillary chunks.

**Fix:** Bits 0 to 7 are optional (ignore if unknown), bits 8 to 15 required (refuse with "made by a
newer version"). Each chunk reference gains a CRC-32; an 8-byte trailer after the last chunk holds
the header and manifest CRC. A bad manifest refuses the file; a bad chunk becomes an empty blob, so
the existing damaged-tile path blanks one tile and tells the user.

**Rule:** Define optional vs required flag ranges up front and give corruption a per-part blast
radius.

**Working with the LLM:** Claude read the existing damage handling first, wrote 8 tests (5 failed as
expected, 3 passed "for incidental reasons", and it said so), then implemented.

### Scripted edits and verification

#### Scripted edits must assert their matches and preserve formatting

**Seen in:** erp-port (several times), paint-app, vector-editor, ERPNext port (across projects)

**What happened:** (1) Changing two fields with `json.load` + `json.dumps(indent=1)` re-serialized a
whole Purchase Order file. (2) Inserting after the `colour` key changed only 7 of 11 files, silently.
(3) Line-number inserts into ~60 call sites, confused by an apostrophe in a comment, gave
`TS1128: Declaration or statement expected` in 3 places. (4) A Python text-mode write turned CRLF
into LF and showed a `.ps1` script as fully changed.

**What's beneath:** A JSON round trip preserves data, not serialization: indent, `ensure_ascii`
escapes, separators, key order and the trailing newline all change. `str.replace` with no match
succeeds without error. Line numbers and regexes cannot see code structure.

**Fix:** Check that a no-op round trip is byte-identical before using load/dump
(`json.dumps(json.loads(txt), indent=N, ensure_ascii=False) + "\n" == txt`); otherwise use anchored
text edits with `assert s.count(old) == 1`. Report "N of M files changed" and fail on zero. Run
`git diff --stat` right after, then `tsc` or `node --check`. Pin line endings in `.gitattributes`.

**Rule:** Every scripted multi-file edit asserts its anchor, reports its count, and is followed by
a diff review and a syntax or type check.

**Working with the LLM:** Claude noticed the oversized diffs itself and reverted. Make
`git diff --stat` after scripted edits a standing instruction.

#### Run a syntax check after automated edits and merges, and do not trust a wrapper's exit code

**Seen in:** zen-ui (merge script), course-videos

**What happened:** A "kept both" conflict resolution put a line between `/**` and its body: 23 parse
errors. A Python edit left a stray `},` and the stills pass crashed, yet the wrapper printed
`[exited with code 0]`.

**What's beneath:** One parse error can make later type checks and tests go silent. A wrapper that
swallows the child's status reports success.

**Fix:** The merge script parses every TS file it touched before committing. `node --check` each
edited module.

**Rule:** Any automated rewrite (codemod, merge, formatter) is followed by a parse of every touched
file.

#### Run the examples you teach, and add a property check for the core invariant

**Seen in:** course-videos (Operational Transformation series, React course, SolidJS course)

**What happened:** A 23-section article on Operational Transformation was to become a video series.
A React course needed every on-screen result to be real.

**What's beneath:** An explainer repeats whatever its source says. OT has known subtle bugs (TP1/TP2
properties, tie-breaks).

**Fix:** Extract the article's ```typescript fences into modules and run them directly with Node 24's
built-in type stripping. `verify-doc.ts` asserted 36 claims, including TP1 on 20,000 random pairs.
For React, a jsdom bench with React's development build recorded real errors ("Too many
re-renders", the Hooks-order warning, StrictMode's setup/cleanup/setup). Check versions with
`npm view <pkg> version`.

**Rule:** Make a source's examples executable before building on them; record real tool output
instead of describing it.

**Working with the LLM:** Claude flagged a teaching hazard ("the smaller ID wins the tie, even though
the code reads `op.id > against.id`") because it ran the code.

#### Keep cross-language ports identical with shared case files and a mutation check

**Seen in:** a client form-builder project (TypeScript and Go)

**What happened:** Schema and answer checks had to give the same result in the browser and on the
server, including JSONLogic as `json-logic-js` evaluates it.

**What's beneath:** JS and Go differ in small ways: the whitespace set, string comparison by UTF-16
code unit versus code point, value printing, and regex escapes (`\s` in JS vs Go's RE2).

**Fix:** One folder of case files (grew to 115) read by both a Vitest runner and a `go test` runner.
Break one rule on purpose (compare by code point) and confirm a case fails.

**Rule:** For logic in two languages, share the cases and prove they catch drift; read the
reference library's source, not its docs.

#### Fix a shared change in every copy with a scripted loop that type-checks each one

**Seen in:** course-videos (tutorial code states)

**What happened:** A step runner timed out after one step with
`TS2305: Module '"../../lib/boards"' has no exported member 'createColumn'`. It had started from the
episode's end state, not its start. A fix also had to reach five full copies of the code.

**Fix:** Assert "step N of episode E starts at end(E-1) and the last step equals end(E)". Patch all
copies with a script (`assert old in s`) and type-check each, printing "TYPECHECK FAILED" per folder.

**Rule:** Duplicated states need mechanical start/end assertions and fan-out patches with checks.

#### Work with a lint ratchet, not around it

**Seen in:** vector-editor (i18n lint), course-videos (oxlint)

**What happened:** An i18n ratchet failed a commit, reporting a hardcoded string inside a nested JSX
ternary. `npx oxlint ../steps/lintcheck` failed with `PATH must not contain ".."`.

**What's beneath:** A ratchet records each file's count of violations and fails only if it rises, so
a strict rule can be adopted on a codebase with debt. Its extraction is heuristic.

**Fix:** Restructure slightly (a `<Show>` wrapper) instead of disabling the rule. Add new keys to all
five locales with one script, then check `git diff -U0` for removed lines. Run linters on paths
inside the project.

**Rule:** Introduce strict checks as ratchets; when a heuristic lint misfires, restructure rather
than suppress.

## Checklist
- Restart the dev server after source edits, and warm it, before trusting any browser test.
- Do not create, edit or format files while a test suite runs against the working tree.
- When the browser disagrees with the source, `curl` the served module or asset and compare.
- After scripted edits under a dev server, `touch` the files and curl-verify what is served.
- Start background dev servers with `< /dev/null` and stop them by process group.
- Use `127.0.0.1` in scripts, or bind the server to both IPv4 and IPv6.
- Add lazily imported dependencies to `optimizeDeps.include`; exclude worker-spawning ones.
- Import icon sets and big utility libraries per file, not from the barrel.
- Run `tsc --noEmit` (or the project's check) after each edit batch; tests alone do not type-check.
- Key lookup tables by the union type (`Record<Union, V>`), not `string`.
- Annotate generic state initialised from `as const` constants.
- Grep the installed `.d.ts` before calling any API not already used in the repo.
- Decode every API response at runtime; treat 502/504 as "API unavailable".
- Start Go list fields as `[]T{}` so they encode as `[]`, not `null`.
- Keep money and safety decimals as integer minor units in code and strings on the wire.
- Check `jsonb_typeof` on a fresh row after adding a jsonb column.
- Revive dates on every path that feeds JSON into a component.
- Never `eval` user or synced expressions; use a small parser.
- `CSS.escape` every value interpolated into a selector.
- Put probe scripts inside the project so bare imports resolve.
- Declare every lazily imported package as an optional peer; test the packed tarball in a clean app.
- List self-registering files in `sideEffects`.
- Treat a tiny or zero size measurement as a harness bug; attribute bytes with source maps.
- When adding a field, list every copier and write a round-trip test first.
- Assert anchors and counts in scripted edits, then run `git diff --stat` and a syntax check.

## Rules for CLAUDE.md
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
