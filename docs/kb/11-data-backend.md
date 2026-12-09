# 11 · Databases, data and backend design

> This chapter covers what happens below the API: transactions, locks, SQL dialects, migrations, seeds, test databases, and the security boundaries around data.
>
> These lessons come from an ERP port (erp-port), a Laravel-in-Zig framework (web-framework-port), an NL-to-SQL product (nl-to-sql), a CRDT document server (collab-notes, collab-docs), several Postgres-backed services and a regulated client app.
>
> An LLM writes SQL and handlers that look right and pass a happy-path test. The bugs here only show up:
>
> - under concurrency
> - on a second database engine
> - on an empty or a real database
> - after a rollback
> - when someone attacks the system
>
> Knowing the mechanisms lets you ask the right "what if" before production asks it for you.

## Mental models

### A transaction is one connection
In Go's `database/sql`, sqlx, drizzle and most drivers, a transaction lives on **one pooled
connection**. Anything that asks the pool for a connection (`db.Begin()`, `db.Query()`) gets a
*different* connection and, therefore, a different transaction:

```
caller tx (conn A): INSERT doc ... (uncommitted)
   └─ helper calls db.Begin() -> conn B: SELECT doc ...  -> cannot see it (isolation)
                                         COMMIT          -> stays even if A rolls back
   └─ helper calls db.Query()  -> waits for a free conn  -> deadlock if pool size is 1
```

So "nested transactions" must **join** the outer one, partial rollback uses **savepoints** on the
same connection, and the transaction handle (not the pool) is what you pass down. Side effects that
leave the database (email, queue jobs, search indexes, webhooks) cannot be rolled back, so they run
**after the outermost commit**.

### READ COMMITTED does not stop check-then-act races
Postgres's default isolation is READ COMMITTED: each statement sees data committed before it
started. Two transactions that both run "is there a conflicting row?" and then insert will both see
"no", because neither sees the other's uncommitted insert. This is *write skew*. The fixes all make
the second transaction wait or fail: lock the shared parent row (`SELECT ... FOR UPDATE`), use an
advisory lock, add a constraint (a UNIQUE index or exclusion constraint), or run SERIALIZABLE with
retry. Every lock you add must follow one global order, or two paths taking the same locks in
opposite order deadlock.

### The database enforces what the SQL says, not what your ORM or your code believes
An ORM schema, a migration generator, a text filter and an app convention ("we never UPDATE the
audit log") are all beliefs. The engine enforces only what is actually in the catalog: constraints,
triggers, unique indexes, privileges. Put invariants that must survive bugs and hostile input in the
schema and the login's privileges, and test them by attempting the forbidden action.

### Every engine has its own semantics
SQLite has dynamic typing and accepts many non-standard forms. MariaDB compares text without case by
default and treats `LIKE` without wildcards as case-insensitive equality. Postgres is strict about
types, infers each bind parameter's type from where it is used, and keeps `NULL` and `''` apart.
MySQL counts an updated upsert row twice and has no `RETURNING`. A test suite that runs on one
lenient engine encodes that engine's quirks. Run at least one strict engine, and when porting,
define correctness by the reference system's observable behaviour, including its database.

### Migrations are history, not a mirror
A migration file is a record of what *was* run. The migrator remembers by ID which ones ran
(`schema_migrations`, `patch_log`) and never reruns them. Editing a migration after it ran somewhere
leaves that database out of date. Renaming a patch ID makes it run twice. A "reset" that truncates
data but keeps the log makes the runner believe setup already happened. Schema changes (DDL) and
data changes (backfills, renames) are separate problems and need separate, ordered, logged steps.

### Test databases are shared, finite infrastructure
A suite is evidence only if its database is healthy and private. Shared dev databases, dev servers
running background workers against the same database, a full disk, per-test databases leaked by
crashed runs, and too much parallelism each produce failures that look like code bugs. Check the
infrastructure before you debug the code, and treat a failure that recurs as real.

## Lessons

### Transactions and side effects

#### Nested "transactions" must join the outer one

**Seen in:** erp-port (a core engine rule, found again across the project), web-framework-port

**What happened:** In erp-port, a nested write path called `sqlDB.Begin()` inside an existing
transaction. An Item Standard Cost submit "could not see its own docstatus". In web-framework-port, a test
"jobs dispatched in a transaction wait for the commit" timed out acquiring a connection.

**What's beneath:** `db.Begin()` takes another pooled connection. Under isolation it cannot see the
outer transaction's uncommitted rows, and it commits on its own, so its writes survive an outer
rollback. In the web-framework-port test, `db.table(&tx, "jobs")` asked the pool for a connection while
the pool's only connection was held by the open transaction.

**Fix:** `Store` holds a `querier` interface satisfied by both `*sql.DB` and `*sql.Tx`. `WithTx(fn)`
checks whether it already holds a `*sql.Tx`; if so it calls `fn` directly (joins), otherwise it
begins, runs, and commits or rolls back. In web-framework-port, use the transaction's own API
(`tx.table("jobs").count()`).

**Rule:** Pass the transaction (or a store bound to it) down the call stack and make "begin" join an
existing one; a connection-acquire timeout inside a transaction means a nested query bypassed it.

#### Use savepoints for partial rollback inside one transaction

**Seen in:** erp-port (BOM Creator), erp-port design notes

**What happened:** BOM Creator's submit must create and submit one BOM per tree level. If one level
fails, the half-made BOMs must not remain, but the outer submit should decide what to do.

**What's beneath:** Postgres has no nested transactions. `SAVEPOINT x` and `ROLLBACK TO SAVEPOINT x`
undo part of a transaction on the same connection while the outer one stays alive.

**Fix:** `Store.Savepoint(fn)` with a unique name from an atomic counter (so nested or concurrent
savepoints do not overwrite each other), exposed to controllers as `Context.Savepoint(fn)`. Adding
it to the public API tripped a golden-file test of the exported surface, so it was released on
purpose.

**Rule:** When a hook creates other records, wrap that work in a savepoint; keep golden files for
the public API surface.

#### Run side effects after the outermost commit

**Seen in:** web-framework-port (search, then queue, mail, SMS, events: a few times)

**What happened:** Search index sync was ported first. Docs for queue, mail and SMS still said
"queued messages don't wait for a transaction's commit", and background events could run before
the data they described existed.

**What's beneath:** A sync inside a transaction that later rolls back indexes rows that never
existed. A slow remote call inside a transaction also holds locks open. Each subsystem had been
ported before the after-commit hook existed.

**Fix:** After-commit callbacks on the transaction. Single, bulk and chained dispatches inside a
transaction are held until the outermost commit and dropped on rollback (`dispatchSync` is the
documented exception). Fakes record only at commit. Test both commit and rollback. When the
primitive was added, grep every subsystem that should use it.

**Rule:** Emails, jobs, index updates and webhooks triggered by writes go in after-commit hooks.

#### Build a dry run by running the real code path in a transaction that always rolls back

**Seen in:** erp-port (posting simulation)

**What happened:** The user wanted "simulate before posting", "as solid or better than SAP". A
separate simulation would drift from the real posting.

**What's beneath:** If every write goes through one store interface and nested work joins one
transaction, the real submit can run inside a transaction that is always rolled back. The
simulation then *is* the posting. Only side effects that escape the transaction need handling.

**Fix:** A recording transaction wrapper notes every table written and diffs rows before and after.
Emails are listed, not sent; provider calls are guarded; after-commit hooks never run. A test proves
the naming series number is given back. A regex bug (`"tabDynamic Link"` read as `tabDynamic`) was
fixed to read quoted names whole. An engine test checks that the real submit posts exactly the
simulated lines.

**Rule:** Before writing a parallel "preview" implementation, list every side effect that escapes
the transaction and run the real path with rollback.

#### Route every read that follows a write to the writer

**Seen in:** web-framework-port (read replicas)

**What happened:** A replica routing test failed: "expected a row of `users` with {email}; none of
its 2 rows matches".

**What's beneath:** `insertReturning` reads the row back after a write. Without a write flag on the
builder, that read went to a replica that had not seen the insert yet.

**Fix:** Carry a "write" flag through the builder for writes and the reads that belong to them;
route transactions and sticky reads (after a write in the same request) to the writer. Test with
separate SQLite files as "hosts" so routing is observable.

**Rule:** When adding replicas, list every read-after-write path (RETURNING emulation, refresh after
save, existence checks) and pin it to the writer.

#### Read the update log before the snapshot when a compactor runs concurrently

**Seen in:** collab-notes (CRDT sync server, three call sites)

**What happened:** Each document is stored as a compacted head plus pending update rows. A
background compactor folds updates into the head and deletes them.

**What's beneath:** If compaction commits between a reader's two queries: head first then log loses
the folded updates; log first then head returns updates already in the head. Yjs updates are
idempotent and commutative, so duplicates are harmless and loss is not.

**Fix:** Read pending updates before the head, and document the order at the function. The
compactor reads the head `FOR UPDATE` in its own transaction.

**Rule:** With idempotent merges, choose the read order whose race can only duplicate, never drop.

#### Make history transactional at the one function every caller uses

**Seen in:** vector-editor (about 366 call sites), paint-native (Rust)

**What happened:** In vector-editor, a mandala generator pushed 122 undo entries and overflowed the 50-deep
stack. In paint-native, composite actions (Group, Merge, Duplicate) had to be one undo step, but an
inner `end_transaction` closed the outer step early.

**What's beneath:** Snapshot-per-call history has no notion of a transaction. A transaction stored as
`Option<Step>` is closed by the first `end`.

**Fix:** vector-editor: inside `Editor.command(label, fn)` the first push records with a label and later
pushes collapse; the command is lazy (no edit, no entry), nests, and rolls back on throw. paint-native: a
`txn_depth` counter; only 0 -> 1 opens and only 1 -> 0 closes. Before switching, grep every
begin/end pair and check early `return`/`?` paths, because a leaked depth swallows all later steps.

**Rule:** Change semantics at the single choke point, design the failure mode to degrade to the old
behaviour, and audit every begin/end pair before making a scope reentrant (prefer RAII guards).

### Concurrency and locking

#### "At most one X per Y" across rows needs a lock or a constraint

**Seen in:** a regulated client app (Go + Postgres)

**What happened:** "No equipment may be on two live tickets" was checked inside each issue
transaction, yet two parallel issues both succeeded:
`2 tickets on P-101 issued at once (status [200 200]), want 1`.

**What's beneath:** Under READ COMMITTED each transaction's conflict query sees only committed data.
Neither sees the other's uncommitted issue. This is write skew.

**Fix:** Lock the shared rows before the check, in a stable order:
```sql
SELECT id FROM equipment WHERE id = ANY($1) ORDER BY id FOR UPDATE;
```
Or use an advisory lock per equipment, or SERIALIZABLE with retry. Prove it with a parallel test run
many times (`go test -count=20`).

**Rule:** Every cross-row invariant needs a lock on the parent or a database constraint, tested with
real parallelism.

#### Before fixing a deadlock, map every lock site and its order

**Seen in:** a regulated client app

**What happened:** A fresh-context reviewer reported a lock-order deadlock: accept/resume locked the
ticket then the area (FOR SHARE), while raising a hold locked the area (FOR UPDATE) then tickets.

**What's beneath:** A deadlock needs two paths taking the same locks in different orders. Fixing one
pair can create a new cycle with a third path.

**Fix:** `grep -rn "FOR SHARE\|FOR UPDATE\|FOR NO KEY"` across all packages, list each path's order,
write tests that reproduce the deadlock (one database per test so lock-wait detection is clean),
commit them red, then make every path lock site -> area -> ticket -> isolation.

**Rule:** Document one global lock order and check every new `FOR UPDATE/SHARE` against it.

#### One-time tokens are consumed by an atomic take whose result is the decision

**Seen in:** web-framework-port (password reset)

**What happened:** Password reset tokens live in the cache.

**What's beneath:** If "check token" and "delete token" are separate steps, two concurrent requests
can both pass the check.

**Fix:** `forget` returns `bool`; `reset` accepts the token only if its own `forget` removed it.

**Rule:** Consume single-use tokens with an atomic remove and authorise on its result.

#### SQLite write transactions must begin IMMEDIATE

**Seen in:** nl-to-sql

**What happened:** An eval run got `database is locked (5) (SQLITE_BUSY)` on 10 of 200 questions, even
with WAL and `busy_timeout`. A stress test reproduced it (173 of 400 operations failed). Separately,
the driver crashed now and then with SIGSEGV in `_pcache1PinPage`.

**What's beneath:** A deferred transaction that reads and then writes must upgrade its lock. If
another writer got in first, SQLite returns BUSY immediately instead of waiting, because waiting
could deadlock; `busy_timeout` does not apply to that upgrade. The crash was a separate driver bug.

**Fix:** `_txlock=immediate` in the modernc DSN (found in the driver source), so write transactions
take the lock up front and wait under `busy_timeout`. For the crash, measure failure rates per
variant: with and without the new code (7/15 vs 10/15, so not the cause), then the upgraded driver
(0/15), then 120 runs of a compiled test binary. Report the one unexplained failure as unexplained.

**Rule:** Use `BEGIN IMMEDIATE` for SQLite transactions that will write; for rare crashes, compare
"N of M runs" across variants before blaming anything.

#### Postgres can be the job queue and event bus for a skeleton

**Seen in:** site-rebuild (later reused for an agent-hub design)

**What happened:** A SaaS skeleton needed background jobs, a resumable multi-step setup workflow and
live dashboard updates without Redis or a workflow engine.

**What's beneath:** `SELECT ... FOR UPDATE SKIP LOCKED` lets many workers claim different rows
without blocking each other. `pg_notify` reaches every listening connection, so events cross
process boundaries. Postgres 18's built-in `uuidv7()` puts a timestamp first, so ids sort by creation
time and B-tree inserts stay local.

**Fix:** A `jobs` table with leases, exponential backoff and a `unique_key` to dedupe periodic jobs.
One row per workflow step, so a crash resumes at the first unfinished step. Each API process LISTENs
and fans events out to SSE clients through a broadcast channel.

**Rule:** Before adding Redis or Temporal, check whether SKIP LOCKED, NOTIFY and a step table cover
the load.

#### Worker liveness counts every message, and long jobs renew their lease

**Seen in:** an RPA experiment (orchestrator), web-framework-port (job timeouts)

**What happened:** Any job running longer than 2 minutes was marked failed. In web-framework-port, a long
job would lose its database reservation to another worker after `retry_after`.

**What's beneath:** The sweeper looked only at heartbeats, but a busy robot sends log calls, not
heartbeats. A reservation without renewal expires while the job still runs. Zig has no preemptive
task abort: with `std.Io`, cancellation arrives at the task's next I/O call.

**Fix:** Update last-seen on any authenticated call (log, upload, finish); retry `finish` until the
server answers definitively. In Zig, race the job against `io.sleep(timeout)`, cancel on timeout,
and run a heartbeat that renews the reservation every 15 s. Document that a CPU-bound loop without
I/O is not cut off.

**Rule:** Liveness is "the worker is talking to us"; test a job that runs longer than the timeout.

#### Every promise around a callback API needs a failure path; async loads need a generation token

**Seen in:** paint-app (several times)

**What happened:** A PNG worker pool handled only `onmessage`; if a worker crashed, the promise never
settled and PSD import hung. A reference image decode finished after the user switched drawings and
installed the old drawing's image.

**What's beneath:** A promise settles only if some callback calls resolve or reject. An async load
that writes into shared state has no idea whether the state it was started for still exists.

**Fix:** `onerror`/`onmessageerror` reject all in-flight jobs and fall back to in-place encoding.
Bump a `generation` counter on every change; a decode that finishes with a stale generation closes
its bitmap and returns.

**Rule:** Wrap callback APIs with both resolve and reject paths; guard async "load into current
state" with a generation check.

#### Reload over a handshake-once protocol by draining, then reconnecting

**Seen in:** nl-to-sql (on-premise agent)

**What happened:** The agent had to change its data sources without a restart, but the backend
accepts the source list only in the first `hello` message.

**Fix:** Swap the list at once for new requests; close removed sources after their last query; when
names or types change, wait until no query runs (at most 125 s), then reconnect with a new hello;
skip the reconnect if only a definition changed. A mutation ("always reconnect") passed at first, so
the test was tightened to watch the open connection for a close.

**Rule:** Drain in-flight work before reconnecting, and test "no extra reconnect" as well as
"reconnects".

### SQL engines, dialects and drivers

#### SQLite is lenient: run the same suite on a strict engine

**Seen in:** web-framework-port (several times)

**What happened:** Builder, schema, migration and pagination tests all passed on SQLite. Postgres
then revealed duplicate-column inserts, `timestamp(0)` vs `timestamp(6)`, SQLite-specific stored
text in assertions, `limit -1`, `insert or ignore`, and booleans and blobs in DDL.

**What's beneath:** SQLite has dynamic typing, stores dates as text and accepts many non-standard
forms. Tests written against it encode its quirks.

**Fix:** A throwaway `postgres:17` container on an unusual port, test bodies shared across drivers
and selected by env vars (tests skip when the URL is unset, and the skip is visible). A dialect
module for driver-specific SQL (`on conflict do nothing`, `truncate ... restart identity cascade`,
`ilike`). Keep two layers per feature: SQL-text tests per dialect (no server needed) and runtime
tests on every engine.

**Rule:** Never validate a SQL layer only on SQLite.

#### When a shared test fails on one engine, check the engine's semantics first

**Seen in:** web-framework-port (several times)

**What happened:** Shared tests failed on one engine only.

**What's beneath:** Documented differences: MySQL reports 2 affected rows for each row an upsert
updates. MySQL/MariaDB table names are case-sensitive on Linux. An `unsigned` column rejects -1
(error 1264) before a CHECK fires. MariaDB cannot drop an index a foreign key needs (1553). A
Postgres sequence does not advance past an explicit `id = 1`, so the next insert reuses 1. MySQL has
no `RETURNING` (MariaDB does). In SQLite, only a column declared exactly `INTEGER PRIMARY KEY`
aliases the rowid; `BIGINT PRIMARY KEY` does not, so `last_insert_rowid()` returns the hidden rowid.

**Fix:** Make expectations driver-aware where upstream documents the difference; get ids from
`insertGetId`, never hard-code them; write text literals as `_utf8mb4 X'..'` so no quoting mode can
break them.

**Rule:** Before changing code for a one-engine failure, check whether the engines differ and whether
upstream documents it.

#### When porting off MariaDB, match the reference's comparison semantics

**Seen in:** erp-port (ERPNext port)

**What happened:** Schedule III rows filter accounts with `like "Salary"` (no `%`); the port matched
different rows from ERPNext.

**What's beneath:** MariaDB's default collation is case-insensitive, and `LIKE` without wildcards is
a case-insensitive equality. Frappe stores many empty fields as `''`, not NULL. Postgres is
case-sensitive and keeps NULL and `''` apart. Claude confirmed with `information_schema.columns` and
counted NULL vs `''` per column on the reference.

**Fix:** The Go filter matcher compares case-insensitively and treats empty like MariaDB does.

**Rule:** Parity is defined by the reference's observable behaviour, including its database's
collation, NULL handling and LIKE semantics.

#### Postgres types each bind parameter once, from its use

**Seen in:** a regulated client app (twice)

**What happened:** (1) A list endpoint returned 500 only when no state filter was given:
"could not determine data type of parameter $2". (2) A CTE used `$1` for a `text` column and a `uuid`
column: `column "ticket_id" is of type uuid but expression is of type text (SQLSTATE 42804)`.

**What's beneath:** With the extended protocol, Postgres infers each parameter's type from where it
appears. An unused parameter has no type, so prepare fails. A parameter used in two places gets one
type, from its first inferred use.

**Fix:** Build the args list together with the clauses so only used args are sent, or cast
explicitly (`$2::timestamptz`, `$1::uuid`).

**Rule:** In dynamic SQL, append each arg with the clause that uses it; cast parameters reused across
differently typed columns.

#### Escape LIKE wildcards even with bind parameters

**Seen in:** a regulated client app, code-agent (pg_trgm code search)

**What happened:** A search for `100%A` matched "Valve 100 A seat".

**What's beneath:** Binding prevents SQL injection, not pattern injection: LIKE still interprets `%`,
`_` and `\` in the bound string. Users can also craft expensive patterns.

**Fix:**
```go
esc := strings.NewReplacer(`\`, `\\`, `%`, `\%`, `_`, `\_`).Replace(q)
// ... WHERE body ILIKE '%' || $1 || '%'
```
For code search, a GIN trigram index (`gin_trgm_ops`) makes `ILIKE '%term%'` fast. Put the access
rule inside the WHERE clause, bound the term length, the result count and `statement_timeout`, and
return the same answer for "no access" and "does not exist". Check index use with
`SET enable_seqscan = off; EXPLAIN ...`, since the planner prefers a sequential scan on tiny test
tables. Prove the escape test can fail by removing the escaping temporarily.

**Rule:** Wildcard-escape every user string that goes into LIKE/ILIKE, and filter authorisation in
the query, never after it.

#### Deny rules AND with the whole result; allow rules OR together

**Seen in:** erp-port (row-level permissions)

**What happened:** A "hide items reserved for other customers" condition was added to the list the
row-restriction builder ORs with share grants.

**What's beneath:** Visibility was `(own conditions) OR (share grants)`. A deny inside that list is
OR-ed with the grants, so a shared item came back. Also `NULL <> ALL(...)` is NULL, which filters the
row out unexpectedly.

**Fix:** A separate `nots` list appended as `AND` after the grants:
`AND COALESCE("item_code"::text, '') <> ALL($n)`.

**Rule:** In permission SQL, keep allow and deny predicates in separate lists; `(A OR G) AND NOT X`.

**Working with the LLM:** Claude caught this by re-reading how grants combine. On any visibility
change, ask "how does this interact with sharing and grants?".

#### Qualify columns once queries can join

**Seen in:** web-framework-port

**What happened:** `HasManyThrough` and `ofMany` tests failed with ambiguous column errors once an
intermediate table was joined.

**Fix:** `Model.col` qualifies with the table; a separate bare-name accessor serves aliases and JSON
keys. Rerun the full matrix.

**Rule:** ORM-generated SQL always qualifies columns.

#### `ON CONFLICT (cols)` needs a matching UNIQUE index, and "accepted" is not "stored"

**Seen in:** obs-saas

**What happened:** An ingest API returned `{"accepted":6}`, but the tables had 0 rows. After the
first fix, the worker logged `there is no unique or exclusion constraint matching the ON CONFLICT specification`.

**What's beneath:** (1) BullMQ uses `:` as its Redis key separator and does not allow custom job ids
containing `:`, so `jobId: "error:<id>"` jobs were never processable, after the handler had already
answered. (2) Postgres needs a unique index or constraint that exactly matches the conflict target;
`(project_id, fingerprint)` was a plain index.

**Fix:** `jobId: "error-<id>"`. A migration that first merges existing duplicates, then creates the
unique index (building it on duplicated data would fail). Test it on a database with planted
duplicates. Review what the generator added.

**Rule:** End-to-end tests assert rows in the final store, not the HTTP status.

**Working with the LLM:** Claude said "Zero rows, even though Obs-saas returned accepted.
Investigating before trusting that response." That is the right reflex.

#### Values change type when they come back from the database

**Seen in:** erp-port (several times), site-rebuild (Rust), obs-saas (drizzle jsonb; see chapter 08)

**What happened:** (1) `panic: interface conversion: interface {} is string, not float64` reading
`net_pay`. (2) Saving a bank balance twice on the same date created a duplicate. (3) Every scheduled
job failed with `unknown variant "\"warmup_tick\""`.

**What's beneath:** (1) Stored decimals came back as text. (2) A fresh document holds a date as a
string, but the driver scans `date` columns into `time.Time`; the generic `getStr` returned "" for
it, so "update if exists" never matched. (3) `.bind(&v["kind"])` bound a `serde_json::Value`, which
sqlx always encodes as JSON, so the column held the quotes.

**Fix:** Type-switching normalisers (`case time.Time: return t.Format("2006-01-02")`), the existing
`getFloat`/`getDate` helpers, and `.bind(v["kind"].as_str())`. Test the second save, not only the
first.

**Rule:** In dynamic document maps, compare dates, numbers and decimals only through a normaliser;
never bind a JSON value into a text column.

#### A sqlx helper that runs several queries in a transaction takes `&mut PgConnection`

**Seen in:** collab-notes (Rust)

**What happened:** `save_version<E: PgExecutor<'e> + Copy>(db: E)` called with `&mut *tx` failed:
`the trait bound '&mut PgConnection: Copy' is not satisfied`.

**What's beneath:** The `Copy` bound let the function use `db` several times, which works for
`&PgPool`. A `&mut` reference can never be `Copy` (that would allow two live mutable borrows), and a
generic executor value cannot be reborrowed per query.

**Fix:** `db: &mut sqlx::PgConnection`, passing `&mut *db` to each query; call with `&mut tx`.

**Rule:** Multi-query helpers that must work inside transactions take `&mut PgConnection`.

#### Pin the OS variant when changing a database image over an existing volume

**Seen in:** code-agent

**What happened:** Switching `postgres:17` to `pgvector/pgvector:pg17` over the same data volume
logged a collation version mismatch.

**What's beneath:** The pgvector tag was Debian bookworm, `postgres:17` was trixie. Different glibc
versions sort text differently, which can silently corrupt text indexes.

**Fix:** `pgvector/pgvector:pg17-trixie` (checked with `ldd --version` in the image) and
`REINDEX DATABASE`, since the database briefly ran on the other glibc.

**Rule:** Same data volume, same OS and glibc; if it ever differed, reindex.

#### Test wire-protocol clients against the real server defaults

**Seen in:** web-framework-port (native MySQL and TLS clients)

**What happened:** A native MySQL client passed on MariaDB 11.8 but failed on `mysql:8.4`. After
adding TLS with `prefer` as default, MySQL/MariaDB connections failed with `TlsUnexpectedMessage`,
and test runtime doubled from 29 s to 59 s.

**What's beneath:** MySQL 8's default `caching_sha2_password` has a fast path (hash cached) and a
full-auth path on a cold cache. Without TLS, full auth requests the server's RSA key and sends the
password XOR the scramble, encrypted with RSA-OAEP. MariaDB defaults to `mysql_native_password`, so
it never exercises this. Both servers send a TLS `CertificateRequest`, which Zig's std TLS client
cannot answer, so every `prefer` connection failed a handshake and reconnected in plaintext.

**Fix:** Implement OAEP and test with `docker restart` to clear the auth cache. On `prefer`, fall
back and let the pool remember the fallback (runtime 4 s). For client certificates, vendor the std
TLS client and test TLS 1.2 and 1.3 with `openssl s_server -Verify 1 -tls1_2`. Verify claims about
server behaviour with `openssl s_client -starttls mysql` before documenting them. A new test silently
skipped because its env var was not in build.zig's forwarded list; watch the skipped count.

**Rule:** Test clients against MySQL 8+ with a cold auth cache, cache opportunistic-TLS fallbacks,
and treat a skipped test as unverified.

**Working with the LLM:** Claude flagged "so far is an inference" and verified it with openssl
before writing docs.

#### Porting to Zig: errors carry no payload, streams become callbacks, closed sets become unions

**Seen in:** web-framework-port (error messages: many times)

**What happened:** Failures reached users as bare error names; the failed-jobs table stored only
`@errorName(err)`. Upstream's async row stream had no Zig equivalent. A second queue driver (Redis)
arrived in code that called the database driver directly everywhere.

**What's beneath:** Zig error values are tags with no message. Zig has no async iterators. A
tagged union is simpler than a vtable when the set of backends is closed.

**Fix:** Every context (`Request`, job attempt, event context, db scope) has an optional
`error_message` slot that failing code fills (`arena.dupe`) before returning the error; top-level
handlers read it. Cursors hand each row to a callback, and `error.StopCursor` ends early. A small
`union(enum)` (database, redis) in front of the queue, added when the second backend arrived, with
existing tests green first.

**Rule:** Decide the error-message side channel early and test that user-visible failures include
the reason.

#### Prefer native implementations over shelling out to tools that may not exist

**Seen in:** web-framework-port (`schema:dump`)

**What happened:** Upstream calls `pg_dump`, `psql` and `mysqldump`; none were installed.

**Fix:** Dump SQLite from `sqlite_master` and MySQL with `SHOW CREATE TABLE` natively; keep
`pg_dump` for Postgres and test it through wrapper scripts that `docker exec` into the container.
Pass the password in the environment (not argv) and use 0600 temp files. Round-trip tests use
separate source and target databases.

**Rule:** Check `command -v` for every tool a feature shells out to before porting it.

### Schema, migrations, patches and seeds

#### Read generated migrations as code

**Seen in:** course-videos (drizzle-kit, SQLite), obs-saas (drizzle-kit, Postgres)

**What happened:** A regenerated migration emitted
`ALTER TABLE cards ADD assignee_id text REFERENCES users(id);` without the `ON DELETE SET NULL` the
schema declared. Earlier, `NOT NULL constraint failed: workspaces.created_by` came from an old
migration that still created a column removed from the schema. In obs-saas the generator also added
an unrelated `ON DELETE CASCADE`.

**What's beneath:** SQLite cannot add a foreign-key action with a normal ALTER, and the generator's
ALTER path dropped it. Migrations are files; a stale one keeps old columns alive in every fresh
database. The database enforces the SQL, not `schema.ts`.

**Fix:** Hand-edit with a comment (`-- Edited by hand: drizzle-kit left out the ON DELETE rule`), and
grep every migration for each FK action and NOT NULL the schema declares.

**Rule:** Review generated migrations line by line against the schema.

#### Prove a migration reverses, and look up constraint names in the catalog

**Seen in:** a regulated client app (twice for constraint names)

**What happened:** A new migration with holds, an audit chain and discrepancies had to go in with no
host `psql`. Adding states to `tickets.state` meant replacing an inline CHECK.

**What's beneath:** An inline CHECK gets a default name (`<table>_<column>_check`). Guessing it wrong
makes the down migration fail when you need it most.

**Fix:** Run up, down, up against the test database using the container's client
(`docker exec -i <pg> psql ...`) and check `schema_migrations`. Read
`SELECT conname FROM pg_constraint WHERE conrelid = 'tickets'::regclass AND contype = 'c'`.

**Rule:** Execute every down migration once before commit; name constraints explicitly.

#### Editing a migration that already ran leaves that database behind

**Seen in:** a regulated client app, erp-port (patch IDs)

**What happened:** A trigger was appended to an unmerged migration that the dev database had already
applied, so `make migrate` saw nothing new and dev lacked the trigger. In erp-port, Claude renamed
patch IDs after an unpushed commit had already recorded them in the test database.

**What's beneath:** Migrators remember IDs, not content. Fresh test databases get the new version;
long-lived ones do not. A renamed ID looks like a new patch.

**Fix:** Apply the appended section by hand and confirm in `pg_trigger`, or reset that database.
Clear stale log rows after a rename (an independent reviewer caught it).

**Rule:** Never edit a merged or deployed migration or rename a patch ID that any database has run.

#### Separate data patches from schema sync, and order renames before the sync

**Seen in:** erp-port (several times)

**What happened:** Five backfills ran by hand at every boot. Later, three DocTypes had to be renamed
(`Subscription` -> `Product Subscription` and so on).

**What's beneath:** Schema sync only adds columns and widens text. Running backfills at every start
is slow and safe only if each one is idempotent forever. A metadata-driven sync creates a table for
every DocType it sees, so renaming metadata before moving the data creates an empty new table and
orphans the old one. Other tables also store the DocType name as text.

**Fix:** An ordered, logged patch list (`patch_log`), each patch run once per site, some before and
some after schema sync; production refuses to boot with a pending patch. The rename: a before-sync
patch renames tables and indexes (and refuses if both old and new exist), an after-sync patch updates
every row that names the old DocType. Test on a scratch copy
(`CREATE DATABASE x TEMPLATE <test db>`).

**Rule:** One-off data fixes go in an ordered, logged patch list, never in the boot path; a rename
moves data before the sync and sweeps text references after it.

**Working with the LLM:** Claude flagged clearly that it had to edit a shipped patch and why.
Surfacing rule exceptions is what you want.

#### Rebuilding a referenced SQLite table needs foreign keys off and a check before commit

**Seen in:** nl-to-sql

**What happened:** A migration that rebuilt `data_sources` to change its CHECK failed with
`FOREIGN KEY constraint failed (787)`, even with foreign keys deferred.

**What's beneath:** SQLite cannot alter a CHECK in place, so the table is recreated and the old one
dropped. Dropping a referenced table breaks enforced foreign keys. `PRAGMA foreign_keys` cannot
change inside a transaction, and the runner ran every migration in one.

**Fix:** The runner honours a marker comment: for that migration it turns foreign keys off outside
the transaction, runs it, and runs `PRAGMA foreign_key_check` before commit, rolling back on any
broken reference. Tests seed data at the previous version, migrate, and check nothing was lost; then
run on a copy of the real local database.

**Rule:** Support table rebuilds in the migration runner deliberately, and test migrations on seeded
data and a real copy.

#### Seeds must be idempotent, and must run on an empty database

**Seen in:** erp-port (several times)

**What happened:** On a brand-new database the seed failed in turn: Company before its currency,
`duplicate key value violates unique constraint "tabUOM_pkey"`, a tax template naming an account
that existed only because someone added it by hand to the old dev database, and
`Due Date cannot be before Posting Date`. A GST step appended rows, so a second run would duplicate.

**What's beneath:** The seed had only ever run on databases that already held data, and boot-time
installers now created records the seed also inserted.

**Fix:** Reorder, skip existing records, replace instead of append, compute dates from the right
base. Prove it: create a scratch database, run the seed twice (63/63 checks each time), compare
per-key aggregates with the dev database to show nothing else moved, drop the scratch database.
Reseed the real dev database only when the user says so.

**Rule:** Run every seed twice on a throwaway database before trusting it.

**Working with the LLM:** Claude would not reseed the dev database until the user said "reseed as
needed". Keep destructive commands behind explicit approval.

#### A reset or cleanup that bypasses the app's logic leaves broken invariants

**Seen in:** erp-port

**What happened:** 37 oracle failures appeared at once. After `seed -reset`, Installed Applications
showed 0 apps.

**What's beneath:** The E2E cleanup deleted companies with raw SQL, so Global Defaults still named a
deleted company; the app's delete path would have cleared it. The reset truncated tables but kept
`patch_log`, so the patch that records installed apps believed it had run.

**Fix:** Cleanup also repairs settings that point at deleted rows (or deletes through the app);
reset clears the patch log together with the data it describes.

**Rule:** When a whole batch of tests fails together, look for a dangling reference in settings
first; a reset resets the bookkeeping too.

#### Destructive cleanup backs up first and refuses an empty backup

**Seen in:** erp-port (several times)

**What happened:** E2E runs create tagged companies with documents on the dev database.

**Fix:** The cleanup script counts matches and exits on none, runs `pg_dump -Fc` to a timestamped
file and refuses to delete if it is empty, then deletes in one transaction every row naming the test
company. Each new test entity follows the tag pattern, and the script learns each pattern.

**Rule:** Test data on a shared database needs a unique tag, a cleanup that knows every pattern, and
a backup before delete.

#### Answer questions about old data from a scratch restore

**Seen in:** erp-port

**What happened:** Queries failed with `relation "tabFiscal Year" does not exist`: the Docker volume
had been removed and Postgres had started on a new empty one.

**Fix:** `createdb x_inspect && pg_restore -d x_inspect --no-owner < backups/<latest>.dump`, answer
from it, and tell the user the live database was empty and nothing was overwritten. Use the
container's client when the host has none.

**Rule:** Never restore over a live database to answer a question.

#### A stored `false` is ambiguous without a settings version

**Seen in:** paint-app, erp-port

**What happened:** A new default-on setting was added next to an earlier default flip. In erp-port a
new "Send Email" switch defaulted on.

**What's beneath:** If the app persists the whole settings object, a stored `false` may be an old
default nobody touched or a deliberate choice. Only a version key tells them apart. Schema sync may
not give existing rows the new default.

**Fix:** Bump `SETTINGS_VERSION` and pin the migration with unit tests. In erp-port, a data patch set
the default on existing rows with an uncapped query (not a list call with a limit).

**Rule:** Version persisted settings; a changed default needs a migration and a test.

#### Choose the persistent data model before users arrive

**Seen in:** paint-app (vector groups), crm-saas (config inheritance)

**What happened:** For groups and clipping masks, Claude's draft proposed a flat list (cheaper). The
user asked how other editors do it and whether a tree could come later, then chose a tree now,
because about 100 users would arrive in January. In crm-saas, a live system with thousands of
projects resolved config as "first document found", so a lower level replaced the whole list.

**What's beneath:** Format migrations are cheap before user data exists and expensive after; older
app versions opening newer files are the real limit. Snapshot-copy overrides freeze the parent at
save time: new global keys never reach a level that saved a copy.

**Fix:** paint-app: a tree, matching SVG `<g>`/`<clipPath>`, at 2 to 3 times the work. crm-saas: a
per-key resolver with explicit inherit/on/off, where an existing full copy means "override every
key", so old data resolves exactly as before. Each visible behaviour change ships as its own switch,
after a read-only audit counting affected records.

**Rule:** Ask "when does this become expensive to change?" and decide before then; migrate live
semantics with a resolver whose output equals the old output for existing data.

**Working with the LLM:** The model's first draft optimised for implementation effort. Ask it to
list the cost of migrating later in the first proposal.

#### Model CRDT data so concurrent edits never need bulk rewrites

**Seen in:** collab-notes

**What happened:** Notion-style databases on Yjs: a database doc holds fields, rows and views, each
row its own doc. Bugs along the way: `addView` copied its column order from itself; views created in
the same millisecond had no stable order; option ids showed as raw UUIDs after a type change.

**What's beneath:** Rewriting every cell on a field type change races with other devices and loses
data when switching back. Ordering lists miss items added concurrently. Ids created independently on
two devices for the same logical object collide or duplicate.

**Fix:** Store raw cells and interpret through the current field type on read. `fieldOrder(view)`
appends fields missing from the stored order. Sort with a tiebreak (position, then id). Row body id
is `uuidv5(rowId, NAMESPACE)`, the same on every device. Test two devices with
`Y.applyUpdate(b, Y.encodeStateAsUpdate(a))`.

**Rule:** In CRDT schemas, interpret on read, treat stored orders as hints and append the unknown,
and derive shared ids from stable names.

#### Fractional position keys: reorder by writing one row

**Seen in:** course-videos (kanban tutorial)

**What's beneath:** Integer positions force renumbering every row after the insertion point: many
writes, many live events, conflicts. Between any two distinct strings you can always find another by
extending the length.

**Fix:** `position` as a base-62 string; `between(a, b)` returns a key strictly between neighbours
(null = open end) and throws if `a >= b`; a move updates one row. `ORDER BY position` with binary
collation, so the database orders exactly as the JS comparison does.

**Rule:** User-ordered, concurrently edited lists use fractional keys.

#### Build a tutorial's final app first, then cut it backwards

**Seen in:** course-videos (7-episode build-along)

**What's beneath:** Removing code from a working app keeps every remaining interface intact. Writing
forward lets later design changes ripple back.

**Fix:** `STEPS.md` with cut boundaries; copy `app` to `ep06`, remove features for `ep05`, and so on.
The schema grows by one migration per episode; a column that forced the wrong order was dropped.
Type-check every state.

**Rule:** Derive steps from a tested final state; each step type-checks and runs on its own.

#### A build-time directory scan must declare the directory as an input

**Seen in:** web-framework-port

**What happened:** A new migration file was added, but `migrate` on the real binary ran only the
first one. `grep -a -c create_cache_table zig-out/bin/...` returned 0, and the test step showed
`cached`.

**What's beneath:** build.zig generated `all_migrations.zig` by listing a directory at configure
time. The build runner caches the configure phase and reruns it only when `build.zig` changes.

**Fix:** `b.dependOnDirectoryContents(...)` for every directory a generator lists; verify with a real
`migrate` run (2 of 2).

**Rule:** After adding a file to a generated index, check the artefact, not a possibly cached green
step; run the suite before committing.

### Test infrastructure

#### A test run against a dead dependency proves nothing

**Seen in:** erp-port (several times), a regulated client app (many times)

**What happened:** The morning after an overnight build, a frontend leak check "ran" while every API
call failed with `connection refused`: the disk had filled at 00:40 UTC and Postgres had exited. A
week later the test database container did not exist at all. Elsewhere, Postgres went into recovery
mid-run with the disk at 99%.

**What's beneath:** A memory check still produces numbers against an app that shows errors. A full
disk stops Postgres; reading its log tells "crashed from full disk" (safe to restart once space is
freed) apart from corruption.

**Fix:** Say "this run proves nothing". Read the container log, check `df -h`, restart, wait for WAL
recovery (`until pg_isready ...`), check the data, rerun. Run gates that do not need the database
while waiting.

**Rule:** Before trusting a suite, hit one real endpoint that touches the database; harnesses fail
fast on an unhealthy backend.

#### Per-test databases leak when runs crash: sweep them at start

**Seen in:** a regulated client app (several times: third, fourth and fifth Postgres crashes)

**What happened:** `FATAL: the database system is in recovery mode (SQLSTATE 57P03)`. 128 leftover
`app_t_*` databases used about 1 GB on a nearly full disk.

**What's beneath:** Each test creates a database and drops it in cleanup. A crashed run skips
cleanup, orphans pile up, the disk fills, and the next crash becomes more likely: a feedback loop.
Too much parallelism (packages x `t.Parallel()` x CREATE/DROP DATABASE) also overloaded the
container, with `canceling statement due to user request` on `DROP DATABASE ... WITH (FORCE)` just
before a crash.

**Fix:** While nothing runs, drop only exact matches:
```bash
for d in $(psql -Atc "select datname from pg_database where datname ~ '^app_t_[0-9a-f]+$'"); do
  psql -qc "DROP DATABASE \"$d\" WITH (FORCE)"; done
```
Add a sweep at test start-up. Limit concurrency: `go test -race -count=1 -p 2 -parallel 2 ./...`
(`-p` limits packages, `-parallel` limits parallel tests within one).

**Rule:** Ephemeral test resources need a sweeper that runs at start; size test concurrency to the
shared infrastructure.

**Working with the LLM:** Earlier occurrences were "rerun and move on"; the model escalated only on
the third. Instruct: on the second recurrence, investigate.

#### Do not restart the dev stack while a suite uses the same database

**Seen in:** erp-port (several times), collab-docs (several times)

**What happened:** Tests failed with `driver: bad connection` and
`FATAL: the database system is shutting down`: a version bump ran `dev-stop.sh && dev-start.sh` while
the Go suite ran in the background. In collab-docs, three search tests failed in the full suite and
passed alone, because the running dev server's compactor and indexer worked on the same database.

**What's beneath:** Shared infrastructure couples unrelated processes. Assertions like "something was
compacted" also depend on timing.

**Fix:** Order restarts before suites; give the test database its own container. Stop dev servers
before suites. In tests, drive background passes to quiescence with one helper and assert end states
("no pending updates"). Confirm with several consecutive green runs. Count connection errors
(`grep -c "shutting down\|bad connection"`) and rerun only affected packages.

**Rule:** Isolate the test database from dev processes, and assert end states, not "work happened".

#### A failure that reproduces is real until proven otherwise

**Seen in:** browser-tools (several times), hobby-os (screenshot diff)

**What happened:** A verify run failed again with "Failed to fetch dynamically imported module",
though every module served 200. A pixel-diff check failed with "83 pixels changed outside the cursor".

**What's beneath:** The verify harness ran `Promise.all` over pages, so parallel first compiles
overloaded the dev server. The panel's network icon changed between the two screenshots.

**Fix:** Narrow the cause: alone vs parallel, browser console vs harness. Wait for `network:
connected` (and other async state) before a pixel diff, or mask those regions. Record a known flake
in the todo list with its cause.

**Rule:** Escalate from "cold start" to "real" when a failure repeats; then isolate it.

#### Feed new infrastructure one success and one failure

**Seen in:** a scheduler project, web-framework-port, nl-to-sql, zen-ui (parity checks)

**What happened:** A migration runner had only ever seen an empty folder. `db:seed` with a wrong URL
exited quietly while `migrate` reported the error. A new parity check could pass vacuously.

**Fix:** Write a throwaway good and a bad migration; confirm apply, skip on rerun, and a clear
failure with SQLSTATE; clean up. Smoke-test every CLI command with a broken config and require a
non-zero exit. For gate checks, mutate on purpose (delete a queued name, queue an already-ported one)
and confirm each fails with a clear message. Check free ports with `ss -ltn` first. Say explicitly
which scripts were never run (for example `.ps1` with no PowerShell available).

**Rule:** "Tests pass" on empty input proves little; prove each check can fail.

#### Make test databases reproducible: pinned images, hashed data, local secrets

**Seen in:** nl-to-sql

**What happened:** Integration tests needed Postgres, MySQL, SQL Server and later MongoDB with known
data.

**Fix:** Pin image patch tags; fetch the Chinook scripts at a tag and verify them against committed
SHA-256 hashes; random per-developer passwords in a gitignored `.env`; unusual ports bound to
localhost; a SELECT-only reader login per database. Write the check script first (red with 36
failures, then green) and reload from scratch once to prove it works. Derive the MongoDB sample from
Postgres and assert counts and totals match across engines.

**Rule:** Test fixtures are supply chain: pin and hash them, and write the check before the setup.

#### Know which database a command will touch

**Seen in:** a regulated client app (many times), zen-ui (CRM seed)

**What happened:** `psql: command not found`; then `docker ps | grep <project>` found nothing because the
container had a different name. Before seeding a CRM, unrelated containers were already running.

**Fix:** Get names from `docker ps --format '{{.Names}}'`. A one-line wrapper pinned to the dev
database (`docker exec -i <container> psql -U <user> -d <db> -At "$@"`) with a "local dev only"
comment. Before seeding, list databases and confirm the target does not exist yet.

**Rule:** Check "is there data I could destroy?" before any seed or reset.

### API, auth and security boundaries

#### Production 500 responses must not echo internal errors

**Seen in:** web-framework-port

**What happened:** A failed query stored
`no such column: missing (Connection: sqlite, Driver: SQLite, SQL: SELECT ...)` on the request, and
production 500 pages showed it.

**What's beneath:** A channel meant for user-facing 4xx messages ("Too Many Attempts.") was also
filled by internal failures.

**Fix:** Outside debug mode, drop the message for 5xx. The first fix also hid the 429 message, which
a test caught, so it was narrowed.

**Rule:** Any error channel that can carry internal text needs a test that production shows only a
generic message.

**Working with the LLM:** Claude spotted the leak while reading adjacent code and fixed it in its own
commit. Encourage separate commits for side findings.

#### Make the database enforce append-only audit logs

**Seen in:** a regulated client app, code-agent

**What happened:** A regulated context required an audit trail nobody can edit, and failed
e-signature attempts had to persist even if the guarded action rolled back.

**What's beneath:** "We never UPDATE" is a convention that any bug or ad-hoc SQL breaks. Postgres
checks "table is referenced by a foreign key" before TRUNCATE triggers fire, so adding an FK into the
audit table changed the error a guard test expected. A trigger also blocks legitimate writers you
forgot (a test that set a column directly).

**Fix:**
```sql
CREATE FUNCTION forbid_append_only_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP; END; $$;
CREATE TRIGGER audit_no_change BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION forbid_append_only_change();
CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_log
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_append_only_change();
```
Write audit rows in the same transaction as the change; write failed signatures in a separate
committed write. Take the signer from the session, never the request body. Before freezing a table,
grep every writer, including tests and seeds, and use column-level guards for fields that may change.
Test DELETE and TRUNCATE.

**Rule:** Invariants that must survive app bugs live in the schema, and tests attempt to break them.

#### Read-only access for LLM-generated SQL: privileges first, text guards second

**Seen in:** nl-to-sql (two adversarial review rounds)

**What happened:** The app runs LLM-generated SQL against customer databases. Its lexer-based guard
blocked known-bad words. Two reviewers found 8 high-severity bypasses, then 10 more, including:
SQL Server running `SELECT 1 COMMIT CREATE TABLE ...` without a semicolon, nested T-SQL comments,
MySQL `#` comments, Postgres `E''`, dollar and `U&` strings, a `--` comment ended by a bare `\r`,
`"pg_sleep"(10)` in quotes, `table_to_xml('public.payroll')`, and a connection string that re-enabled
multi-statement mode.

**What's beneath:** Every corner of a dialect the guard lexes differently from the server becomes a
bypass, because they read different SQL. The server's privilege system is enforced by the same
parser that runs the query.

**Fix:** Layers: an on-premise agent that dials out and keeps credentials; exactly one SELECT
statement; a read-only transaction that is rolled back, with row, size and time caps; and above all,
refuse to start a data source whose login can do more than read (Postgres role attributes, built-in
file and program roles, grants; MySQL grants through roles; SQL Server effective permissions, since
it has no read-only transaction). Pin the session settings that decide string lexing. Send no result
data to the LLM. Keep every bypass as a regression test. Read the Postgres schema from `pg_catalog`,
since `information_schema` hides constraints from SELECT-only logins. Before writing tests from a
security rule, check it against the real server: MongoDB's built-in `read` role includes
`changeStream`, so the agreed rule would have refused the recommended login.

**Rule:** Never make a text filter the primary defence against SQL the server will parse;
least-privilege logins come first, and each layer is tested by deliberately breaking it.

**Working with the LLM:** Reviewers told to assume the code is broken, writing about 75 throwaway
probe inputs, found far more than code reading. Ask them to look for over-refusals too.

#### Hand-rolled auth: revocable hashed sessions, argon2id, equal-cost paths, rate limits

**Seen in:** course-videos (auth episode with real attack scripts)

**What's beneath:** A signed cookie cannot be revoked. Raw session tokens in the database become live
sessions after a leak. Returning fast for unknown emails reveals which accounts exist by timing.
Without throttling, guessing is free.

**Fix:** A random token in an `HttpOnly; Secure; SameSite=Lax` cookie; store only `sha256(token)`
with `expiresAt`; logout deletes the row (the runner proved a copied cookie dies). Node's built-in
`crypto.argon2` with argon2id at the OWASP minimum (19 MiB, 2 iterations, parallelism 1). Verify
unknown emails against a decoy hash. A per-email failure limiter.

**Rule:** Rolled-your-own auth needs server-side revocable sessions, hashed tokens, constant work for
missing users and rate limits, each tested with an attack script.

**Working with the LLM:** The limiter broke the timing test after five tries; Claude switched to a
new unknown email per probe. It also checked the OWASP figure on the web before narrating it.

#### Rotating refresh tokens need a short reuse grace window

**Seen in:** collab-notes

**What happened:** In a two-device offline/reconnect test, `401 @ /api/auth/refresh` signed a device
out.

**What's beneath:** Each refresh revoked the old token. If the client lost the response (socket
closed, reload, two tabs), it held only a revoked token.

**Fix:** Accept a used token for 30 seconds after rotation (`used_at`); store tokens as hashes.

**Rule:** Design token rotation for lost responses and concurrent refreshes.

**Working with the LLM:** Unit tests missed it; a multi-context Playwright scenario with
`context.setOffline` found it.

#### Build email links from server config and distrust unverified credentials

**Seen in:** collab-notes

**What's beneath:** If a link's base URL comes from the request (`Origin`, `Host`, a body field), an
attacker can request a sign-in link for the victim that points to the attacker's site. Pre-hijacking:
an attacker registers the victim's email with a password before the victim does.

**Fix:** Build links from a configured app URL. Tokens are random, single-use, hashed and short-lived.
The first verification by magic link or invite wipes any password set before verification and
revokes sessions. Rate-limit sign-ins, emails and invites. Strip the token from the address bar on
read.

**Rule:** Never build security-sensitive URLs from request data.

#### Secure cookies on plain-http localhost work only in some browsers

**Seen in:** nl-to-sql

**What happened:** The user could not sign in to the dev UI, though a curl login succeeded.

**Fix:** Check the server first (curl through the proxy, lockout table, password length without
printing it). Then the client: exact host `http://localhost:5173` in Chrome, Edge or Firefox; Safari
and other hosts drop Secure cookies and silently bounce to sign-in.

**Rule:** Separate server side from browser side before guessing; show an error on a silent bounce.

#### Keep response shapes and error conventions uniform for one client

**Seen in:** a regulated client app (twice)

**What happened:** A new spec returned 422 for a bad `page_size` while every other spec used 400. A
`POST` returned an empty 201, but the frontend's `request()` parses every body as JSON.

**Fix:** `grep -rn "page_size" docs/specs/` and copy the convention (400 for query params, 422 for
body validation). Return the updated collection with the 201, in the same shape as GET.

**Rule:** Grep sibling endpoints before inventing a convention; mutations return what they changed.

#### Push invalidations over shared sockets and refetch through the authorised path

**Seen in:** collab-docs

**What happened:** Comments and the inbox were polled every 15 s.

**Fix:** A `Changed{topic}` frame sent only to sockets that may see the topic; clients refetch over
REST, so existing permission checks apply. The leader tab relays to other tabs; refetch after a
reconnect; keep slow polling as backup. Tests check that a socket without access hears nothing. Use
a high field number (15) for "unknown field" tests, since 9 would later be assigned.

**Rule:** Push "something changed", not data.

#### Streaming protocols need a terminal event

**Seen in:** code-agent

**What happened:** When the model failed mid-answer, partial text was lost.

**What's beneath:** A truncated stream looks complete unless the protocol has an explicit end.

**Fix:** The server flushes partial text and sends one generic `error` event. The client validates
each event with `z.discriminatedUnion("type", [sources, text, done, error])` and treats EOF without
`done` or `error` as failure.

**Rule:** Every stream ends with `done` or `error`; test a mid-stream failure.

#### An LLM gateway validates the model's tool calls on the way out

**Seen in:** code-agent

**What's beneath:** Model output is untrusted; prompt injection through repository content can steer
it. A tool call naming a tool never offered, or with malformed arguments, must not reach the
executor.

**Fix:** One module validates both directions: request limits (tool count, name charset, sizes) and
response checks (tool was offered, id well-formed, arguments a bounded JSON object). In streaming,
text deltas flow live, tool-call deltas are buffered until complete and validated. Negative tests
use names like `rm -rf /` and `../t`.

**Rule:** Validate model outputs against the same schema as inputs; buffer structured stream parts
until they can be validated.

#### When a change raises a limit, check every layer in front of it

**Seen in:** collab-docs

**What happened:** A release raised uploads to 100 MB; nginx's default `client_max_body_size` is 1 MB.

**Fix:** An "Upgrading" README section: back up first, new columns are added on start, set
`client_max_body_size 100m;`, the new env var is optional with a backward-compatible default.

**Rule:** Ship upgrade notes with every release that adds migrations, env vars or limits.

#### Integrate products with different stores through an optional API connector

**Seen in:** erp-port (with a Go + MongoDB PM/CRM product)

**What happened:** The user asked how to fold a separate product into the ERP "as an optional module".
An older plan assumed records the other product did not have, and the ERP accepted only browser
session cookies.

**Fix:** Keep both products separate; build a switchable connector with service-to-service API keys,
external-ID fields and phased sync. List explicit asks for the other team and decisions for the
owner.

**Rule:** Before planning an integration, survey both sides for the records flows start from, service
auth, outbound events and external IDs.

**Working with the LLM:** Claude ran a read-only survey subagent on the other repo in parallel and
corrected older docs that claimed features that did not exist.

#### Review a PR in an isolated worktree and reproduce every blocker

**Seen in:** nl-to-sql

**What happened:** A 64-file PR added CSV and Excel files as a data source in in-memory SQLite.

**Fix:** `git fetch origin <branch> && git worktree add tmp/pr3 FETCH_HEAD`; gates in the background;
read the security boundary first; probe tests reproduced both blockers (a file named `sqlite_*.csv`
fails the folder because SQLite reserves that prefix; one query could use gigabytes, fixed with
`sqlite.Limit`). List what was not run; post only after the owner approves.

**Rule:** Review in isolation, reproduce each blocker against real code, and state what you did not
run.

## Checklist
- Pass the transaction handle down; make "begin" join an existing transaction.
- Use savepoints for partial rollback; never open a second transaction from the pool.
- Move emails, jobs, index syncs and webhooks into after-commit hooks.
- Lock the shared parent row (in one global order) for every cross-row invariant.
- Grep every `FOR UPDATE/SHARE` before changing lock behaviour.
- Consume one-time tokens with an atomic remove.
- Begin SQLite write transactions IMMEDIATE.
- Run SQL tests on at least one strict engine besides SQLite.
- Build dynamic SQL args together with their clauses; cast reused parameters.
- Escape `\`, `%`, `_` in every user string used in LIKE/ILIKE.
- Put authorisation predicates in the query; deny rules AND with the whole result.
- Give every `ON CONFLICT` target a matching UNIQUE index; dedupe before creating it.
- Assert rows in the final store in end-to-end tests, not HTTP statuses.
- Normalise dates, decimals and JSON values read back from the database before comparing.
- Review generated migrations against the schema; run up, down, up before commit.
- Never edit a migration or patch ID that any shared database has run.
- Keep data patches in an ordered, logged list; move data before a schema sync on renames.
- Run every seed twice on a scratch database; compare aggregates with dev.
- Back up before destructive cleanup and refuse an empty backup.
- Check disk, container health and one real endpoint before trusting a suite.
- Sweep leaked per-test databases at start and limit test parallelism.
- Keep the test database separate from dev servers and restarts.
- Prove every new check can fail; smoke-test CLIs with a broken config.
- Enforce append-only and read-only in the database and the login's privileges.
- Return only generic messages for 5xx outside debug mode.

## Rules for CLAUDE.md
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
