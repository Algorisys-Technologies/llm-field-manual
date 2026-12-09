# 12 · ERP, accounting and porting a system from an upstream reference

> This chapter covers two linked kinds of work. The first is porting: rebuilding an existing system
> (ERPNext in Python, laravel/rust-framework in Rust, paint-app in TypeScript, a Wayland server in
> Rust) in another language, while staying faithful to the original. The second is the accounting and
> payroll domain that erp-port ports, where a small slip produces a wrong ledger, a wrong tax return or
> a wrong payslip. An LLM writes plausible port code fast. It compiles, and its own tests pass. That
> proves almost nothing, because the model wrote both the code and the expectations from the same
> understanding. The lessons here show how to make the *reference* the judge: its running instance,
> its tests, its data, and its exact conditions. They also show the accounting mechanisms you need to
> know to judge the model's output.

## Mental models

### The reference is the specification, and there is a ranking of how good your copy of it is

When you port, "correct" means "does what the reference does". You never have a perfect copy of
that behaviour, only evidence of it. The evidence has a clear ranking:

```
strongest   1. A running instance of the reference ("oracle"), proven to run the
               exact source you read (hashes match)
            2. The reference's own tests, sample files and test vectors
            3. A careful reading of the reference source (Python, JS controllers, installer)
            4. The reference's docs, PORTING.md, TODO lists
weakest     5. Your own (or the model's) idea of how it "should" work
```

Every disagreement is settled by the strongest source you have. If a self-written test disagrees
with an upstream test, the upstream test wins. If the oracle disagrees with the source you read,
first check that it runs that source. Docs and status lists are hints. They drift.

An LLM works almost entirely from level 5 and level 3. It also remembers a *different version* of
the product (PHP Laravel instead of the Rust framework, ERPNext v14 instead of v16, SAP from
general knowledge). So the porting workflow must keep pulling the model up the ladder.

### Differential testing: run the same input on both systems and diff the outputs

```
          case.json  (masters, settings, steps, expected checks)
              |
      +-------+--------+
      v                v
  our port (:9080)   oracle: ERPNext in docker (:8081)
      |                |
      v                v
  documents, GL rows, stock ledger, refusal
      |                |
      +---> normalise --+--> field-by-field diff --> PASS / list of mismatches
            (autonames, error wording -> "refusal class",
             timestamps)
```

Normalise only what is truly incidental. Document names differ (autonaming), and error messages
differ in wording, so a refusal is compared by its *class* ("must be after" maps to `date-order`).
Everything else is asserted: amounts, statuses, flags, each GL row. A diff is only valid if both
sides start in the same state and run the same version. Leftover documents in the oracle, or an
oracle on an older release, produce false mismatches that look exactly like port bugs.

### Double entry, and why an ERP has more than one ledger

Every accounting event is posted as balanced debit and credit rows in the General Ledger (GL): per
account, debits equal credits. The GL answers "how much is in each account". It does not easily
answer "what does *this customer* still owe on *this invoice*". So ERPNext keeps a second ledger,
the Payment Ledger (PLE). Each row says: this voucher, for this party, on this receivable or payable
account, against this invoice, adds or removes this amount. An invoice's outstanding amount is the
sum of PLE rows keyed by `(against_voucher, party, account)`.

Consequences that the lessons below depend on:

- Reconciliation does not post new GL rows. It *re-points* PLE rows (`against_voucher_no` changes).
  So `against_*` columns are mutable state. The voucher's own id is the stable key.
- If a business event moves a balance to another account (invoice discounting, reclassification),
  a payment on the new account no longer matches the invoice's original key.
- Every dimension a document carries (company, cost centre, finance book) must reach the ledger
  rows. If it does not, reports cannot separate it and will add things together that must not be
  added.

### Document lifecycle: draft, submitted, cancelled

Frappe documents have a `docstatus`: 0 draft, 1 submitted, 2 cancelled. Submitting posts to the
ledgers. You never edit a submitted document; you cancel it, which posts reversals, and amend a
copy. Each transition runs a specific set of hooks:

```
insert / save (0)   -> validate, before_save, on_update
submit (0 -> 1)     -> validate, before_submit, on_submit      (posts ledgers)
cancel (1 -> 2)     -> before_cancel, on_cancel                 (NO validate; posts reversals)
```

A port that runs a different hook set per transition will refuse or allow different things.
Cancelling is also guarded by *link checks*: you cannot cancel a document that other submitted
documents still point at, unless the controller lists those DocTypes as ignorable. Cancel order is
therefore the reverse of creation order.

### Law is data with an effective date

A tax rate, slab, threshold or set-off order is not logic. It is a value that is valid from one
date until the next change, and it varies by country and often by state. Recalculating an old month
(arrears, corrections) must use the law in force that month. So statutory figures belong in dated
records (`effective_from`), with provenance (where did this number come from, has a human verified
it). Code holds only the mechanism that picks and applies them. This matters doubly with an LLM:
the model "remembers" rates that may be out of date or simply wrong, and states them with
confidence.

### Money: round once, at the boundary, and respect the order of operations

Rounding throws information away; it cannot be undone. If you round a pro-rated wage and then
scale it back up to a full month, you multiply the rounding error. Netting debits against credits
is also not linear across accounts: net-then-sum gives different group totals from sum-then-net.
So when you port a money calculation, copy not only the formula but *where* the reference rounds
and *in which order* it aggregates.

## Lessons

### Scoping and tracking a port

#### Size the real code before agreeing to "port X"

**Seen in:** web-framework-port (once, at the start of a multi-week port)

**What happened:** The user asked to port `laravel-rust` to Zig. The repo was a ~261-line app
skeleton. Routing, ORM, queues and Inertia lived in a separate `laravel/rust-framework` crate of
about 308k lines of Rust (the HTTP crate alone was ~43k).

**What's beneath:** Framework "starter" repos are thin shells over a large library. Porting only the
shell gives nothing that runs. Porting the library is a different project, with a different
timeline. "Port X" is ambiguous until you know where X's behaviour actually lives.

**Fix:** Read `Cargo.toml` and `Cargo.lock`, clone the dependency, count lines per crate
(`wc -l`), and ask one decisive question: skeleton only, or the framework too? The user chose the
framework, starting with HTTP. Work was split into milestones in dependency order (HTTP core, URL
generation, signed URLs, Inertia, DB...) and tracked in `PORTING.md`.

**Rule:** Before porting, list dependencies, size each module, and confirm scope with the owner.

**Working with the LLM:** The model did well here by asking one scoping question instead of
starting to write code. Ask for a sizing table before any large port.

#### Record upstream provenance from day one: a lock file, per-file headers and a diff script

**Seen in:** web-framework-port (core of a long session); paint-native mirrors paint-app the same way (across projects)

**What happened:** The user wanted to "keep track of commits so that later we can upgrade as
laravel rust changes".

**What's beneath:** A port drifts from upstream. Without a recorded base commit and a file-to-file
map, an upgrade means re-reading everything. With them, "what changed upstream" becomes "which of
my files must change", which a script can answer.

**Fix:** `upstream.lock` records the exact upstream SHAs. `UPSTREAM.md` maps files. Each Zig file
starts with a provenance line:
```zig
//! Upstream: crates/http/src/routing/router.rs
```
`scripts/upstream-diff.py` runs `git log base..HEAD` upstream and lists the ported files each
upstream change affects. It was tested against an older commit (HEAD had no diffs), and it later
caught a wrong header path (`stores/memory.rs` vs `cache/memory.rs`). In paint-native, the Rust module
`transform_numeric.rs` mirrors paint-app's `transform-numeric.ts` by name and test list, after
first checking that the core data types are structurally the same.

**Rule:** Pin base SHAs, put the upstream path in every ported file, keep names parallel, and
verify the mapping with a script.

#### Port only what upstream has, and only what upstream still uses

**Seen in:** web-framework-port, erp-port (several times)

**What happened:** The next items on the web-framework-port list were factory `make()` and email
verification, because PHP Laravel has them. In erp-port, the next gap was Monthly Distribution.

**What's beneath:** The port's reference was laravel/rust-framework, not PHP Laravel. Factory
`make` did not exist there, and the upstream skeleton did not verify emails. In ERPNext v16, Budget
had its own distribution table; Monthly Distribution was only still used by three target-variance
reports. The model's memory blends neighbouring products and versions, so "the reference has X"
must be checked, not assumed.

**Fix:** `grep` upstream for the API and its tests before writing code. Skip what is absent and
record why. Make optional what the upstream skeleton does not enable. Port Monthly Distribution only
for its live callers, reusing the existing `get_period_list` port.

**Rule:** For every feature on a port list, find its upstream file, its tests and its live callers
first. If there are none, skip it and write down why.

#### Treat a TODO or "not yet ported" list as a hint, not a fact

**Seen in:** web-framework-port (several times)

**What happened:** `PORTING.md` listed "cache headers" and "Inertia's shared user" as unported. A
skeleton comment said sessions were missing.

**What's beneath:** Status lists drift as features land in other commits. Some entries were never
upstream features (upstream does not share the user at all).

**Fix:** Before each item, grep both the port and upstream. Cache headers were already ported (note
removed). The shared user was dropped. The list was fixed in the same commit as the code.

**Rule:** Verify every TODO item against code in both repos, and update the list in the same commit.

#### Survey the gap, take the cheap items first, then the rest in business-value order

**Seen in:** erp-port (several times)

**What happened:** "Continue" with hundreds of missing DocTypes.

**What's beneath:** Many DocTypes have an empty controller: they are pure metadata and port by
copying JSON. The others carry logic and differ widely in value.

**Fix:** A script listed missing DocTypes per module and split metadata-only from logic-bearing
ones. Logic ones were taken in value order (item variants first). Defaults that the reference
installs from data files (`uom_conversion_data.json`, industry types) were loaded from the same
files into the port's `install_records.json` mechanism (missing records created, never removed,
sites may edit).

**Rule:** Survey before porting, and read the reference installer for hidden defaults the behaviour
depends on.

#### Read a missing dependency's source online instead of installing it

**Seen in:** web-framework-port (once)

**What happened:** Inertia scroll props live in an external crate that was not on disk. The user's
rule was: no pulling packages without approval, and treat downloaded code as untrusted.

**Fix:** Start from upstream's tests that show what `scroll` must produce. A subagent read the
crate's source on docs.rs and summarised the relevant types. The port was written from that.

**Rule:** Reading source in a browser or on docs.rs runs nothing and needs no approval; prefer it to
`cargo fetch` or a clone.

#### Pin upstream releases by version and checksum, and cross-check with a second source

**Seen in:** hobby-os (several times)

**What happened:** For wireless support, the model picked wpa_supplicant 2.12 from the release
index. Then it noticed Alpine packages 2.12.1, which the first grep (`2\.[0-9]*`) had missed.

**What's beneath:** A regex that assumes a one-digit patch level silently drops newer releases. A
tarball from one site can be tampered with or mislisted; a distribution's package metadata is an
independent witness.

**Fix:** Re-list, fetch 2.12.1, and compare its SHA-256 with the checksum in Alpine's package
metadata (Fedora's for alsa-utils). Keep each version and its checksum side by side in one `.env`
file, so they change together.

**Rule:** Pin version and checksum together, and verify against a distribution's metadata.

#### Land a missing engine feature as its own commit before the feature that needs it

**Seen in:** web-framework-port (once)

**What happened:** Upstream's mail layouts use Jinja macros, `{% call %}` and `{% import %}`. The
port's own MiniJinja-compatible engine did not support them.

**What's beneath:** A prerequisite found mid-feature tends to grow the feature commit and bury
engine changes inside a large, unrelated diff. Reviewers then miss them, and bisecting is harder.

**Fix:** Read the engine's parser and renderer, add macros, call blocks and imports with tests in
the engine's style, update the "not yet" list, and commit. Then build the mail feature on top.

**Rule:** When a feature needs an engine extension, ship the extension first with its own tests.

### The reference as judge: tests, vectors and the oracle

#### Upstream tests outrank your own expectations, especially on error paths

**Seen in:** web-framework-port (several times), hobby-os-zig Wayland port, paint-native (across projects)

**What happened:** In web-framework-port, several of the model's own tests encoded wrong assumptions:
query string winning over body in `input()`, multipart forms not allowing `?_method=` spoofing,
the `Allow` header format. In the Wayland port, 4 of 94 tests failed: expected `[11, 1]`, found
`[1, 1]`. The protocol error was reported against `wl_display` (object 1) instead of the request's
own object.

**What's beneath:** Laravel gives the body precedence in `input()` (`getInputSource()->all() +
query->all()`; in PHP's `+`, the left side wins). Upstream allows method spoofing for multipart too.
In the Rust Wayland code, trailing bytes after a request's arguments are an error against the
*request's object*, while an undecodable argument is an error against the *display*. Clients act on
that object id. A rewrite "from understanding" smooths over exactly these details; ported tests pin
them. Upstream can also be inconsistent with itself (`GET,HEAD` vs `GET, HEAD`); then pick one and
note why.

**Fix:** Port upstream's `tests/*` with each feature. When your test disagrees, grep upstream's
tests and follow them. Split the Wayland error cases to match, with a comment.

**Rule:** Port every upstream test alongside the code; when they disagree with you, they win.

**Working with the LLM:** The model's self-written expected values were wrong several times, even
on simple arithmetic (`[1,1,3]|unique` has 2 items). Check the expected value, not only the code.

#### For crypto and wire formats, prove compatibility with known-answer vectors from the original

**Seen in:** web-framework-port (once)

**What happened:** Porting Laravel's Encrypter (AES-128/256-CBC with HMAC, AES-128/256-GCM) and
signed URLs.

**What's beneath:** Round-trip tests (encrypt with your code, decrypt with your code) only prove
self-consistency. Sharing cookies or sessions with PHP Laravel needs the payload (base64 JSON with
`iv`, `value`, `mac`, `tag`) to match byte for byte. Only data produced by the original proves that.
MACs must also be compared in constant time; an early-exit comparison leaks how many bytes matched.

**Fix:** Decrypt Laravel's reference payloads for all four ciphers, and validate a URL signed by
PHP Laravel. Use `std.crypto.timing_safe.eql` for MAC checks.

**Rule:** Any crypto or wire-format port needs known-answer vectors from the original implementation.

#### Build a differential harness against a live oracle, and compare refusals by class

**Seen in:** erp-port (across the whole port, every feature)

**What happened:** erp-port is a Go/Fiber + SolidJS port of ERPNext. Each feature (Subscription,
Issue/SLA, Shipment, BOM Creator...) was proven against a real ERPNext running in Docker.

**What's beneath:** In a large system, behaviour hides in validations, defaults, rounding and side
effects spread over many files. "Looks right" is not evidence. The oracle answers "what would
ERPNext do?" for the exact same input. It found bugs that no hand-written expectation would: a
Delivery Note to Shipment mapping that did not fill `delivery_note`, `received_qty = accepted +
rejected` not enforced, a fiscal-year lookup that ignored the company.

**Fix:** `backend/cmd/difftest` runs JSON cases from `oracle/cases/*.json`:
- `ensure`: masters upserted on both systems.
- `settings`: Single-DocType fields set for one case and restored afterwards, so they cannot leak.
- `steps`, `submit`, `after` checks; `repost` drains the oracle's stock repost queue; `settle` waits
  for a field set by a background job.
- Refusals map to a normalised kind (`"parcel weight cannot be 0"` becomes `shipment-parcel-weight`).
- The harness refuses to run against a stale backend binary.
Per feature: read the reference source and tests, copy the DocType metadata, write the controller,
port the reference's tests with a pinned clock, write oracle cases, run
`go run ./backend/cmd/difftest -only subscription`, then the full ~500-case regression. For pure
functions (SLA clocks), run the oracle's own Python in `bench --site frontend console` on fixed
inputs and pin the results in a Go unit test.

**Rule:** When you reimplement a system, diff outputs against the running original; normalise only
the incidental.

**Working with the LLM:** The port compiled and the model's own tests passed, yet the oracle found
divergences on almost every feature. This is the main defence against confident hallucination.

#### Prove the oracle runs the exact code you are reading

**Seen in:** erp-port (several times)

**What happened:** The port followed ERPNext v17 source; the oracle container ran v16. A mismatch
(`invoice_type ours=Sales Invoice | oracle=<nil>`) survived every settings change. A call to
`get_item_details` failed with `TypeError: get_item_details() missing 1 required positional
argument: 'ctx'`, because the signature had changed between versions.

**What's beneath:** A differential test assumes both sides implement the same spec. If the oracle
runs a different version from the source you read, a match or a mismatch tells you nothing about
your port. A version string is not enough; backports and local patches change files.

**Fix:** Hash the actual files on both sides before writing cases:
```bash
docker exec erpnext-backend-1 md5sum apps/erpnext/erpnext/accounts/doctype/subscription/subscription.py
md5sum ../erpnext/erpnext/accounts/doctype/subscription/subscription.py
```
When they differ, port the oracle's behaviour or exclude the differing fields and document the gap.

**Rule:** Before trusting an oracle, hash the reference files inside it and in your source tree.

#### When only the oracle shows extra value or stock, suspect leftover state before the port

**Seen in:** erp-port (several times)

**What happened:** A Subcontracting case failed only on the books: `Stock In Hand ours Dr 0.00 |
oracle Dr 100.00`. Cancelling the oracle's documents by hand failed with HTTP 417: "5.0 units ...
needed ... (Reserved Stock)". A cleanup script reported 89 failed actions.

**What's beneath:** Earlier runs (some with `-keep`, some that died half-way) had left submitted
Stock Entries and Work Orders in the shared oracle. Their Stock Reservation Entries held stock, so
teardown could not cancel them. The next run's moving-average valuation was computed on top of that
stock. The port was right; the oracle was dirty. Undo must run in reverse creation order, because
each layer holds reservations or links on the layer below.

**Fix:** A one-off cleanup over the oracle's REST API: cancel reservations, then stock entries
newest first, then Work Orders, then orders; then check that no live ledger rows remain. The
harness's `Dependent` spec gained a `Step` field so dependents are cleaned just before their
parent is cancelled, and every run ends with a "no leftovers" check. All 17 cases passed.

**Rule:** Teardown cancels dependents first, and every run proves it left nothing behind.

**Working with the LLM:** The model did not "fix" the port to match the polluted oracle; it read the
oracle's ledger rows first. Ask for that check whenever a case that used to pass starts failing.

#### Probe the reference before calling something a bug

**Seen in:** web-framework-port, erp-port (several times)

**What happened:** After adding TrustHosts, `curl http://127.0.0.1:8765/` returned 400. In erp-port,
a suspected `get_price` crash was about to be reported.

**What's beneath:** With no `.env`, the Laravel app runs as production, and TrustHosts accepts only
the host in `APP_URL` (`localhost`). The 400 was correct security behaviour, matching upstream. In
erp-port, the oracle returned 120 for the same input, so there was no crash.

**Fix:** Test with `-H 'Host: localhost'` or `APP_ENV=local`. Query the oracle directly before
asserting a defect.

**Rule:** Before "fixing" a surprising result, check what the reference does with the same input.

#### When there is no oracle for a module, port from its source, its tests and its sample files

**Seen in:** erp-port (several times, GST work)

**What happened:** GSTR-2B purchase reconciliation lives in the India Compliance app, which was not
installed in the oracle.

**Fix:** Read the reference source in full (matching engine, rules, overrides such as clearing a
match when a Purchase Invoice is cancelled). Copy its DocType JSON (dropping the MariaDB `engine`
key). Copy its sample portal file into `testdata/`, and port its test cases and expected results
into Go tests.

**Rule:** Spec order: running oracle, then the reference's tests and fixtures, then source reading.

#### Generate seed data by running the reference, and copy its write path too

**Seen in:** erp-port (several times)

**What happened:** The setup-wizard port needed ERPNext's preset records (UOMs, groups, templates)
and Frappe's per-country info. Later, installing ERPNext's `uom_conversion_data.json` failed link
validation: it references a unit ("Medio Metro") that is not in ERPNext's own UOM list.

**What's beneath:** Presets are built at runtime in Python (`get_preset_records(country)` reads
files, applies translations and conditions), so retyping the source misses conditional records.
ERPNext writes the UOM conversions with `db_insert`, which skips validation and link checks; its own
data contains dangling links that never surface there.

**Fix:** Drop a temporary script into the oracle container, run it with the bench's venv after
`frappe.init`/`connect`, dump JSON, delete the script, and say you did. `docker cp` static files
such as `country_info.json`. For the UOM data, use the port's `ignore_validation` flag for exactly
the records the reference writes with `db_insert`, with a comment saying so.

**Rule:** Generate fixtures from the reference and note which of its writes skip validation; do not
"clean" its data unless you accept a behaviour difference.

#### Reference data adds constraints: rerun the tests that use those masters

**Seen in:** erp-port (once)

**What happened:** `TestSubcontractBackflushOnTransferredMaterial` got 5 where 4.8 was expected.

**What's beneath:** After the UOM port, "Nos" became a whole-number unit (`must_be_whole_number`),
so the fractional consumption was rounded up. The behaviour was right; the old fixture was unrealistic.

**Fix:** Give the fixture's raw material a unit that allows fractions, with a comment.

**Rule:** When you install reference data that adds constraints, rerun the tests that touch those masters.

#### The reference's behaviour also lives in its client-side code and UX conventions

**Seen in:** erp-port (several times)

**What happened:** A tax template row's Description was not filled when an account was picked.
Grid rows could not be opened to edit hidden fields. Account showed as a flat list labelled
"Account", not "Chart of Accounts".

**What's beneath:** ERPNext keeps real behaviour (defaults, auto-fills, validations) in JS form
controllers, for example `public/js/controllers/accounts.js`, where picking `account_head` calls
`get_tax_rate` and fills the description. A backend-only port and a backend-only oracle diff never
see it. Likewise Frappe's list code opens every tree DocType in Tree view and the workspace sidebar
relabels some DocTypes.

**Fix:** Grep the reference's JS (`list_factory.js`, `router.js`, workspace JSON) inside the oracle.
Port JS triggers as server-side triggers declared in metadata (`TaxAccountValues`), with an API
test. Build one generic, metadata-driven tree view for every `is_tree` DocType, and a `labels` map
for sidebar names.

**Rule:** List the reference's client-side controllers as part of the spec, and make UX fixes
generic.

#### Copy a flag's exact condition from the reference; do not widen it

**Seen in:** erp-port (twice, phases 3 and 4)

**What happened:** Manufacture and Subcontracting Delivery cases failed on one field:
`items.2.allow_zero_valuation_rate ours=1 | oracle=0`.

**What's beneath:** ERPNext sets `allow_zero_valuation_rate = 1` only on rows whose item is
`is_customer_provided_item`, because the customer's material arrives at zero value. The port set it
on every row of those purposes, including the finished good and the company's own material. A
permissive flag applied too widely hides real errors: here, a missing valuation rate would pass
silently.

**Fix:** Restrict the flag to customer-provided rows; let Manufacture rows be valued when the entry
posts.

**Rule:** When porting a flag, grep its setter and copy the exact condition.

**Working with the LLM:** The model over-generalised ("these purposes get the flag"). Only the
field-level diff exposed it.

#### Mirror the reference's command semantics exactly, and keep replays in step

**Seen in:** paint-native (once)

**What happened:** paint-native had `GroupLayer { id }`. paint-app's `groupLayers(ids, groupId?)` takes
the first pick's parent, drops picks under other parents, needs at least two, places the group at
the topmost pick and keeps child order.

**Fix:** A new `GroupLayers { ids }` command with the same rules, plus a `"groupLayers"` op in the
paint-app replay so recordings that contain it still replay, and a replay test.

**Rule:** When an engine command mirrors an upstream op, add its replay mapping and test in the same change.

#### The oracle is the spec except where it is clearly wrong: diverge on purpose and write it down

**Seen in:** erp-port (several times), web-framework-port

**What happened:** ERPNext's Stock Balance report by inventory dimension shows the second rack
holding the warehouse's running total (8) instead of its own stock (3). Transaction Deletion with an
empty company field deletes every company's rows. In web-framework-port, upstream had no SMTP mailer, but
the user's local workflow used MailHog (SMTP on :1025).

**What's beneath:** The report reads `qty_after_transaction`, a per-warehouse running balance, which
is wrong once rows are split by another key. Copying it copies a bug. But a silent divergence will
look like a port bug to the next person, who will "fix" it back.

**Fix:** Keep parity by default. For a clear defect or an owner's decision, diverge and record it
under "Different from the reference, on purpose" in `docs/port/<feature>.md` and in the commit
message, and adjust or skip the oracle case with a stated reason ("counted" skips, not hidden ones).
The SMTP mailer was added as a documented difference, tested over a real TCP socket against a fake
server, and the report said plainly that no real send was tried.

**Rule:** Parity first; every divergence is explicit, dated, and visible to reviewers and future porters.

### Porting framework semantics

#### Map which hooks run on each lifecycle transition before writing controllers

**Seen in:** erp-port (once; the convention already existed in other controllers)

**What happened:** The new Share Transfer controller's test failed on cancel. Its "shares don't
exist / already exist" check re-ran and refused.

**What's beneath:** Frappe's `cancel()` does not run `validate`; it runs `before_cancel` and
`on_cancel`. The Go engine's `transition()` ran validation on every docstatus change, with the new
docstatus already set. On cancel, the share register already contains the transfer, so a check that
is right for submit fails. Validation guards *entering* a state, not leaving it.

**Fix:**
```go
if ctx.Docstatus() == 2 { return nil } // cancel: reversal logic lives in OnCancel
```

**Rule:** Write down which hooks the reference runs per transition, and compare with your engine
before porting controllers.

#### Cancel blocked by links: one-directional links and the reference's ignore lists

**Seen in:** erp-port (twice)

**What happened:** A rejected transfer had to cancel its Payment Request: "Cannot delete or cancel
because Payment Request ... is linked with Payment Order ...". Later, `TestPayrollRun` failed both
ways: the run was linked to its Journal Entry and the journal back to the run, and Salary Slips
linked to the run.

**What's beneath:** Frappe blocks cancelling a document that submitted documents still reference,
unless the controller lists those DocTypes in `ignore_linked_doctypes`. If two vouchers link to each
other, each blocks the other, and no cancel order works.

**Fix:** Grep the reference for `ignore_linked_doctypes` and its intended flow before adding an
override. Make one side of a two-way reference a plain Data field (a display name), so the link
check enforces one cancel order. Declare `IgnoreLinkedOnCancel` for children that should survive.
Wrap store errors with the DocType and name, so a bare "document not found" says what was missing.

**Rule:** Between two vouchers, only one side is a Link; children that outlive a parent go on an
ignore list.

#### A port with NOT NULL numeric columns must store "empty" as 0, centrally

**Seen in:** erp-port (three fields in one feature)

**What happened:** `null value in column "closing_balance" ... violates not-null constraint
(SQLSTATE 23502)`, then for two more fields in the same feature.

**What's beneath:** Frappe stores Int, Float, Currency and Check as `NOT NULL DEFAULT 0`; Python
`None` ends up as 0. The Postgres schema mirrors that, but new Go code passed `nil`.

**Fix:** Coerce at the write sites, and better, once in the engine for all numeric fieldtypes before
insert or update. The oracle reads 0 too, so diffs still match.

**Rule:** Normalise nil for numeric fieldtypes in the store; if 0 is a valid value, model "unknown"
with a separate flag.

#### Do not rely on derived index columns such as nested-set `lft`/`rgt`

**Seen in:** erp-port (once)

**What happened:** An ERPNext report used `lft`/`rgt` ordering to find each item group's leaves.

**What's beneath:** A nested set stores each node's interval so subtree queries become range
queries. The bounds are derived data. A port, an import or a raw insert may not maintain them;
parent pointers are always written.

**Fix:** Compute leaves recursively from `parent_item_group`.

**Rule:** Prefer the source-of-truth column over a derived index unless performance demands it.

#### Bracketed form keys: an object whose keys are all indexes is a list

**Seen in:** web-framework-port (once)

**What happened:** `tag_ids[0]=1&tag_ids[1]=2` did not validate as a list.

**What's beneath:** The parser built `{"0": ..., "1": ...}`. PHP, and upstream, treat an object
whose keys are all list indexes as a list sorted by index.

**Fix:** Apply that rule in the type check, the per-item checks and `decode`.

**Rule:** Test form input with `a[]=`, `a[0]=`, sparse and out-of-order indexes, and mixed keys.

#### Names with spaces must be percent-encoded in REST paths, and decoded by the router

**Seen in:** erp-port (twice)

**What happened:** A probe script failed in `urllib` for `/api/resource/Subscription Plan`. A Fiber
test needed `UnescapePath: true` for names with spaces.

**What's beneath:** URLs cannot contain raw spaces. curl tolerates some cases, `urllib` does not,
and the server router must be told to unescape the path, or `Subscription%20Plan` is not found.

**Fix:** `urllib.parse.quote(path)`; configure the test app with the same `UnescapePath` as the server.

**Rule:** Always encode DocType names in URLs, and give tests the server's real router config.

#### Port faithfully, but reuse the port's existing helpers and keep existing call contracts

**Seen in:** erp-port (several times)

**What happened:** Porting Shipping Rule, totals, Pricing Rule, Coupon Code and more. The model
wrote helpers several times and then found they existed (`pyFloat`, `scrub`, `containsStr`,
`boolInt`). Existing tests called `calculateTotals(nil, d)`.

**Fix:** Read the ERPNext Python, then the port's call sites, then write Go. Grep for a helper
before writing one. Keep the nil-context path working. When a signature gains an error return,
update every caller. Run gofmt only on touched files (many others were already unformatted).

**Rule:** Grep before writing a utility; check how tests call a function before changing its contract.

### Accounting correctness

#### A failing app-level test can expose a missing core behaviour: fix the core, prove it with oracle cases

**Seen in:** erp-port (once)

**What happened:** A mid-term subscription downgrade: `May outstanding after the credit: 1500, want
1287.1`. The credit note did not reduce the period invoice.

**What's beneath:** ERPNext's `update_outstanding_for_self` flag decides where a return's receivable
is booked: on the return itself, or `against_voucher` = the invoice it returns. The Go core always
booked it on the note, so even hand-made credit notes were wrong. ERPNext also sets the return's own
`outstanding_amount` to 0 and refuses a return larger than what the invoice still owes.

**Fix:** Port the booking choice, zero the return's outstanding at save, port the over-return check,
and add two oracle cases. The last 0.10 difference was the credit note's rounded total, which is
what ERPNext books, so the *test expectation* was changed.

**Rule:** When a feature test fails, check whether the core lacks a reference behaviour before
patching around it; fix code gaps in code and wrong expectations in tests.

#### Outstanding is keyed by (voucher, party, account): moving the balance to another account changes what clears it

**Seen in:** erp-port (once)

**What happened:** Invoice Discounting moves an invoice's receivable to a "discounted" receivable
account. A payment received on that account gave `outstanding_amount ours=-500 | oracle=500`. A
journal paying on the original account was accepted by the port and refused by the oracle: "Party /
Account does not match with Customer...".

**What's beneath:** See the double-entry mental model. The invoice's outstanding sums PLE rows for
its original `(against_voucher, party, account)`. A payment on the discounted account is a different
key, so ERPNext keeps the invoice "Unpaid and Discounted". The port also lacked ERPNext's
`validate_reference_doc` rule: a journal row referencing an invoice must use that invoice's party
and its receivable account.

**Fix:** Port the missing Journal Entry rule and rerun all suites (it touches every journal). Then,
by the owner's decision, count payments on the discounted account in the outstanding query
("Partly Paid and Discounted", then Paid), recorded as a deliberate difference. SAP clears open
items against the customer, and the G/L account behind them only changes presentation.

**Rule:** When a ledger query filters by account, ask which business events move a balance to
another account.

**Working with the LLM:** The model labelled its SAP explanation "from my knowledge of SAP FI rather
than anything checked in a system". Ask for that label on every domain claim.

#### A dimension that does not reach the ledger gets double-counted

**Seen in:** erp-port (several times)

**What happened:** Journal Entries carried `finance_book`, but GL Entries in the port did not. The
daily depreciation run posted every schedule of an asset, so an asset with a tax book next to its
main book would depreciate twice in the one ledger.

**What's beneath:** Statements are sums over GL rows. If the rows cannot say which book they belong
to, no report can filter by book, and two parallel books simply add up.

**Fix:** Until GL rows carry the book, post only the main (unnamed) book, with a test that two books
post once. Tax depreciation became a separate block-wise report.

**Rule:** When a document carries a dimension, check it reaches the ledger and every report; if not,
restrict posting rather than double-count.

#### Lifting a deliberate guard: invert its test and audit every aggregate reader

**Seen in:** erp-port (several times)

**What happened:** Parallel ledgers later required posting every finance book, which removed the guard above.

**Fix:**
- Add `FinanceBook` to the store's `GLEntry` and set it in journals, depreciation and period close
  (the close already grouped by `finance_book` but never wrote it: the struct had no field).
- Grep every raw `tabGL Entry` query and every `RowsWhere("GL Entry")` caller. Add a shared
  `mainBook` SQL condition to dashboards, budget, cash, P&L and trial balance totals. Keep
  all-books semantics where ERPNext does (`get_balance_on`).
- Turn `TestSecondFinanceBookNotPosted` into `TestSecondFinanceBookPostsToItsBook`, port ERPNext's
  period-closing finance-book test, and add `finance_book` to the difftest GL key. 25 of 25 oracle
  cases matched.

**Rule:** A new dimension on ledger rows needs every aggregate reader reviewed; a removed
workaround's test must flip, not just disappear.

#### Port the order of operations in aggregations, not only the formulas

**Seen in:** erp-port (several times)

**What happened:** Porting ERPNext's Consolidated Trial Balance.

**What's beneath:** ERPNext nets opening and closing debit against credit *per account* before
rolling up to parents. Netting is not linear. Take a group with account A (balance Dr 100) and
account B (balance Cr 60). Net per account, then sum: the group row shows Dr 100 and Cr 60. Sum
first, then net: the group row shows Dr 40 and Cr 0. Both are "correct arithmetic", but only one
matches the reference's group rows.

**Fix:** Net per account first; order companies in tree order as ERPNext does; port the reference's
three test cases (single company, same-currency child, USD child translated to INR); write a
two-company oracle case; sanity-check on demo books that closing debits equal credits.

**Rule:** For anything with signs, netting or rounding, check whether the reference transforms before
or after aggregating.

#### Cancel derived rows by the owning voucher, never by fields other operations change

**Seen in:** erp-port (once)

**What happened:** A new Ledger Health report listed 33 cancelled journals and 121 cancelled payments
whose PLE rows were still live (`delinked = 0`). Invoices looked paid by cancelled payments.

**What's beneath:** Reconciliation re-points a payment's PLE rows to the invoices it settles.
`cancelPaymentLedger` rebuilt the *original* rows from the GL and delinked rows matching them, so
re-pointed rows no longer matched. `voucher_type`/`voucher_no` is the stable identity; `against_*`
is mutable state.

**Fix:** Diagnose with psql, comparing `creation`/`modified` timestamps to order events. On cancel,
delink *all* live rows of the voucher. Add a reconcile-then-cancel regression test, and a data patch
for the 154 stale rows.

**Rule:** Select rows to undo by their owner's identity; fix the code, add a test, and repair data with a patch.

**Working with the LLM:** 450+ differential cases missed this because each case cleans up after
itself. A cross-ledger invariant over accumulated dev data found it. Build those reports early.

#### Assert each statutory output against an independent quantity in the books

**Seen in:** erp-port (twice, GSTR-3B)

**What happened:** A seed check "each month's GST cash payable after set-off equals what the books
paid on the 20th" failed: `Apr-25: return 1,59,419.34, paid 3,95,419.34`. Separately, GSTR-3B
tables 4B and 4D (ineligible ITC) were always zero.

**What's beneath:** Two independent paths (the return's computation and the ledger's payments) must
agree, so an invariant between them catches errors in either. Here: (1) the set-off order was wrong.
Remaining IGST credit must be used against IGST, then CGST and SGST, before CGST/SGST credits are
used (CGST Rule 88A). (2) The go-live month's payment included dues brought forward in opening
balances, which no return covers. The zero tables meant businesses with blocked credits (food,
vehicles, personal use) would over-claim: a *wrong* return, worse than an incomplete one.

**Fix:** Port the set-off order with a comment citing the rule; pay go-live dues separately in the
seed. 18 months, 0 differ. Port ineligible-ITC logic: flags on save, a reversing entry to a GST
Expense account on submit, tables read from the ledger. The seed adds team-lunch bills and asserts
4(B)(1) reverses exactly their GST.

**Rule:** For every statutory computation, find a books quantity it must equal and assert it; fix
gaps that produce wrong outputs before gaps that produce incomplete ones.

#### "Do we have X?" needs two answers: what the code supports and what the data contains

**Seen in:** erp-port (once)

**What happened:** "Does our accounts have proper year end closing and opening for our Indian company?"

**Fix:** Short answer first: no. Then the engine's support (Period Closing Voucher, closing
balances, locked books, opening entries) with code links, and a table of the actual data: one
calendar fiscal year created by a US test company, no April–March year, no closing vouchers.

**Rule:** For capability questions, check both the code and the records.

#### A bulk delete must be atomic, fail closed on an empty filter, and name its undo

**Seen in:** erp-port (once)

**What happened:** Porting ERPNext's Transaction Deletion Record (wipes a company's transactions
before go-live). The user asked: "is delete soft delete?"

**What's beneath:** Frappe's normal delete is a hard delete with guards and a "Deleted Document"
copy; the port has no recycle bin. Transaction Deletion bypasses guards on purpose. ERPNext deletes
per DocType per job, so a failure leaves a half-wiped company. An empty company field means "every
company".

**Fix:** Keep the reference behaviour, and add: one DB transaction for the whole run; the company
filled on save so an empty filter cannot become global; a typed confirmation; one audit entry per
DocType with its count; the backup script named as the only way back.

**Rule:** For any bulk delete, answer in code and UI: is it atomic, what does an empty filter mean,
and how is it undone?

### Payroll, tax and statutory rules

#### No figure of the law sits in code: ship statutory numbers as dated, verifiable data

**Seen in:** erp-port (across all payroll phases and the accounting review)

**What happened:** Building India payroll (income tax slabs, PF, ESI, PT, gratuity, bonus). Figures
change by budget and by state, and the model's sources were secondary websites. Whether tax year
2026-27 under the new Income-tax Act kept the same slabs was uncertain.

**What's beneath:** See "Law is data with an effective date". A hard-coded rate needs a release for
every budget and gives wrong results for back-dated recalculations. A web-sourced figure presented
as authoritative misleads the user.

**Fix:** DocTypes such as `Statutory Rate` (scheme, state, `effective_from`, formula, parameters,
slabs, base wage) and `Income Tax Slab`, each with a `verified` flag. The engine evaluates a formula
over named inputs. Payroll runs name the unverified rates they used, and a verification guide lists
what a human must check. Shipped rates still "as shipped" on a site are upgraded in place; edited
ones are left alone.

**Rule:** Legal figures are dated data with provenance; surface unverified use at run time.

**Working with the LLM:** The model labelled web-sourced tax figures as unverified and file layouts
as "unvalidated until run through the department's utility". That humility is what you want for
regulatory output. Ask for it explicitly.

#### In money rule engines, an unknown name is an error, caught when the rule is saved

**Seen in:** erp-port (twice: payroll formulas and Document Rules)

**What happened:** Reviewing go-payroll's component rules. An unknown name in a formula was set to
0 and retried, and every rule was pre-seeded to 0 to allow forward references.

**What's beneath:** A permissive evaluator turns a typo into a wrong payslip instead of an error. The
failure moves from the author, at configuration time, to employees, on payday.

**Fix:** Keep the rule model (so existing structures import unchanged), but refuse at save any
formula that reads an unknown name (an `expr.Check`-style static check). Move statutory rates into
dated data.

**Rule:** Unknown identifiers in money formulas are errors, never defaults, and they fail at save time.

#### Withhold an annual liability by re-projecting each period and dividing the rest by the periods left

**Seen in:** erp-port (once)

**What happened:** Monthly TDS on salary must add up to the year's tax even when pay changes
mid-year (raises, arrears, a previous employer, a regime choice).

**What's beneath:** Tax is computed on annual income but withheld monthly. A fixed monthly figure
drifts whenever pay changes. Re-projecting each month corrects the error of all earlier months, so
the last month lands exactly on the year's tax.

**Fix:** The income-tax rule runs last. Each month: projected annual income = slips already paid +
this slip + a "plain full month" for each remaining month. Compute tax on the slabs (rebate with
marginal relief, surcharge, cess), subtract tax already deducted (including other components with
the same statutory tag and a previous employer's TDS), and divide by the months left including this
one. Projected months are computed with `tax=nil` to avoid recursion. A seed check asserts "tax held
over the year = each person's tax for the year".

**Rule:** For any periodic withholding of an annual amount, re-project each period.

#### Round money once, at the output; never scale a rounded figure back up

**Seen in:** erp-port (once)

**What happened:** A gratuity case was ₹2 off for an employee who left mid-month.

**What's beneath:** Gratuity uses the last full-month wage. The port back-computed it from the
pro-rated wage, which was already rounded to the rupee. Dividing by days-paid/days-in-month (for
example ×30/12) multiplies the rounding error.

**Fix:** Pass the true full-month wage (and `full_month_factor`) into the formula as an input,
computed before pro-rating.

**Rule:** Carry unrounded values forward; never reverse a rounded transformation.

**Working with the LLM:** The model chose the principled fix and did not loosen the test tolerance.
Watch for tolerance-loosening as the "easy" fix.

#### Persist the working of every computed payslip, and make the run all-or-nothing

**Seen in:** erp-port (once)

**What happened:** Payroll from structure rules (formula, fixed, from assignment, monthly input, balancing).

**Fix:** Each slip stores every rule with its formula, inputs and result. "Calculate Salary Slips"
keeps nothing if any slip fails, and names employees with no structure. Tests work three employees
through by hand to the rupee; the seed checks that net pay equals salary payable credited.

**Rule:** Any money calculation driven by user rules persists its trace, and batch runs are atomic.

#### Imported and calculated records should be the same document, with a source tag

**Seen in:** erp-port (once)

**What happened:** The user asked whether importing slips from an external HRMS now would cause
trouble if the HRMS is folded into the ERP later.

**What's beneath:** If downstream (journal, payment, returns) never knows the source, switching
source is a per-month choice, not a rewrite. Importing only totals would have lost the
per-employee detail that returns need.

**Fix:** One Salary Slip DocType with a `source` field; stable keys (HRMS employee id, components by
code not label); imported slips read-only; a run keyed by company and month so a month has one source.

**Rule:** When a feed will later be replaced by native calculation, make both produce the same record
with stable codes.

### Extensibility, localisation and configuration

#### Replace "wrap the existing controller" with named, per-event extension lists

**Seen in:** erp-port (once, clean-core review before go-live)

**What happened:** Each DocType had one controller in a map. India GST code extended it by reading
the current controller, wrapping `Validate`, and registering the wrapper again.

**What's beneath:** Decorator-by-re-registration makes behaviour depend on registration order. Nobody
can list a DocType's hooks. A `Register` that forgets to wrap silently replaces the core.

**Fix:** One core controller per DocType (a second registration panics at startup). Apps add named
`Extension{App, Doctype or "*", hooks, methods, Countries}` that run after the core at fixed points,
only while the app is installed. Method name clashes panic at wiring time. `RunValidate` lets tests
run core plus extensions like a save does; `ActiveExtensions(doc)` lists them. This mirrors Frappe's
`doc_events` and SAP BAdIs.

**Rule:** Extension points are explicit lists with owners; duplicate registration fails loudly at startup.

**Working with the LLM:** The model compared old and new hook order one by one, so behaviour did not change.

#### Install localisation per site, activate it per legal entity

**Seen in:** erp-port (once)

**What happened:** The user asked how big ERPs separate India code from US code.

**What's beneath:** Tax rules follow the legal entity, not the server. SAP ships country versions
activated by the company code's country, with country-filtered BAdIs and an e-document framework;
US sales tax goes to external tax engines. Odoo has one module per country (`l10n_in`), extending
models by inheritance. ERPNext uses a separate app (india-compliance) with custom fields and
regional overrides. (This summary came from the model's general knowledge, not from those systems.)

**Fix:** Extensions gained a `Countries` list and run only when the document's company is in it;
documents without a company (Customer, Supplier) still get them.

**Rule:** Scope country logic by the document's company country, so one site can hold companies in
several countries.

#### Refactor metadata with a before/after dump of the fully loaded model

**Seen in:** erp-port (once)

**What happened:** About 93 India fields lived in 16 core DocType JSON files, so they stayed on
forms when the India app was uninstalled.

**Fix:** (1) A throwaway test dumps every DocType as loaded. (2) Diff core JSON against upstream
ERPNext to find added fields, and grep their readers. (3) Move them to an app `custom_field.json`
with `insert_after`; the loader merges and marks them. (4) Dump again and compare, ignoring
`field_order` and the new marks: all 344 DocTypes identical. Field names did not change, so no data
migration was needed.

**Rule:** For metadata refactors, diff the loaded model, not the source files.

**Working with the LLM:** The model rewrote each JSON file only if it could reproduce that file's
own formatting exactly (indent, `ensure_ascii`, trailing newline), so diffs stayed minimal.

#### An enum that drives control flow is not a label

**Seen in:** erp-port / ERPNext port lab (once)

**What happened:** The user asked to add "Service" and other values to Material Request's Purpose.

**What's beneath:** 27 places in ERPNext and 16 in the port branch on Purpose. Each value drives a
flow (Purchase → RFQ/PO, Transfer → Stock Entry, Manufacture → Work Order). A new value matches no
branch: its status never moves and nothing can be made from it. That is why Customize Form refuses
option changes on standard Selects.

**Fix:** Recommend Purpose = Purchase with a non-stock service item, plus a separate custom
classification field. One unverified assumption was flagged.

**Rule:** Count the readers before extending an enum; to classify, add a field.

#### Configuration transports need a real dry run, conflict detection, atomic apply and logged undo

**Seen in:** erp-port (once)

**What happened:** Closing an SAP-style gap: moving site customisations (custom fields, property
setters, workflows, print formats...) between environments.

**Fix:** A transport is a JSON file of site-made records by kind; never product records, users,
data or passwords. Import first runs as a dry run through the store's simulation mode: each record in
a savepoint, so every refusal is reported, not just the first. Each record is classed create /
update (with diffs) / unchanged / conflict (changed on the target since the last transport) /
refused. Apply is atomic; conflicts need a per-record override. Imports log before-images; undo
restores them and refuses if a record changed since. Verified with a second backend on another port
and a fresh DB.

**Rule:** A dry run must go through the real save path in a rolled-back transaction, so it cannot
disagree with the real import.

#### User-written rules: sandboxed, checked at save, run after the core, previewable

**Seen in:** erp-port (once)

**What happened:** Key users needed rules like "refuse a PO over ₹10 lakh without a supplier
quotation" without Go code.

**Fix:** A Document Rule record (when, condition, action refuse/warn/set, message, exempt roles,
priority) over the existing sandboxed expression evaluator (no loops, assignment or I/O), extended
with row functions (`sum/count/any/all(items, ...)`), dates and linked-record access. `expr.Check`
refuses malformed conditions at save. Rules run after the product's own checks, so they can add a
restriction but never remove one. "Try on a Document" previews the effect without changing anything;
it exposed a formatting bug (`1770000.000000000`).

**Rule:** User-authored logic is sandboxed, statically checked at save, previewable, and cannot
weaken built-in rules.

#### Feature gating must follow data dependencies

**Seen in:** erp-port (once)

**What happened:** Asked to set up a tenant with only core, accounts and payroll, the model found by
reading the code that an Accounts-only plan refused Customer, Supplier and Item, so no invoice could
be made. It said plainly it had not tested this on a running tenant.

**Fix:** Each app declares `shared_masters` per module; a plan entitles those masters without the rest
of their module; a release test refuses a shared entry that is a transaction, table or settings
document. The list came from a script computing the link closure of the module's DocTypes. Verified
on a second backend (after killing a stale process found with `ss -ltnp`).

**Rule:** When gating modules, compute the dependency closure of what stays enabled and test a
minimal plan end to end.

#### "Use it via the API" needs keys, webhooks, idempotency and a frozen contract

**Seen in:** erp-port (once)

**What happened:** "Can my other SaaS app use this subscription feature via API?" The generic
resource API would expose it with no extra code.

**What's beneath:** Session-cookie login is not right for machines and cannot be revoked per
integration. Without webhooks, clients poll. A create retried after a timeout can create a second
subscription unless it carries an idempotency key. Without a contract test, a later change breaks
clients.

**Fix:** Plan per-integration revocable API keys, outbound webhooks, idempotency keys on create, and
a released-contract test (the repo already freezes routes in `released-routes-v1.txt`).

**Rule:** Check auth, push, retry safety and contract stability before promising an integration.

### Domain knowledge from an LLM

#### Keep three sources of truth apart, and date every statutory number

**Seen in:** erp-port (several times: accounting review, invoice discounting, payroll)

**What happened:** "Review our accounting module, compare it to Tally and SAP." The project has an
`erp-sme` skill: a senior SAP/ERPNext consultant persona.

**What's beneath:** LLM comparisons mix what the reference product does, what the law requires, and
what "good practice" says, and they state remembered rates as current law.

**Fix:** The skill's rules: pin the scenario (country, state, registration, currency, date); walk
each process end to end (documents, stock effect, GL entries account by account, return table);
label each claim as ERPNext (checked in source or oracle), law, or SAP/good practice; give statutory
numbers with an "as of" date and "verify with the tax authority"; never hard-code a configurable
rate. The review checked "our side" in code and said the Tally and SAP side came from general
knowledge. Older plan docs were marked "Superseded by...".

**Rule:** In domain and compliance reviews, state how each claim was verified.

**Working with the LLM:** A reusable persona skill with explicit rules about evidence gives better
reviews than an ad-hoc prompt.

#### Record the unit and the uncertainty with every number you carry over

**Seen in:** course-videos content work (several times)

**What happened:** A source's "5.5 tons" for a teaspoon of white dwarf was in US short tons. Estimates
of how long sunlight takes to escape the Sun's core range from tens of thousands of years to about a
million. Some well-known psychology findings failed to replicate.

**Fix:** Convert and hedge ("about five tonnes"), check conversions in code, show a range rather than
one value, and prefer replicated findings.

**Rule:** A number without its unit system and range is not ported yet.

## Checklist

- Size the reference (dependencies, lines per module) and confirm scope before porting.
- Pin upstream SHAs in a lock file and put an `Upstream:` path header in every ported file.
- Grep upstream for each feature, its tests and its live callers before writing code.
- Verify every TODO or "not yet ported" item against code in both repos.
- Port the reference's tests with each feature; let them win any disagreement.
- Use known-answer vectors from the original for crypto and wire formats; compare MACs in constant time.
- Hash the reference files inside the oracle and in your checkout before writing differential cases.
- Normalise only incidental fields (names, error wording); assert everything else.
- Clean oracle state in reverse creation order and end each run with a "no leftovers" check.
- Probe the oracle with the same input before declaring a bug.
- Generate seed data by running the reference; note which of its writes skip validation.
- Read the reference's client-side controllers; they hold defaults, fills and validations.
- Copy each flag's exact condition from its setter.
- Map which hooks the reference runs on insert, save, submit and cancel.
- Check every new document dimension reaches the ledger rows and every aggregate query.
- Check whether the reference nets, rounds or converts before or after aggregating.
- Undo derived rows by the owning voucher's id, not by mutable columns.
- Assert each statutory output against an independent quantity in the books.
- Keep statutory figures as dated data with a verified flag.
- Make unknown names in money formulas an error at save time.
- Round money once, at the output.
- Make bulk deletes atomic and fail closed on an empty filter.
- Record every deliberate divergence in the port notes and the commit message.
- Label every domain claim with its source: reference, law, or general knowledge.

## Rules for CLAUDE.md

```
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
```
