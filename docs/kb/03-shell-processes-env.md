# 03 · Shell, processes and the dev environment

> This chapter covers the layer every coding agent works through: the shell, the processes it starts, the ports and files those processes hold, and the machine they share with other projects and other agent sessions.
>
> Most of the lessons here are not about any one language. They are about:
>
> - how a shell decides success
> - how a process is identified
> - how text passes through quoting layers
> - how long jobs outlive (or fail to outlive) the session that started them
>
> An LLM agent runs hundreds of shell commands a day. It is fast at writing them and weak at noticing when one lied. The single most repeated mistake in about 2,300 sessions, `pkill -f` killing the agent's own shell, appears in more than ten projects.
>
> If you understand the mechanisms below, you can read an agent's command and see the bug before it runs.

## Mental models

### 1. The agent's command is itself a process with a command line

The Bash tool does not type your command into a terminal. It runs something like
`bash -c '<your whole command string>'`. That `bash` process has a command line, visible in
`/proc/<pid>/cmdline` and to `ps`, `pgrep -f` and `pkill -f`. Every word you wrote is in it.

```
bash -c 'pkill -f "vite --port 5199"; bunx vite --port 5199 &'
   ^                 ^
   |                 pattern pkill searches for in every process's full command line
   this shell's own command line contains the same text, so it matches too
```

So any tool that matches on full command lines can find the shell that is running it. `pgrep -f`
then always finds "something", so a wait loop never ends. `pkill -f` sends SIGTERM to its own
parent shell, and the rest of the command never runs. The tool reports exit code 144 (or 143):
"killed by a signal". Identify processes by something your shell does not share: a saved PID,
the PID that owns a port, an exact process name (`pgrep -x`), or a completion marker in a log.

### 2. A pipeline reports the status of its last command

```
make test 2>&1 | tail -5 && git commit ...
   exit 2              exit 0
   \_____ pipeline status = 0 (tail's) _____/  -> commit runs
```

Without `set -o pipefail`, `$?` after `a | b` is `b`'s status. `tail`, `grep` and `head` decide
whether your gate passed. Three related traps:

- **SIGPIPE.** `head` and `grep -q` exit early and close the pipe. The writer gets SIGPIPE on its
  next write and dies with 141 (128 + 13). Under `pipefail` that turns a passing check into a
  failure. Without `pipefail` it silently truncates output.
- **grep's own status.** `grep` exits 1 when nothing matches, even with `-c`. A clean log ("0
  panics") looks like a failure when grep is the last command.
- **`;` versus `&&`.** `;` ignores status. `a; git commit` commits even when `a` failed.

The rule: run the thing you are measuring unpiped, into a log, and capture its status at once
(`cmd > log 2>&1; rc=$?`), or read `${PIPESTATUS[0]}`. Filter the log afterwards.

### 3. Exit codes are a small language

| Code | Meaning |
|---|---|
| 0 | success |
| 1 | general failure (also: grep found nothing) |
| 2 | misuse / syntax error (bash), Go panic exit |
| 126 | found but not executable |
| 127 | command not found (inside `make`: a missing program, not a code bug) |
| 128+N | killed by signal N: 130 = SIGINT, 137 = SIGKILL (often OOM or `docker stop` timeout), 141 = SIGPIPE, 143 = SIGTERM |

The tool's 144 is in the same family: the shell died from a signal. When you see 128+N, ask "who
sent signal N?" before asking "what is wrong with the code?".

### 4. Text passes through several parsers, and each one eats something

A line of code written by an agent through the shell can pass through: the outer shell, a heredoc,
a Python string literal, an f-string, `sh -c` inside `docker run`, and finally the target
language. Each layer has its own escapes.

```
cat > f.zig <<EOF      unquoted: shell expands $var, `cmd`, and \ escapes
cat > f.zig <<'EOF'    quoted:   bytes pass through verbatim, no escaping needed
python3 - <<'EOF'      shell is quiet, but Python's '...' still turns \\ into \  (use r'''...''')
f"...{x}..."           every { } is an expression: JSX and Go templates break it
sh -c '... # it's ...' an apostrophe in a "comment" ends the single-quoted string
. .env                 the file is shell code: X=Demo Admin runs the command "Admin"
```

Count the layers before you write. With a quoted heredoc there are none, so write the target
language exactly as it should appear. Better still, use the editor's Write tool for source files:
it has no layers.

### 5. "Something answered on the port" is not "my server answered"

A port has exactly one listener, but nothing says it is yours. The listener might be the old
build, another project's dev server, a wrapper's child, or a leftover from a benchmark. Health
probes and PID files can both point at the wrong process.

```
ground truth:   ss -ltnp 'sport = :9080'  ->  pid=4123
identity:       readlink /proc/4123/cwd        (which checkout?)
                ps -o lstart= -p 4123          (started before or after my change?)
                tr '\0' '\n' < /proc/4123/environ   (which settings?)
```

Before trusting any result from a local server, prove three things: the port is held by the
process you started, that process started after your last change, and it has the environment you
intended.

### 6. Process trees leak; groups and cgroups contain

`npm run dev`, `go run`, `npx` and `make` are wrappers. The process that owns the port is a child
or grandchild. Killing the wrapper's PID (`$!`) often leaves the child alive and the port busy.

```
setsid npm run dev        <- new session + process group, PGID = PID of npm
  └─ node vite.js         <- same PGID, owns :5173
kill -- -$PGID            <- signals the whole group
```

A process group covers normal children. A double-forked daemon can still escape it. Only a cgroup
(which every descendant inherits and cannot leave without privilege) reliably means "everything X
started". Also: PIDs are reused, so a PID file is only valid while its original process lives.
Store the start time with it.

### 7. A process inherits more than you think across fork and exec

Across `fork()` and `execve()` a child keeps: the signal mask, ignored signals, open file
descriptors without `O_CLOEXEC`, resource limits, cwd, umask, environment, and its session and
controlling terminal. A supervisor that blocks SIGTERM for its own `signalfd` creates children that
ignore SIGTERM. A server started from the wrong directory looks for its files in the wrong place.
A `systemd-run --user` unit starts from the user manager, not your shell, so it has neither your
cwd nor your `PATH`. Whenever a process runs "somewhere else" (a unit, a container, a detached
session), list what it inherits and pass the rest explicitly.

## Lessons

### Exit codes, pipelines and gates

#### A pipe into `tail`, `head` or `grep` decides whether your gate "passed"

**Seen in:** paint-app, hobby-os, hobby-os-zig, zig-guide, course-videos, a client project (across projects, many times)

**What happened:** `bun run test 2>&1 | tail -3 && bun run build && ... && git commit` ran the build, prerender and commit although the test script printed `error: script "test" exited with code 1`. In hobby-os, `make check 2>&1 | grep -E 'FAILED|warning'; ... && git commit` committed `36d6c32` while the theme test was red. `zig build test 2>&1 | tail -40` reported exit 0 while the output said `build.zig.zon:1:2: error: missing top-level 'fingerprint' field`. A Go demo runner piped each program into `head -4` and reported `exit 141` for programs that really exited 2.

**What's beneath:** A pipeline's status is its last stage's status unless `set -o pipefail` is on. `tail` always succeeds. `grep` succeeds whenever it matches, so a test that prints "FAILED" makes `grep FAILED` succeed. `head` closes the pipe after N lines, the writer dies of SIGPIPE (128+13 = 141), and the real exit code and the rest of the output (often the stack trace) are lost.

**Fix:** Run the gate unpiped into a log, record the status, then read the log.
```bash
make verify > build/verify.log 2>&1; rc=$?
echo "verify=$rc"; grep -E '^(PASS|FAIL)' build/verify.log | tail -20
[ "$rc" -eq 0 ] && git add -A && git commit -F msg.txt
# or, when you must pipe:
cmd 2>&1 | tee log | tail -5; echo "exit=${PIPESTATUS[0]}"
```

**Rule:** Never gate a commit or report a pass from the exit status of a pipeline; capture the measured command's own status.

**Working with the LLM:** Agents pipe output through `tail`/`grep` to save tokens, and that habit silently breaks gating. Ask for a single `make verify` (or equivalent) target and a guarded commit step. When the model writes `| tail -5; echo exit=$?`, point out that `$?` is tail's.

#### `;` after a gate commits anyway; only `&&` (or a checked variable) stops it

**Seen in:** nl-to-sql, hobby-os, zen-ui (several times)

**What happened:** `make backend-check ...; grep leftovers ...; git add ... && git commit` committed although `TestAUTH06_UserInputIsValidated` failed. The output showed both FAIL and the new commit hash.

**What's beneath:** `;` is a plain sequence. It ignores the previous status. Only `&&`, `set -e`, or an explicit test of `$?` makes a later step depend on an earlier one. In Python helper scripts, an `assert` stops only that Python process. The next shell step joined by `;` still runs.

**Fix:** `make check > log 2>&1; BC=$?` then `[ $BC -eq 0 ] && git commit ...`, or `set -e` at the top of a script. Amend an unpushed commit if a bad one slipped through.

**Rule:** Join dependent steps with `&&` or run them under `set -e`; never put a commit after `;`.

#### A "verification" grep can block the real check, or lie about an edit

**Seen in:** collab-notes, a client project (twice)

**What happened:** `sed -i '...Field ${db.fields.size + 1}...' Grid.tsx && grep -c 'Field ${db.fields.size + 1}' Grid.tsx && bun run check`. The grep counted 0, so the agent concluded the edit had failed, and the `&&` skipped the type check. In a client project, a grep for `SELECT $1::uuid` failed on quoting, so the agent believed sed had not applied, and its follow-up edit failed an assert because sed *had* applied.

**What's beneath:** In a regex, `$` is an end-of-line anchor and `{n}` is interval syntax, so literal code never matches. Inside double quotes the shell also expands `$1`. grep then exits 1 and the `&&` chain treats a reporting problem as a build failure.

**Fix:** Use `grep -F` (fixed strings) for code snippets, single-quote the pattern, and run independent checks with `;` so each one runs. Make edits with scripts that assert and fail loudly instead of verifying with a separate grep.

**Rule:** Grep code with `grep -F '...'`, and never let a diagnostic grep gate the build or test step in the same chain.

#### Diagnostic commands have their own exit codes: `grep -c` with zero matches, `tail -5 a b`

**Seen in:** hobby-os-zig (three times), zen-ui

**What happened:** Chained runs reported "exit 1" while every test passed. Causes: `grep -ci panic serial.log` exits 1 when it counts zero; `tail -5 f1 f2` is rejected ("option used in invalid context") because the old `-N` form does not work with several files; a gate loop ending in `[ $r -ne 0 ] && break` returns 1 when `$r` is 0.

**What's beneath:** The last command of a chain or script sets its status. `cond && action` returns the status of `cond` when `cond` is false. So a script ending in a false test "fails" on success.

**Fix:** `grep -c pat file || true`, `tail -n 5 f1 f2`, end loops with `if [ $r -ne 0 ]; then break; fi` or a final `true`. Capture each test's status in a variable right after it runs.

**Rule:** Never let a reporting command (grep, tail, a test) be the last thing that sets a script's status.

#### Under `set -o pipefail`, `grep -q` can fail a pipeline that matched

**Seen in:** hobby-os (classic, across projects)

**What happened:** A build check `nm -D --defined-only libgdk-3.so.0 | grep -q ' gdk_x11_get_default_xdisplay$' || fail` reported "GDK was built without its X11 back end" though the symbol was there. It took a 10-minute verify to find.

**What's beneath:** `grep -q` exits on the first match and closes the pipe. `nm` keeps writing, gets SIGPIPE and exits 141. With `pipefail`, any non-zero stage fails the pipeline.

**Fix:** `| grep 'pat' > /dev/null` (reads all input), or capture first: `syms=$(nm -D ...); grep -q 'pat' <<<"$syms"`.

**Rule:** In `pipefail` scripts, never put `grep -q`, `head` or another early-exiting reader after a producer whose status counts.

**Working with the LLM:** Test a new guard line once by hand on known-good input before it goes into a long pipeline.

#### Windows `cmd` expands `%VAR%` when it parses the line, not when it runs

**Seen in:** an RPA experiment (once)

**What happened:** A runner recorded exit codes with `cmd /c "$Command > out 2>&1 & echo %ERRORLEVEL% > done"` and always got the value from before the command ran.

**What's beneath:** cmd substitutes `%VAR%` for the whole line at parse time. Delayed expansion (`/V:ON` with `!VAR!`) substitutes at execution time.

**Fix:** `cmd /V:ON /c "... & echo !ERRORLEVEL! > done"`.

**Rule:** In one-line cmd chains, read changing variables as `!VAR!` under `/V:ON`.

### Finding and stopping processes

#### `pkill -f` and `pgrep -f` match the agent's own shell (exit 144, waits that never end)

**Seen in:** paint-app, web-framework-port, erp-port, zen-ui, browser-tools, nl-to-sql, collab-docs/collab-notes, hobby-os, hobby-os-zig, paint-native, an RPA experiment, code-agent, course-videos, tutorial-channel, a client project (the most repeated lesson in the corpus, 30+ times)

**What happened:** Two faces of one bug.
- Kills: `pkill -f "vite --port 5199"; bunx vite --port 5199 &` returned `Exit code 144` and nothing after the pkill ran. The same happened with `pkill -f "http.server 8766"`, `pkill -f "node server.js"`, `pkill -f target/debug/collab-docs-server; cargo build; nohup ./target/debug/collab-docs-server &`, and in one case with a heredoc that was supposed to write a fixed restart script.
- Waits: `until ! pgrep -f "cargo test -p paint-native-formats"; do sleep 3; done; cargo test -p paint-native-engine` never finished. The agent lost about 40 minutes and the user had to ask "Status?". An overnight render queue waiting on `pgrep -f "tools/make.mjs|tts.py courses"` never started its next job. `pgrep -af chrome | grep -c` returned 2 and looked like leaked browsers; one was the check itself.

**What's beneath:** `-f` matches against the full command line of every process the user owns (see mental model 1). The Bash tool runs your whole command as `bash -c '<string>'`, so that shell's argv contains the pattern. `pgrep` always finds it; `pkill` sends it SIGTERM (the tool reports 144; 128+N always means "killed by signal N"). The bracket trick (`pkill -f "[v]ite --port 5199"`) stops the *pattern* from matching itself, because the regex `[v]ite` matches "vite" but the literal text `[v]ite` does not. It does not help when the plain text appears elsewhere in the same command, for example in the restart step.

**Fix:** Identify the process by something the shell does not share.
```bash
# 1. save the PID when you start it
setsid node server.js > srv.log 2>&1 & echo $! > srv.pid
kill -- -"$(cat srv.pid)"
# 2. kill whatever owns the port
P=$(ss -ltnp 'sport = :4173' | grep -o 'pid=[0-9]*' | cut -d= -f2); [ -n "$P" ] && kill "$P"
# 3. exact process name (comm), never the argv
pkill -x collab-docs-server
# 4. wait on a marker or a PID, not a pattern
until grep -q '^EXIT' run.log; do sleep 5; done
until [ ! -d /proc/$PID ]; do sleep 5; done
```
If you must kill by pattern, do it in a tool call that contains nothing else, then verify with `ss -ltn`.

**Rule:** Never use `pkill -f`/`pgrep -f` in a command whose text contains the pattern; kill by saved PID, port owner, or `-x` name.

**Working with the LLM:** Claude diagnosed this correctly many times and then repeated it in the next phase or session. In-session understanding does not become habit. It stopped only where the rule was written into CLAUDE.md or a memory file. Also watch for the model blaming "heavy load" for a wait that never ends: check the waiting mechanism first.

#### `pkill -f <tool name>` kills every project's processes on a shared machine

**Seen in:** a client project, nl-to-sql, zen-ui, browser-tools (several times)

**What happened:** A cleanup ran `pkill -f "vite"`. It stopped Vite servers belonging to paint-app and erp-port, which other agent sessions were using. Later those sessions failed with `Port 5199 is already in use` against a stand-in the agent had started.

**What's beneath:** `pkill -f` targets every process of the user whose command line matches. On a developer machine that includes other repos, other agent sessions and the user's own work.

**Fix:** Kill only what you started (saved PID or process group), or check ownership first (`readlink /proc/<pid>/cwd` must be inside this repo). The agent restarted the two servers on their original ports, told the other sessions through `SendMessage`, and reported it.

**Rule:** Never kill by a generic tool name; kill only processes you can prove you started.

**Working with the LLM:** Owning up, restoring collateral damage and reporting it is the behaviour to expect and to praise.

#### `$!` is often a wrapper, so the PID file points at the wrong process

**Seen in:** erp-port, a client project, an RPA experiment, code-agent, paint-app (several times)

**What happened:** A restart script printed "ready" but the log said `bind: address already in use`. The PID file held the launcher's PID, so `kill $(cat pidfile)` killed nothing, and the readiness probe answered from the old backend. Elsewhere `npx vite preview & PID=$!; kill $PID` killed only the npx wrapper; node kept port 4173 and the next run hit "BUSY".

**What's beneath:** `npm`, `npx`, `go run`, `make`, subshells and `setsid` (without `-f`) start the real server as a child. Signals to the parent are not always forwarded. `$!` is the PID of what the shell started, not of what listens.

**Fix:** Start the real binary directly (`node node_modules/vite/bin/vite.js`, a built Go binary instead of `go run`), or start a process group (`setsid`) and kill the group (`kill -TERM -- -$PGID`). After stopping, wait until the port is free.

**Rule:** A PID file must name the server process (or its group), and a stop must end with a check that the port is free.

#### Store a second identity with every PID, because PIDs are reused

**Seen in:** code-agent, an RPA experiment (once each, flagged by a security review)

**What happened:** A security review pointed out that a stale PID file could make `dev-stop` kill an unrelated process that later received the same PID.

**What's beneath:** The kernel recycles PIDs. A PID names a process only while that process lives. PID plus start time (or PID plus command line) is unique.

**Fix:** Write `pid` and `ps -o lstart= -p $pid` to the file; before killing, compare the current start time. Tested by planting a PID file that pointed at an unrelated `sleep 300`: it was left alone.

**Rule:** Stop scripts verify the process identity (start time or command line) before they signal a PID from a file.

#### Check who owns a port before you use it or kill it

**Seen in:** browser-tools, zen-ui, crm-saas, nl-to-sql, course-videos (several times)

**What happened:** The agent assumed the server on :5173 was Browser-tools; it was a client project's frontend. A throwaway `http.server` on 5393 failed to bind silently, and the browser hit paint-app's dev server instead. A `stop-dev.sh` that killed by port would also have killed other projects on :3000.

**What's beneath:** Ports are global to the machine. The process on a port may belong to another checkout. `/proc/<pid>/cwd` shows which directory launched it, even when its command line is unhelpful.

**Fix:**
```bash
pid=$(ss -ltnp 'sport = :3000' | grep -o 'pid=[0-9]*' | cut -d= -f2)
case "$(readlink /proc/$pid/cwd)" in "$REPO"/*) kill "$pid";; *) echo "foreign: $pid, skipping";; esac
```
Use unusual ports (for example 47613+) for your own throwaway servers, start Vite with `--strictPort` so a busy port fails loudly, and test the ownership check in isolation before running a destructive script.

**Rule:** Before using or killing a port's listener, confirm its cwd or command line belongs to this repo.

#### Start servers in their own process group and stop only that group

**Seen in:** a client project, paint-app, erp-port (several times)

**What happened:** Servers started with plain `&` inside a tool call died or were reaped when the call ended, and a Playwright test timed out against a dead server. Elsewhere `npm run dev` children survived a stop.

**What's beneath:** A background job belongs to the tool shell's process group and session. `setsid` gives it a new session and group, so it survives the call and can be signalled as a unit.

**Fix:** `setsid -f make dev > dev.log 2>&1`, record the PGID, stop with `kill -- -<PGID>`. For an agent, the harness's `run_in_background` is often the better owner (see long jobs below).

**Rule:** Long-running dev servers get their own process group; stop them by group, never by pattern.

### Dev servers, readiness and stale processes

#### After a backend change, prove the running process contains it

**Seen in:** erp-port, a client project (several times)

**What happened:** After rewriting the totals calculation, new test cases still showed the old behaviour: no discount, no inclusive tax. The restart script had not replaced the process. In a client project the browser still got `not_authorised: null` after a fix that passed its test, because the API was a `go run` started before the fix.

**What's beneath:** `go run` and most compiled servers do not reload. A restart can fail quietly (port still held, PID file wrong) and the old process keeps answering. Timestamps with one-second granularity can also make an edit and a rebuild in the same second look "not stale".

**Fix:**
```bash
ss -ltnpH 'sport = :9080'                          # who holds the port
ps -o pid,pgid,lstart,cmd -p <pid>                 # started before or after my commit?
strings /proc/<pid>/exe | grep -c '<new error text>'   # does the binary contain my change?
```
Then kill the group, wait for the port to free, restart, and wait on `/health` or `/readyz`.

**Rule:** When results look like the old code, compare the server's start time and binary with your last change before debugging the code.

#### Wait for real readiness, not for a fixed sleep, a log line or "container Up"

**Seen in:** web-framework-port, crm-saas, zig-guide, a client project (several times)

**What happened:** `curl` returned `000` right after starting a server; it looked as if the server had crashed, but it had not bound the port yet. An `until grep Local log` loop never ended because this Astro version runs dev as a background daemon and never prints the banner. A Go API failed against MongoDB because the container was "Up" but not accepting connections.

**What's beneath:** Starting a process, binding a port, and being ready to serve are three different moments. Log text is a weak signal: formats change and some tools daemonize. `000` from curl means "no HTTP response", not "server returned an error".

**Fix:** Poll the observable service with a bounded loop.
```bash
for i in $(seq 1 60); do
  [ "$(curl -s -o /dev/null -w '%{http_code}' localhost:8080/up)" = 200 ] && break; sleep 0.5
done
docker compose exec -T mongodb mongosh --quiet --eval 'db.runCommand({ping:1}).ok'
```
Check whether the port is already busy before you start, and reuse a server that is already yours.

**Rule:** Wait on the operation you need (an HTTP 200, a DB ping) in a bounded loop.

#### A readiness probe can be answered by another app on the same port

**Seen in:** nl-to-sql (twice), a benchmark in course-videos

**What happened:** Another app held 5173. Vite failed with "Port 5173 is already in use", but `dev-start` printed "running at http://localhost:5173" because the probe got a reply from the other app. In a benchmark recording, the slow v0 and the fast v4 both measured about 3,000 req/s: a v4 server left over from a manual test still held 8080, every new server failed to bind with its error sent to `2>/dev/null`, and every load test hit the leftover.

**What's beneath:** A probe that asks "does the port answer?" cannot tell whose answer it got. Discarding stderr hides the one line that explains the failure.

**Fix:** `strictPort` in `vite.config.ts`, a configurable port, refuse to start if the port is taken, and confirm identity (the PID you started, a version endpoint, or the port Vite printed in its own log). Never discard a server's stderr.

**Rule:** A readiness check confirms both "ready" and "mine".

**Working with the LLM:** In the benchmark case the model said plainly that the run was void and which earlier numbers were still valid. That is the right reaction to steer for.

#### Restart a service with the environment its start script uses, not from memory

**Seen in:** erp-port, collab-notes (twice)

**What happened:** A hand restart of the backend used guessed values for the port and the CORS origin. The frontend actually ran on 9273, so CORS would fail; it took three restarts.

**What's beneath:** Dev stacks are wired by environment variables. A reconstructed command misses or mistypes one, and the symptom (CORS error, wrong DB) appears far from the cause.

**Fix:** `grep` the canonical start script for each variable, or read the running process's environment from `/proc/<pid>/environ`. Better: keep a `restart-backend.sh` that restarts only that component with the same env.

**Rule:** Restart components with a script or the captured environment, never with remembered values.

#### Paired start and stop scripts must be symmetric, idempotent and scoped

**Seen in:** crm-saas, erp-port, nl-to-sql, code-agent (several times)

**What happened:**
- A new `stop-dev.sh` stopped the Mongo and Redis containers, but `start-dev.sh` assumed Mongo was already running: "The start-dev has tcp error".
- A project's `dev-stop.sh` also stopped Postgres while a full Go suite was using it.
- `docker run` failed with `port is already allocated`, and the failed run left a created-but-not-started container, so the next run failed on the name.
- `dev-start.sh` created a new agent on every failed start. The old agent still owned the data source names, so every later start was refused and added another duplicate. Four agents piled up and the user's picker showed every source twice.

**What's beneath:** Start/stop scripts encode an assumed state of the machine. Each asymmetry or non-idempotent step turns a transient failure into permanent state. A recovery branch that acts on *any* failure will act on the wrong one.

**Fix:** When you add a stop step, add the start step in the same change. Check the port before `docker run`, reuse an existing container, and start only what is stopped. Replace credentials only on the specific error (`agent token rejected`); otherwise stop and name what to clean up. Use `docker compose stop`, not `down -v`, so data survives. Test the fixed script against the broken state before cleaning it up.

**Rule:** Dev scripts must be safe to rerun, start only what is stopped, and act only on the failure they handle.

**Working with the LLM:** In crm-saas the model had noticed the missing start step and left it as an offer. When you know your change creates a gap, close it.

#### Know what a stop script tears down before you use it mid-task

**Seen in:** erp-port (several times)

**What happened:** The agent needed to restart only the backend after a Go change while the test suite used Postgres. The project's stop script also stopped Postgres.

**What's beneath:** "Stop the dev stack" scripts are written for the end of the day, not for a component restart during other work.

**Fix:** A scratch `restart-backend.sh`: kill the backend's group by PID file, `go build -o .dev/backend-bin ./cmd/server`, relaunch with `setsid env BACKEND_PORT=9080 ...`, wait on `/health`.

**Rule:** Read a project's stop script before using it while other runs depend on shared services.

#### A one-command dev stack: fail loudly, log per process, record PIDs, say what was tested

**Seen in:** nl-to-sql, a client project (once each, pattern reused)

**What happened:** Running the databases, gateway, backend, agent and Vite by hand took many steps.

**What's beneath:** A good dev script is a small orchestrator. It needs the same discipline as production code: ordered steps, readiness between them, and a clear failure message.

**Fix:** `dev-start.sh` with `set -euo pipefail` and a `die` helper: start databases and check them, build and migrate, create the admin from `.env` through stdin, create a token once and reuse it, start each process with its own log and record its PID. `dev-stop.sh` kills only those PIDs. A PowerShell twin was written and the docs said it was not run on Windows. Windows PowerShell 5.1 rejects an empty `-ArgumentList`, so use a splatted hashtable.

**Rule:** Test helper scripts like code, and state which platforms were actually run.

#### Do not run a formatter the project does not use

**Seen in:** collab-docs (once)

**What happened:** A warning suggested Prettier. `bunx prettier --write` over a source folder rewrapped 11 files, though Prettier is not the project's formatter (96 files fail its check).

**What's beneath:** Formatters are project choices. Running a foreign one creates a large unrelated diff that hides the real change.

**Fix:** Look for a formatter config (`.prettierrc`, biome, package scripts) first. `git checkout --` the files you did not mean to touch.

**Rule:** Use only the formatter the repo declares, and never `--write` over a directory you did not create.

### Long jobs, background work and waiting

#### Let the harness own long jobs; wait on conditions, never on blind sleeps

**Seen in:** erp-port, a client project, course-site, paint-native, zen-ui, hobby-os-zig (several times)

**What happened:** `sleep 240; ps ...`, `sleep 60; cat verifyF.txt` and `sleep 30; docker logs ...` were blocked by Claude Code: "To wait for a condition, use Monitor with an until-loop ... Do not chain shorter sleeps". A suite started with plain `&` had to be checked by hand to see if it survived. Several waiter loops piled up on one suite.

**What's beneath:** A process started with `&` belongs to the tool call's shell and can die with it. A fixed sleep is a guess: too short and you read partial results, too long and the turn is wasted. The harness can run a command in the background and send one notification when it exits.

**Fix:** Start long commands with `run_in_background: true` and let the completion notification wake you. For a condition, use one waiter whose pattern covers success *and* failure:
```bash
until grep -qE 'passed, .* failed|panic|^exit=' run.log; do sleep 5; done; tail -20 run.log
```
Stop redundant watchers with TaskStop. Monitors expire (default 5 minutes); re-arm them, and ignore expiry notices for work that already finished.

**Rule:** One waiter per job, matching both success and failure; no chained sleeps.

#### End every log with an exit marker, and use one log per run

**Seen in:** hobby-os, a client project, course-videos, paint-app (several times)

**What happened:** After a rerun into the same log path, an old `tail -f` watcher re-read the truncated file and reported `exit=2` as if it came from the new run. A test rerun was judged from a stale log of an earlier run. In a render pipeline, a failed render left the old mp4 in place, so "file exists" would have passed.

**What's beneath:** `tail -f` starts with the last 10 lines. A truncated and rewritten file shows old content again to an old watcher. A job killed by OOM or ENOSPC never writes its "done" line. A previous output file proves nothing about this run.

**Fix:**
```bash
L=build/verify-$(date +%s).log
make verify > "$L" 2>&1; echo "exit=$?" >> "$L"
tail -n0 -F "$L" | grep --line-buffered -E '^PASS|^FAIL|^exit=|No space|Error'
```
`-n0` starts at the end, `-F` follows by name across truncation. For artifacts, check that the output's mtime is newer than the job's start. Cancel old watchers before starting a new run on the same path.

**Rule:** One log per run, a final `exit=<status>` line, `tail -n0 -F` for watchers, and "artifact is newer than job start" as the success test.

#### Jobs that must outlive the session go in a systemd user unit or `setsid`, with explicit cwd and env

**Seen in:** course-videos, tutorial-channel (several times)

**What happened:** Session drops killed render queues three times; one drop left 2.9 GB of orphaned frames in `/tmp`. Under memory pressure Claude Code reaped five old background waiters. A `systemd-run --user` unit then failed at once because a relative script path did not resolve, and another failed with `FileNotFoundError: ... 'go'`.

**What's beneath:** Background shells spawned by the agent belong to the agent session. A transient `systemd --user` unit is owned by the user's service manager and survives the session. But it starts in `$HOME` with the manager's environment: no caller cwd, no `~/go/bin`, `~/.nvm` or `~/.dotnet` on `PATH`.

**Fix:**
```bash
systemd-run --user --unit=render-ep3 --collect \
  --working-directory="$PWD" -E PATH="$PATH" -E HOME="$HOME" \
  bash -c 'node tools/render.mjs ep3 > build/ep3.log 2>&1; echo "EXIT $?" >> build/ep3.log'
until grep -q '^EXIT' build/ep3.log || systemctl --user is-failed -q render-ep3; do sleep 15; done
```
Run `systemctl --user reset-failed X` before reusing a unit name. Keep the job's state in files so it can resume.

**Rule:** Any job longer than about ten minutes gets its own unit (or `setsid`), an absolute cwd, explicit env, and a watcher covering success and failure.

#### Prefer one sequenced job over many waiters that watch each other

**Seen in:** tutorial-channel (several times)

**What happened:** Separate background waiters, each watching another's PID, broke on every session restart and on `pgrep -f` self-matches.

**What's beneath:** Every waiter is another process that can die or misfire. A single serial chain has one owner and one state.

**Fix:** `for STEP in 09 10 11; do tts && copy && make && finish || break; done` as one background job. For a queue of heavy jobs, take a lock (`flock`), retry once, and write versioned outputs (`-v2` beside `-v1`).

**Rule:** Sequence dependent jobs in one script under one owner; use a lock for queues.

#### Run heavy suites one at a time on final code

**Seen in:** erp-port, a client project, code-agent (several times)

**What happened:** A full Go suite and a 500-case difftest ran together against one Postgres; the Go suite hung and timings were meaningless. Postgres went into recovery during `make check` on consecutive runs while the disk was 92-94% full.

**What's beneath:** Shared databases, CPUs and disks turn parallel suites into contention: lock waits and timeouts that look like bugs.

**Fix:** Final verification runs alone, right before commit. When shared infrastructure keeps crashing, run each gate step separately to show it passes, then run the canonical gate once more as defined, and report that the crash is infrastructure.

**Rule:** Separate "gate failed" from "infrastructure died", and always finish with the canonical gate command.

#### Never edit the working tree while a gate is building from it

**Seen in:** hobby-os (cost about one hour), paint-native, zen-ui

**What happened:** During a 75-minute `make verify`, the agent started the next feature in the same tree. Later verify stages rebuild images from the tree, so they would have tested a mix of two features, and a green result would certify nothing.

**What's beneath:** A Makefile gate is not a snapshot. Each stage reads the source files at the moment it runs.

**Fix:** Kill the run (by exact PID), save in-progress work (`git diff > next.patch`, copy new files to the scratchpad), restore a clean tree, rerun the gate, commit, then `git apply` the patch. During a gate, draft only outside the repo or in a separate `git worktree`.

**Rule:** Commit exactly what the gate tested; do not touch the tree while it runs.

**Working with the LLM:** The model disclosed the slip in its status report and saved a memory rule, "No edits during verify; prepare next steps in scratchpad". Persisted rules prevent the repeat.

#### Editing a shell script while it runs corrupts that run

**Seen in:** hobby-os (once)

**What happened:** The agent rewrote `tools/build-firmware.sh` while a kernel build was executing it. The tail of that run failed although the kernel had built.

**What's beneath:** bash reads a script incrementally, by byte offset, as it executes. Rewriting the file in place shifts the bytes under the running shell, so it executes the wrong lines.

**Fix:** Wait for the run, or write the new version to a new file and `mv` it over the old one (a new inode; the running shell keeps reading the old one).

**Rule:** Do not edit scripts that a running job is executing.

#### Do not run builds in a tree the user is also building

**Seen in:** hobby-os, hobby-os-zig (once each)

**What happened:** Two concurrent `make` runs shared one staging directory: `ln: failed to create symbolic link '.../sbin/bin': File exists`. In another session the user ran `make run` while the agent's build was running; `make run`'s glibc step deleted and re-extracted the sources the agent was compiling from: `libc-misc.h: No such file or directory`.

**What's beneath:** Two writers in one build directory destroy each other's state. Cargo's target-dir lock makes one wait; shell build scripts have no lock at all.

**Fix:** The agent traced the process tree (`ps -o ppid`), explained, and asked the user to stop it: "I won't stop your process myself". When telling a user how to try something during a build, give a command that runs existing artifacts and does not rebuild.

**Rule:** Long pipelines need their own build directory or a lock; never kill the user's processes, ask.

**Working with the LLM:** The model had warned "not `make run`" as a footnote. Put the hazard first.

### Quoting, heredocs and environment files

#### Quote heredoc delimiters; pass values as arguments, not by interpolation

**Seen in:** paint-app, a zig-regex experiment, erp-port (several times)

**What happened:** `python3 - <<EOF` (unquoted, so that `$W` would expand) turned the JS template literals inside the payload into shell command substitutions: `/bin/bash: line 55: m.pc.partialComposite.enabled: command not found`, and one test line became `await run();`. In another session, `"London.\n"` in Zig source became a real newline: `error: string literal contains invalid byte: '\n'`.

**What's beneath:** With an unquoted delimiter the shell performs parameter expansion, command substitution (backticks and `$(...)`) and backslash processing on the body. With `<<'EOF'` the body passes verbatim. There is no "expand only my variable" mode. A second trap: the heredoc ends at the first line that is exactly the delimiter. If the body itself contains a line `EOF` (for example a code sample that shows a heredoc), the heredoc ends there and the shell executes the rest of the body as commands. Use a delimiter that cannot occur in the body, such as `<<'PYCODE_END'`.

**Fix:** Always quote the delimiter, and pass values through argv or the environment:
```bash
python3 - "$W" <<'PY_END'
import sys; w = sys.argv[1]
PY_END
```
After a suspicious error, inspect exactly what landed in the file before going further.

**Rule:** Code in a heredoc always uses a quoted, unique delimiter; variables go in through arguments or exported env.

#### Count the escaping layers: Python literals and f-strings eat code too

**Seen in:** web-framework-port, zen-ui, collab-notes (a few times)

**What happened:** A quoted heredoc fed Python, but the Python string holding Zig code was not raw, so every `\\` that starts a Zig multiline-string line became `\`. An f-string that contained JSX (an `aria-label={...}` attribute with a template literal) failed with `f-string: expecting a valid expression`. In the opposite direction, the agent pre-escaped Rust inside a quoted heredoc (wrote `\\"` where `\"` was meant), and rustc reported `unknown start of token: \`.

**What's beneath:** Each layer has its own escape rules (mental model 4). A quoted heredoc adds none. A normal Python string literal processes backslashes. An f-string parses every `{}`. The errors show up only at the next compile, often far from the edit.

**Fix:** Use raw strings (`r'''...'''`) for code with backslashes. Use plain strings with `.replace()` placeholders instead of f-strings for code with braces. Or write the new code to a file and read it in. With a quoted heredoc, write the target text exactly as it should appear. Grep the result for the escape sequences you expected.

**Rule:** Before generating code through the shell, count the parsers it passes through; prefer the Write tool, which has none.

**Working with the LLM:** Agents chain many scripted edits. A silent escaping change surfaces only at the next compile, sometimes as a confusing error several edits later.

#### An apostrophe in a comment can end a single-quoted script

**Seen in:** hobby-os (across several sessions)

**What happened:** `tools/build-glibc.sh: line 72: syntax error near unexpected token '('` after adding a comment with "library's". Elsewhere "slot A's" caused `unexpected EOF while looking for matching '`, and "alsactl's" made `$S` expand in the outer shell under `set -u`: `S: unbound variable`.

**What's beneath:** The build steps ran inside `docker run ... sh -c '...'`. Inside single quotes, `#` is just a character for the outer shell. The apostrophe closes the quoted string and the rest is parsed by the outer shell. Quoting is lexical; comments mean nothing until the inner shell parses them.

**Fix:** Put container build logic in a separate script file, or pipe a quoted heredoc to `sh -s`. Run `bash -n script.sh` after every edit to a shell script.

**Rule:** Never write long scripts as `sh -c '...'` strings; use a file or a quoted heredoc piped to `sh -s`.

#### Write commit messages to a file when they contain code

**Seen in:** hobby-os-zig (once)

**What happened:** A chain of several `git commit -F -` heredocs joined with `&&` failed with `syntax error near unexpected token '('` on a line with a backticked identifier. Nothing was committed.

**What's beneath:** Several heredocs chained inside the tool's own wrapper (`eval`) hit quoting edge cases. Backticks in unquoted text are command substitution.

**Fix:** Write each message to a scratch file first, then `set -e; ...; git commit -F "$S/m1"`. After a failed compound git command, check `git log` and `git status` before retrying.

**Rule:** Use `git commit -F file` for multi-commit chains and messages with code spans.

#### Sourcing a `.env` file runs it as shell code

**Seen in:** a client project, nl-to-sql, collab-notes (several times)

**What happened:** `X_ADMIN_FULL_NAME=Demo Admin` gave `line 12: Admin: command not found`. A model display name with a space gave `Sol: command not found`. `APP_MAIL_FROM=App <no-reply@app.localhost>` gave `syntax error near unexpected token 'newline'`.

**What's beneath:** `set -a; . .env` executes the file. `X=Demo Admin` means "run command `Admin` with X=Demo in its environment". `<` and `>` are redirections. App-side dotenv parsers (`dotenvy`, Node `dotenv`) accept these lines, so the file works in the app and breaks in the shell.

**Fix:** Quote every value with spaces or shell metacharacters, and test with `set -a; . ./.env; set +a`.

**Rule:** If any script or README sources the `.env`, every value with whitespace or `<>|&;$` must be quoted.

#### Config files are data: parse them, do not source them

**Seen in:** code-agent (once, from a security review)

**What happened:** Dev scripts sourced a local overrides file. A review showed that a value like `5173';touch /tmp/x;'` for a port reached a command line.

**What's beneath:** Sourcing executes the file. Even a parsed value can inject when it reaches a command line. On Windows it is worse: `npm.cmd` is a batch file run by `cmd.exe`, which interprets `&`, `|` and `^` inside arguments even when PowerShell passed them as one argument.

**Fix:** A shared `load_local_env` that reads with `while IFS= read -r line`, splits at the first `=`, skips comments, lets existing env win, then validates each value against an allowlist (ports are integers 1-65535, host is loopback, names match `^[a-z0-9-]+$`).

**Rule:** Parse `KEY=VALUE` files; validate every value that reaches a command line.

#### Quote an environment dump before sourcing it

**Seen in:** collab-notes (twice)

**What happened:** To restart a server with two extra variables, the agent dumped `/proc/<pid>/environ` to a file and sourced it. One value contained `<`, so the server restarted with only some of its settings.

**What's beneath:** `environ` holds raw, NUL-separated `KEY=value` pairs with no shell quoting.

**Fix:**
```bash
python3 -c 'import shlex,sys
for kv in open(f"/proc/{sys.argv[1]}/environ").read().split("\0"):
    if "=" in kv:
        k, v = kv.split("=", 1); print(f"{k}={shlex.quote(v)}")' "$PID" > srv.env
set -a; . ./srv.env; set +a
```
When printing it for a check, mask secrets: `sed -E 's/(SECRET|PASSWORD|KEY)=.*/\1=<set>/'`. Restore the original setup afterwards.

**Rule:** Never source an environment dump without quoting each value.

#### Check a secret is set without printing it, and validate it with a call that sends no data

**Seen in:** nl-to-sql, story-channel (many times)

**What happened:** The user had added an API key to `.env`. The file did not source (a model display name with a space). The agent had to confirm both the key and the model id without exposing the key.

**What's beneath:** Echoing a variable puts the secret in the transcript and logs. Most providers have a cheap authenticated endpoint (list models) that sends no prompt and costs nothing.

**Fix:** Print `KEY: set (N chars)` or `EMPTY` per variable; `git check-ignore .env`; call the list-models endpoint and look for an exact id match; guard commits with `git diff --cached --name-only | grep -x .env && exit 1`.

**Rule:** Never echo secret values; validate credentials with the cheapest call that sends no data.

#### Backgrounding a `&&` chain backgrounds the whole chain

**Seen in:** nl-to-sql (once)

**What happened:** `cd … && . dev/.env && export … && ./backend > backend.out 2>&1 &` ran the whole chain in a background subshell. The foreground process that followed saw none of the env, and the output file was not where the script expected it.

**What's beneath:** `&` applies to the entire `&&` list before it. Variables set in a background subshell never reach the parent.

**Fix:** A small script: `set -u`, source env, start each process with `&` on its own line, run the client, then `wait` or `kill`.

**Rule:** In multi-process smoke tests, write a script with `&` on single commands; avoid one-line chains.

#### Each `subprocess.run` gets a fresh shell

**Seen in:** course-videos (once)

**What happened:** A demo ran `TOKEN=$(curl ... /login)` and then `curl -H "Authorization: Bearer $TOKEN"` as two subprocess calls; the token vanished. A Python triple-quoted string whose content ended in `"` also failed: four quotes in a row close the string one character early.

**What's beneath:** Shell variables live in one shell process. Separate runs share only files and the environment you pass.

**Fix:** Join a demo's commands into one `bash -c` script. Use single-quoted Python strings when the content ends in a double quote. Strip volatile headers like `Date:` from recorded output so reruns diff cleanly.

**Rule:** Stateful shell sequences run in one shell.

#### `sudo` does not apply to the shell's redirection

**Seen in:** course-videos (once, used as a teaching moment)

**What happened:** `sudo echo "..." >> /etc/hosts` failed with "Permission denied".

**What's beneath:** The calling shell opens the redirection target before `sudo` runs, as the calling user.

**Fix:** `echo ... | sudo tee -a /etc/hosts`, or `sudo sh -c 'echo ... >> /etc/hosts'`.

**Rule:** Redirections run as the caller; use `sudo tee` to write root-owned files.

#### Names that start with `-` are read as options

**Seen in:** a learnings-mining session (once); also built into hos-shell's design

**What happened:** A loop over `~/.claude/projects` folders failed: `bfs: Unknown argument`, `du: invalid option -- 'o'`. Those folder names are paths with `/` replaced by `-`, so all start with `-home-...`.

**What's beneath:** Tools parse any argument that starts with `-` as an option, unless `--` ends option parsing.

**Fix:** `du -sm -- "./$d"`, or prefix names with `./`.

**Rule:** In loops over file names, write `./"$name"` or put `--` before the names.

#### Check aliases before trusting what a command name resolves to

**Seen in:** course-videos, a Downloads session (once each)

**What happened:** `readlink -f $(command -v ls)` printed `alias ls='ls --color=auto'`. In another session `grep` was aliased to `ugrep`, which rejected a complex regex ("exceeds complexity limits").

**What's beneath:** In an interactive shell, `command -v` reports aliases and functions, not only paths. Aliases change behaviour silently.

**Fix:** `type -P ls` for the executable path; `type grep` to see what a name is; call `/usr/bin/grep` directly to bypass.

**Rule:** When a tool behaves oddly, run `type <name>` first.

### Scripted and bulk edits

#### Scripted edits must assert their anchor count, and fail the whole chain when they miss

**Seen in:** erp-port, collab-notes, vector-editor, hobby-os, a client project (across projects, used throughout)

**What happened:** The agent made most multi-file edits with a small Python helper:
```python
def rep(p, old, new, cnt=1):
    s = open(p).read()
    assert s.count(old) == cnt, (p, old, s.count(old))
    open(p, "w").write(s.replace(old, new))
```
The asserts fired many times, each time catching something real: Prettier had split an import across lines since the last read; an anchor's indentation did not match; an earlier edit had silently swallowed a heading; a doc line wrapped differently from what the model remembered. Once, the expectation itself was wrong (the anchor legitimately appeared 12 times). In one case the assert fired but the next steps, joined by `;`, still ran and printed `ok`. In hobby-os the chain `python3 edit.py && make verify > log && git commit` died at the edit while the agent reported "verify is running".

**What's beneath:** `str.replace` and `sed -i` succeed with zero matches, so a drifted anchor becomes a silent no-op, or an over-match. Formatters rewrite text between your read and your write. An assert stops only its own process.

**Fix:** Re-read the region (`sed -n`, `cat -A` for whitespace), re-anchor, rerun. Chain dependent steps with `&&` or `set -e`. After a guard fires, `git diff --stat` to confirm what was written. After launching a gated chain, confirm the gate actually started (`ls build/verify.log`).

**Rule:** Every scripted edit asserts its anchor occurs the expected number of times; every chain of dependent steps uses `&&` or `set -e`.

#### A broad regex or blanket rename rewrites neighbours you meant to keep

**Seen in:** web-framework-port, paint-app, zen-ui, collab-notes, browser-tools (several times)

**What happened:**
- Moving `f.name` to `field_names` turned `self.name` into `selfield_name` across a file.
- `sed -i 's/(23 checks)/(25 checks)/' notes.md IMPLEMENT.md` also changed the count for a different test.
- Removing "react" from a port queue also rewrote two example lines in the file's header comment, which carried the same text.
- A repo-wide rename of one product name to another (`s/<old>/<new>/`) also rewrote the name of a third-party reference project that contained the old name as a substring, including in saved memory files.

**What's beneath:** A substring pattern has no idea of identifiers, receivers or context. Documentation examples are textually identical to data. Proper nouns contain your project's name.

**Fix:** Before a global rename, list every compound that contains the old name: `grep -rhoI '\w*collab-notes\w*' . | sort | uniq -c`. Anchor patterns (`\bf\.name\b`, a unique neighbour such as the test name, `^` for data lines). Count matches with `grep -c` before `sed -i`, and read `git diff -U0` after. For regex edits over many files, limit scope (for example `git ls-files --others` for new files only), make the replacement idempotent, and list every touched line.

**Rule:** Count matches before a bulk replace and read the full diff after it.

#### Edit by unique content, never by line number after other edits

**Seen in:** a client project (once)

**What happened:** `sed -i '318s/.*/.../'` overwrote a signal declaration, because two imports inserted earlier had moved it down two lines.

**What's beneath:** Line numbers are a snapshot. Every insert above invalidates them.

**Fix:** Content-anchored replacement with an assert. Confirm with `git diff --stat` that only the intended lines changed.

**Rule:** Never edit by line number once the file has changed since you read it.

#### Edit JSON and YAML with a parser, not sed

**Seen in:** erp-port (several times)

**What happened:** A one-line `sed` pattern for two keys matched nothing in three fixture files, because they were pretty-printed one key per line. sed reported no error.

**What's beneath:** Text substitution depends on whitespace and key order; structured formats do not.

**Fix:** `json.load`, update the dict, `json.dump(..., indent=1)` (match the original indent), or `jq`. Verify with a count afterwards, which is how the miss was caught.

**Rule:** Structured files get structural edits; always verify a substitution changed what you expected.

#### `cat > file` silently overwrites an existing file

**Seen in:** erp-port (once)

**What happened:** Writing a "new" `api/export.go` with a heredoc replaced an existing file of that name. The only signal was `vet: a.exportDocs undefined`.

**What's beneath:** Shell redirection truncates without warning. The editor's Write tool refuses to overwrite a file it has not read. Git can restore tracked files; an untracked one would have been lost.

**Fix:** `git checkout -q api/export.go`, put the new code in a new name. Before creating a file through the shell, `test -e path`, or `set -o noclobber`.

**Rule:** Create files with the editor tool, or check existence first.

#### Rewriting a whole script drops steps the model forgot

**Seen in:** hobby-os (several times)

**What happened:** While changing the filesystem layout, the agent rewrote `tools/mkinitramfs.sh`. The test failed: `missing .../etc/os-release`. The first restore cut the heredoc block wrong: `here-document at line 39 delimited by end-of-file (wanted 'OSR')`, because it searched for the first `OSR`, which was the `<<OSR` opener.

**What's beneath:** Regenerating a file from the model's idea of it loses anything the model did not keep in mind. A heredoc terminator must be alone on its line.

**Fix:** Extract the exact block from `git show HEAD:path` by anchoring on `\nOSR\n`, assert it contains a known line, splice it back. Run `bash -n` after any shell script edit, then the test that checks generated artifacts.

**Rule:** Prefer targeted edits to full rewrites of build scripts; restore lost parts from git, not from memory.

#### Keep a file's line endings when script-editing it

**Seen in:** erp-port (once)

**What happened:** Python string edits to a CRLF `dev-start.ps1` wrote LF lines, leaving mixed endings and a whole-file diff.

**What's beneath:** Text-mode edits on Linux write `\n`. Windows scripts and some tools expect `\r\n` throughout.

**Fix:** Normalise after the edit (`b.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')`), check with `file`, confirm `git diff --stat`. A `.gitattributes` rule (`*.ps1 eol=crlf`) prevents it for good.

**Rule:** Check line endings before editing `.ps1`, `.cmd` or `.bat` files and preserve them.

#### When a person edits generated output, port their diff back into the generator

**Seen in:** story-channel (twice in one day)

**What happened:** The user edited `script.md`, which is generated from `script-src.py` and says so, and asked for a review and a regeneration.

**What's beneath:** If the generated file becomes the new source, the next regeneration wipes the person's work. If the generator is regenerated from scratch, everything else it carried (shots, gestures, timings) is lost.

**Fix:** Read `git diff --word-diff`, give feedback and the cost first, then snapshot the file and map each changed line of `git diff -U0` back to its source line in the generator (59 of 59 matched). Redo only the changed downstream outputs, picked by mtime.

**Rule:** Treat edits to generated files as a diff to apply to the source.

#### Make one-off artifacts reproducible and prove it with checksums

**Seen in:** course-videos (several times)

**What happened:** A full-course subtitle file and chapter list were first produced by an inline Python heredoc.

**What's beneath:** Shipped artifacts that no committed script can rebuild cannot be fixed later.

**Fix:** Save the heredoc as a script, `md5sum` the existing outputs, rerun the script, `md5sum -c` to confirm byte-identical results.

**Rule:** Anything you ship must be regenerable by a committed script, verified against what you shipped.

### Reading output honestly

#### Filter test output by result markers, not by position

**Seen in:** paint-app, zen-ui, erp-port (several times)

**What happened:** A browser test ended with `TypeError: Cannot read properties of undefined (reading 'subpaths')`. The agent saw only `| tail -10`, assumed setup had failed, and spent two debug rounds there. The PASS/FAIL lines above showed setup passed and check 3 failed, which caused the later crash.

**What's beneath:** The last error is often a consequence. The first failure is the cause, and position-based filters cut it off.

**Fix:** `grep -E 'PASS|FAIL|error'` the full log first; strip ANSI colour codes before grepping (`sed 's/\x1b\[[0-9;]*m//g'`).

**Rule:** Read the first FAIL before the last error.

#### For block-structured logs, look for the missing success marker

**Seen in:** erp-port (several times)

**What happened:** In a 500-case log, grepping "FAIL" or "mismatch" returned noise: case titles contain words like "differ", and passing cases print `ours=...|oracle=...`.

**What's beneath:** Keyword matching cannot tell content from verdict. A per-block state machine can.

**Fix:**
```bash
awk '/^=== /{if(h && !ok) print hn": "h; h=$0; hn=NR; ok=0; next}
     /PASS|SKIP/{ok=1}
     END{if(h && !ok) print hn": "h}' run.log
```

**Rule:** Detect "block without a success marker" rather than grepping for failure words.

#### Log watchers that match narration raise false alarms

**Seen in:** course-videos (several times)

**What happened:** A watcher grepping for "failed" fired on narrated lines such as "total failed, five".

**What's beneath:** Logs that echo user content contain your keywords as data.

**Fix:** Filter by structure first (drop lines with the narration prefix), then match stage markers and errors.

**Rule:** Apply a structural filter before keyword matching on logs that echo content.

#### Extract records as units; never assemble a display from separate greps

**Seen in:** course-videos (once)

**What happened:** A recorded `govulncheck` scene showed vulnerability #1's "Found in / Fixed in" with the call-path trace of a different vulnerability, because each line came from its own `grep -m1`.

**What's beneath:** Independent greps return the first match of each pattern, which may come from different records.

**Fix:** `sed -n '/^Vulnerability #1:/,/^$/p' full.txt`, then narrate that record's own lines.

**Rule:** Cut whole records out of output before showing or parsing fields.

#### When output looks missing, suspect your own filter first

**Seen in:** course-videos, course-site (once each)

**What happened:** A health-check result seemed missing from a recording; an earlier `grep -A2 | head` had cut it. Copy-button counts on a published page looked too low because the counting regex expected `class` before `lang` in `<code lang="ts" class="language-ts">`.

**What's beneath:** Every filter is a hypothesis about the format. A surprising count is evidence against the counter as much as against the content.

**Fix:** Look at the raw data (`tail -c 400 file | cat -A`, the JSON's actual keys) before "fixing" anything.

**Rule:** When a count surprises you, check the counter before the content.

#### A recorder (or any harness) records failures as faithfully as successes

**Seen in:** course-videos (several times)

**What happened:** All 30 recordings for one video "succeeded", yet HTTPS was absent, a package had not installed because `apt-get update` was missing, and a unit file failed for the wrong reason. Only probing the end state (`curl` to 443 refused) found it. Other recordings showed the wrong command (missing `--no-cache`), leftover images from manual tests, and a temporary edit left in source.

**What's beneath:** "The harness exited 0" means it recorded something. A failing command is a valid recording. The test ACME server Pebble also rejects about 5% of nonces on purpose (`JWS has an invalid anti-replay nonce`), which can break naive retries.

**Fix:** After a recorded chain, assert the end state from outside (service active, port listening, cert present) and grep transcripts for `error|failed|unexpected`. Read every transcript. Keep a "parts to re-record" table and fix the harness, not the transcript.

**Rule:** Verify the end state and read every recorded output; the displayed command must be exactly what ran.

#### Recording real terminal sessions: prompt markers, exit codes and escape sequences

**Seen in:** course-videos, tutorial-channel (several times)

**What happened:** A course needed every terminal panel recorded from a real shell. Problems in order: sourcing `.bashrc` reset `PS1` and removed the recorder's markers; output was littered with `ESC[?2004h` and `ESC[K`; `sudo` discarded a pre-typed password and hung; apt progress bars came out as a mess of carriage returns.

**What's beneath:** bash's bracketed-paste mode emits `ESC[?2004h/l`; readline emits erase-line `ESC[K` before redraws; sudo flushes typeahead before it prompts; progress bars redraw with `\r`.

**Fix:** Run each step in a real pty. Set a prompt with markers and `$?`, and re-assert it every prompt from `PROMPT_COMMAND`. Turn off bracketed paste, unset `HISTFILE`. With pexpect, send the password only after `[sudo] password for` appears. Strip OSC (`\x1b\][^\x07]*\x07`) and CSI (`\x1b\[[0-9;?]*[A-Za-z]`) sequences, and render `\r` like a screen. Run full-screen programs in `tmux new-session -d -x 92 -y 20` and snapshot with `tmux capture-pane`. Use containers to capture first-run errors (`go: command not found`) that a configured machine can no longer show.

**Rule:** Expect, do not pre-type, any interactive prompt; normalise terminal escapes before comparing text.

#### An HTML "Forbidden" where you expected JSON usually means a firewall rule

**Seen in:** course-site (once)

**What happened:** Publishing posts stopped midway with `SyntaxError: Unexpected token 'F', "Forbidden" is not valid JSON`.

**What's beneath:** The host's web application firewall blocked request bodies containing `${(`, a JS template literal whose placeholder starts with a parenthesis.

**Fix:** Check what was already published (so nothing is posted twice), bisect the content by posting parts until one pattern remains, rewrite those lines with named variables, and record the rule in the writers' brief. Make the publisher parse responses defensively.

**Rule:** Bisect a firewall rejection to its exact trigger and write it down.

#### Treat a one-off unexplained failure as open, measured and instrumented

**Seen in:** course-site, hobby-os, erp-port (several times)

**What happened:** One verifier failure in a batch never came back in five reruns. In hobby-os, a full verify failed once because two writers interleaved on the serial console; a rerun passed. In erp-port the agent first blamed "heavy load" for a wait that was really a self-matching `pgrep`.

**What's beneath:** A failure on a quiet machine is a bug until shown otherwise. Rerunning until green hides real races.

**Fix:** Repeat runs to measure the rate, make the checker log which example failed with its output, record the flake with evidence (in its own commit, for example in `TODO.md`), and report it as open. When a flaky failure has a mechanism, fix the race (hobby-os: retry a busy unmount for up to one second) and say whether the fix was reproduced or only reasoned.

**Rule:** Never silently rerun a failure away; record it, instrument it, and say how strong the evidence for any fix is.

#### Every new detector needs a planted positive

**Seen in:** zen-ui (several times), crm-saas

**What happened:** A new string-lint for Angular templates reported "clean". A side grep for translation calls printed nothing, which was suspicious. Planting four hard-coded strings showed the first patterns missed some.

**What's beneath:** "No findings" is also what a broken detector reports.

**Fix:** Plant known bad cases in the new syntax, extend the patterns until all are caught, confirm other results are unchanged, then wire the check into the main gate.

**Rule:** Prove a new check fires on a planted positive before trusting its green.

#### Use the API for setup and the browser for the screens under test

**Seen in:** a client project (once)

**What happened:** End-to-end flows needed five or more roles. Driving all of it through the browser was slow.

**What's beneath:** Setup steps do not need UI verification; the changed screens do.

**Fix:** A scratch helper `as <user> <method> <path> [json]` that logs in once per user, keeps a cookie jar per user, adds the CSRF header on writes and prints JSON.

**Rule:** Mix API-driven setup with browser checks of the screens you changed.

### Disk, caches and destructive operations

#### `find ... -prune ... -delete` ignores the prune and deletes everything

**Seen in:** zen-ui (once, high severity)

**What happened:** During a disk cleanup the user chose to keep one 5 GB course video. The agent ran `find $O -path $O/elevenlabs -prune -o -type f \( -name '*.mp4' ... \) -delete`. All 143 media files went, including the one to keep. There was no other copy.

**What's beneath:** In GNU find, `-delete` turns on `-depth` (process a directory's contents before the directory). With `-depth`, `-prune` has no effect, so the "pruned" subtree is walked and deleted. The GNU find manual warns about this combination.

**Fix:** Recovery came from a per-sentence TTS cache, so a re-render cost time but not paid credits. The agent reported the mistake at once and explained the mechanism.
```bash
find "$O" -type f -name '*.mp4' -not -path "$O/keep/*" -print > del.txt   # review this list
xargs -d '\n' rm -- < del.txt
```

**Rule:** Run every `find ... -delete` first with `-print` and review the list; never combine `-prune` with `-delete`.

**Working with the LLM:** Earlier in the same session the harness blocked a broad `rm -rf` with variables, and the agent correctly used each tool's own cache-clean command. The later deletion skipped the dry run. Make "dry run first" a written rule.

#### Disk cleanup: measure, delete only what regenerates, ask about the rest, and log the trend

**Seen in:** a temp/maintenance workspace (8+ sessions), zen-ui, an RPA experiment, hobby-os-zig (across projects)

**What happened:** The user asked to "cleanup disk space" every few days; the disk sat at 97-100%. Growth came from two sources: regenerable caches (the Zig cache regrew 0 to 21-33 GB in a day; Rust `target/` up to 13 GB each; Go build cache 9 GB) and the user's own content (video projects growing from 149 to 180 GB).

**What's beneath:** Cache sweeps buy days while content keeps growing. Data falls into three classes: regenerable for free, regenerable at a cost (re-rendering, paid TTS), and irreplaceable.

**Fix:** A repeatable playbook:
1. Read the machine-resources memory file (dated history), then `df -h`.
2. Measure known caches; `du -xh --max-depth=1 ~ | sort -h` under `timeout` for the rest; `find -size +500M`.
3. Delete only regenerable items with each tool's own command (`go clean -cache`, `npm cache clean --force`, `uv cache clean`, `cargo clean`, `docker builder prune`); for browsers only the `Cache`/`Code Cache`/`GPUCache` folders.
4. Ask before anything that can hold data: Docker volumes, models, `/tmp` render frames, the user's content folders. Check `git ls-files` so no tracked file is deleted.
5. Report before/after, what was left and why, and the trend.
6. Append the numbers to the memory file.
Hand sudo-only work to the user as a command. Before removing snap runtimes, check `snap connections`.

**Rule:** Sort deletable data into free, costly and irreplaceable; delete only the first without asking, and report the trend.

#### Before wiping a shared cache, check who is using it right now

**Seen in:** a maintenance workspace (several times), tutorial-channel

**What happened:** The agent planned to delete the Playwright MCP's browser profile while the MCP was using it. In another sweep it cleared the Go build cache while another Claude session was running `go test ./...`. A render queue script included `rm -rf /tmp/short-frames-*`, which would have deleted the running render's frames; the auto-mode classifier blocked it.

**What's beneath:** Caches are shared by every project and session on the machine. Deleting under a running build makes it fail in odd ways. Deleting a running program's binary is safe on Linux, because the process holds the inode open and the data stays until it exits; deleting its working files is not.

**Fix:**
```bash
pgrep -a 'cargo|rustc|go|zig|npm|bun|uv|dotnet'           # running builds
for p in $(pgrep claude); do readlink /proc/$p/cwd; done  # other agent sessions
find /tmp -maxdepth 1 -name 'go-build*' -mmin +120         # only old temp dirs
```
For a live browser profile delete only its cache subfolders. When the plan changes mid-action, say what you did differently. If you may have disturbed another run, say so ("if that test shows an odd build failure, re-run it").

**Rule:** Never glob-delete shared caches or temp folders while other jobs may use them.

#### Automate fast-growing cache cleanup with size gates, busy checks and fake-HOME tests

**Seen in:** a maintenance workspace (once, extended to six caches)

**What happened:** The Zig cache refilled to 21 GB within a day. The user asked for automatic cleanup, then the same for Go, npm, uv/pip, bun and the Docker build cache.

**What's beneath:** A naive cron `rm -rf` can delete a cache under a running build or under a program that runs from inside the cache (`npx` and `uvx` programs, including MCP servers, live in `~/.npm/_npx` and the uv cache). `npm cache clean` does not touch `_npx` at all. BuildKit never removes cache in use, so Docker needs no busy check.

**Fix:** One script per cache plus a systemd user timer (`Persistent=true`, lowest CPU/IO priority). Each script skips if a relevant build runs, and deletes only above a size limit from an env var (`ZIG_SWEEP_LIMIT_GB=5`). Docker: `docker builder prune -af --max-used-space 5GB`; never images or volumes. Test each delete branch with `HOME=$tmp X_SWEEP_LIMIT_GB=0 ~/.local/bin/x-cache-sweep`. Check with `journalctl --user -u <name>` and `systemctl --user list-timers '*sweep*'`.

**Rule:** Test the destructive branch in a sandbox HOME, and say honestly when a real run only skipped.

#### Disk full: find the writer, protect the work, then look for truncated files

**Seen in:** collab-notes (several times in one night), site-rebuild, erp-port (across projects)

**What happened:** `No space left on device`, `rustc-LLVM ERROR: IO failure on output stream`, free space swinging between 0 and 40 GB within seconds. Afterwards: a TSX file gave `JSX fragment has no corresponding closing tag` (it was exactly 4096 bytes); every Go package failed with `could not import crypto/hmac (open ~/.cache/go-build/94/...: no such file or directory)`.

**What's beneath:** A write that hits ENOSPC leaves a truncated file, often at a buffer boundary (4096). A truncated TS file shows as syntax errors; a truncated CSS file shows nothing. The Go build cache's index can point at outputs that were never fully written, so even stdlib imports fail. Free space that swings means another process (often another session's build) writes and deletes large temp files, so a single `df` misleads.

**Fix:**
- Measure: `df -h`, `du -sh target/*`, `find / -xdev -type f -size +500M -mmin -30`, `docker system df`.
- Name heavy writers by sampling `/proc/<pid>/io` `write_bytes` twice, five seconds apart.
- Remove only rebuildable caches (`target/debug/incremental`, `go clean -cache` if the cache error persists).
- Protect the work: `git switch -c wip/x && git commit`.
- Find truncation: `wc -c` (exactly 4096 is a red flag), compare with git, restore with `git checkout -- file`, and check non-compiled assets by hand.

**Rule:** On ENOSPC: measure, delete only rebuildable things, commit WIP, and verify every file written around the failure.

#### A cleanup permission covers outputs you can regenerate, nothing else

**Seen in:** hobby-os-zig (once)

**What happened:** The user said "cleanup diskspace as needed". Needed artifacts lived in a sibling checkout that was read-only by project rule, and fetch scripts would have rewritten links inside it.

**What's beneath:** Shared build trees blur ownership.

**Fix:** Remove only this repo's regenerable outputs; copy shared inputs in (`cp -a ../other/build/dl build/dl.new`) instead of linking them.

**Rule:** Never delete or rewrite files in a checkout you were told is read-only.

#### Validate inputs before you delete outputs, and swap results in atomically

**Seen in:** hobby-os (once; pattern recurs)

**What happened:** A failing `build-firmware.sh` run (an unknown file name) had already wiped its output directories, so a later step failed with `install: cannot stat build/firmware-licenses/*`. A blank line in the input list was also registered as a name.

**What's beneath:** `rm -rf out; extract; validate` leaves a half-state on failure that downstream steps read as "present but empty". Make-style builds trust existing outputs.

**Fix:** Extract into a temp dir, validate there, then swap into place. Skip blank lines. Skip work when an input stamp is unchanged. Test the failure path: feed a bad input, assert non-zero exit and that the old outputs still exist.

**Rule:** Validate first, replace last, and test the failure path of build scripts.

#### A build cache key must include every input the script installs

**Seen in:** hobby-os (once)

**What happened:** A change to one app's `.desktop` file would never have reached the image: a sibling script hashed its `.desktop` file, this one did not, so the build was "up to date".

**What's beneath:** A stamp like `WANT=$(sha256sum <inputs> | sha256sum)` is correct only if it covers the full input set.

**Fix:** Add the file to the hashed inputs; compare sibling scripts for drift. One-second mtime checks have a similar hole: an edit and a rebuild in the same second look current. Prefer content hashes or nanosecond times.

**Rule:** When a build script installs a file, that file must be in its cache key.

**Working with the LLM:** The model found this by asking "will this build notice the changed file?" after editing a data file. Ask that question after every edit to a cached input.

#### Use `ln -sfn` when replacing a symlink to a directory

**Seen in:** hobby-os (once)

**What happened:** `ln -s usr/bin sbin` with `sbin` already a symlink to a directory created `sbin/bin` inside the target instead of replacing the link.

**What's beneath:** `ln` dereferences an existing symlink-to-directory and treats it as a destination directory. `-n` treats it as a plain file to replace; `-f` allows the replacement.

**Fix:** `ln -sfn usr/bin sbin`, or clean the staging directory first.

**Rule:** Scripts that create symlinks to directories use `ln -sfn`.

#### File operations that never lose data: no-replace renames and build-then-rename

**Seen in:** hobby-os, hobby-os-zig (several times)

**What happened:** Designing delete-to-trash, copy, move and empty-trash for a file manager with the rule "nothing is silently replaced; a half-finished copy never looks finished".

**What's beneath:** Check-then-rename is racy (TOCTOU), and plain `rename` replaces whatever is at the target. A copy written under its final name is visible while partial, and a crash leaves a truncated file that looks real. Path-based recursive delete can follow a swapped-in symlink out of the tree. A cross-filesystem move is copy plus delete and fails with EXDEV.

**Fix:** `renameat2(..., RENAME_NOREPLACE)` (on EEXIST, try `name (2)`); copy under a hidden temp name, `fsync`, then no-replace rename. Work relative to opened directory fds (`openat(O_NOFOLLOW|O_DIRECTORY)`, `unlinkat`), skip other devices (mount points), refuse copying a folder into itself by comparing device and inode along the destination's ancestry. Order steps so an interrupted run is simply re-runnable.

**Rule:** Destructive filesystem code is atomic, fd-relative, no-follow, and ordered so a crash leaves a re-runnable state.

#### Before overwriting an install, check it is the same product; experiment on a copy of user data

**Seen in:** a Downloads session, paint-app (once each)

**What happened:** Asked to "update my antigravity with this tarball", the agent found the tarball was a different product with the same name; unpacking over `/opt/antigravity` would have deleted the installed IDE. In paint-app the released AppImage failed with `Unable to establish IDB database file`: all builds shared one data folder, and the AppImage's bundled WebKitGTK was older than the system one that had written the IndexedDB files.

**What's beneath:** Names do not identify products. Data written by a newer engine is not readable by an older one.

**Fix:** Extract to a scratch directory and compare `product.json`, version files and layout; back up to `/opt/<app>.bak-<date>`. For the AppImage, run it with `XDG_DATA_HOME` pointed at a *copy* of the data versus an empty dir to separate "app broken" from "data incompatible". Move the old folder aside; do not delete it.

**Rule:** Compare product identity before an in-place upgrade, and never experiment on the user's real data directory.

### Process and kernel mechanics (from writing an OS, a shell and an init)

These lessons come mostly from hobby-os, where the team wrote PID 1, a shell, a terminal and a
display server. They explain why the everyday shell behaviour above is the way it is.

#### Writing a shell: close unused pipe ends, flush before fork, make `cd` a builtin

**Seen in:** zig-guide, hobby-os (once each)

**What happened:** Building a "run a pipeline" chapter and the OS's own shell.

**What's beneath:**
- A pipe's reader sees EOF only when *every* write end is closed, including the shell's own copy. Forget one and `yes | head -n 3` never finishes, because `yes` never gets SIGPIPE.
- Flush the parent's buffered stdout before spawning, or output appears out of order.
- Status rules: a pipeline's status is the last command's; 127 is "not found"; 128+N is "killed by signal N"; 2 is a syntax error.
- `cd` and `exit` must be builtins: a child cannot change the parent's cwd.
- `std.process.exit` (like C `exit`) does not run Zig `defer`, so clean up before calling it.

**Rule:** In process-spawning code, list every fd each process holds and close every pipe end it does not use.

#### Four bugs only the end-to-end test found: zombies, eaten typeahead, a dup2 collision, a lone `[`

**Seen in:** hobby-os (one feature, four bugs)

**What happened:** The new shell passed 48 unit tests and then failed the VM suite: `pidof firefox-bin` still found a closed Firefox; `source env/bin/activate` changed nothing; a password typed right after a command was lost on a slow boot; every start printed `no match: [`.

**What's beneath:**
1. Background jobs were reaped only before drawing the next prompt. Until a parent `wait`s, a dead child is a zombie and still has a PID.
2. The child did `dup2(pipe_w, 3)` and then closed "the spare pipe ends". `pipe()` returns the lowest free fds, so `pipe_w` *was* 3, and closing it closed the copy just made.
3. The line editor read stdin in 4 KiB blocks and dropped bytes after Enter. A tty's input queue is shared by whoever reads next; bytes already read cannot be pushed back.
4. POSIX says a `[` with no closing `]` is a literal character, so `[ "$(id -u)" = 0 ]` is not a glob.

**Fix:** Reap with `waitpid(-1, WNOHANG)` before every command; after `dup2(a, b)` close `a` only if `a != b`; read one byte at a time when the tty will be handed to a child; treat unmatched `[` as literal.

**Rule:** A failure on a quiet host is a bug, not a flake.

**Working with the LLM:** The model first blamed host load because the symptom matched an earlier flake. It later wrote down "read the check before blaming the host".

#### Signal masks, ignored signals and fds survive `exec`; reset them in the child

**Seen in:** hobby-os (once)

**What happened:** PID 1 used a `signalfd`, which requires blocking SIGCHLD, SIGTERM and friends with `sigprocmask`.

**What's beneath:** The blocked-signal mask is inherited across `fork()` and kept across `execve()`. Every child of that init would start with SIGTERM and SIGINT blocked: Ctrl+C ignored, shutdown waiting for SIGKILL.

**Fix:** In the fork-exec path (Rust `Command::pre_exec`), empty the mask with `sigprocmask(SIG_SETMASK, &empty)`, set up the controlling tty, uid and gid, clear and set a fixed environment, and use a cwd that exists.

**Rule:** Anything a supervisor changes about its own process state (mask, ignored signals, rlimits, non-CLOEXEC fds) must be reset for children.

#### A terminal's child needs raw `fork`, `setsid` and `TIOCSCTTY` between fork and exec

**Seen in:** hobby-os-zig (once; the same pattern reused for dropping privileges)

**What happened:** Zig's `std.process.spawn` has no option for a new session or a controlling terminal.

**What's beneath:** Job control (Ctrl+C, SIGHUP, `tcsetpgrp`) needs the child to be a session leader (`setsid`) that then takes the pty as its controlling terminal (`ioctl TIOCSCTTY`), both after fork and before exec. Generic spawn APIs have no hook there. The child of a fork in a threaded program must not allocate.

**Fix:** Open `/dev/ptmx`, get the peer, `fork()`, then in the child `setsid`, `TIOCSCTTY`, `dup2` onto 0/1/2, `chdir`, `execve`. Allocate argv and env before the fork.

**Rule:** Work that must run between fork and exec (setsid, ctty, setgroups/setuid, capabilities) needs raw fork and exec with memory prepared in advance.

#### Decode wait statuses carefully: "continued" can look like "stopped"

**Seen in:** hobby-os-zig (once)

**What happened:** After `bg`, a job stayed marked "stopped".

**What's beneath:** With `WCONTINUED`, a continued child reports status `0xffff`; a stopped one reports `(sig << 8) | 0x7f`. Zig std's `IFSTOPPED` bit test is true for both.

**Fix:** Test `status == 0xffff` before `IFSTOPPED`.

**Rule:** When decoding wait statuses by hand, handle "continued" first.

#### To stop "everything X started", put X in a cgroup

**Seen in:** hobby-os (once)

**What happened:** On log-out, programs the user had started with `setsid`, `nohup` or `&` survived into the next user's session.

**What's beneath:** A process can leave its process group and session and reparent to init. Cgroup membership is inherited at fork and cannot be escaped without privilege. `cgroup.kill` (kernel 5.14+) kills every member at once, including ones forked during the kill.

**Fix:** Session programs join a session cgroup before exec; on log-out, stop services, write `1` to `cgroup.kill`, then reap.

**Rule:** Never rely on PID lists or process groups to mean "all descendants"; use a cgroup.

#### `write()` returning does not mean the bytes left the machine

**Seen in:** hobby-os (twice)

**What happened:** On reboot the final log line was cut: `[hos-init] rebo[ 3.68] reboot: Restarting system`. Elsewhere, two writers on one serial console split each other's lines (`...requesting reboo[hos-admind] ...`) and a log-matching test missed a line.

**What's beneath:** A tty write returns when bytes are in the kernel's buffer, not when the UART sent them; `reboot(2)` discards the queue. Pipe writes up to `PIPE_BUF` (4096 bytes) are atomic, but writes to a terminal are not, so several writers interleave.

**Fix:** Before a power-state syscall, reap children and call `tcdrain(fd)`, which blocks until output is transmitted. Give each shared output device exactly one writer (route everything through the logger), or match tests on a structured channel.

**Rule:** Drain the console before reboot, and give every shared console one writer.

#### A dead process's files are released asynchronously, so unmount can briefly see EBUSY

**Seen in:** hobby-os (once)

**What happened:** A full verify failed with `cannot unmount /home: Resource busy; detaching` after init had killed and reaped everything. A rerun passed.

**What's beneath:** The final close of a dead process's files can be deferred to kernel work queues, so for a short window the mount is still referenced (mechanism reasoned from the log; the exact kernel path is unverified).

**Fix:** Retry a busy unmount for up to one second before falling back to a lazy detach. The commit message said the fix was reasoned, not reproduced.

**Rule:** When a flaky failure passes on rerun, find the race, and be explicit about the evidence level of the fix.

#### `/proc` files report size 0; read them as streams

**Seen in:** hobby-os-zig (once)

**What happened:** A report tool printed empty fields for `/proc/sys/kernel/osrelease`, while sysfs files worked.

**What's beneath:** procfs files report `st_size == 0` because the content is generated on read. A reader that sizes its buffer from `stat` reads nothing. Sysfs reports a page size, so it happens to work.

**Fix:** Read until EOF with a limit (Zig: a streaming reader with `allocRemaining(gpa, .limited(n))`).

**Rule:** Never trust `stat().size` for `/proc`, `/sys` or pipes.

#### On a hang, look at the hot process in `/proc` before guessing

**Seen in:** hobby-os-zig (once)

**What happened:** `zig build test` ran until its 20-minute timeout with no output.

**What's beneath:** A std call (`createDirPath` on a path under read-only `/proc`) looped forever in that development std instead of returning an error.

**Fix:** `ps -eo pid,etime,pcpu,args` showed the test binary at 100% CPU; `/proc/PID/cmdline`, `cwd` and `fd` named the test; a three-line repro proved the bug.

**Rule:** Always run tests under `timeout`; on a hang, inspect `/proc/PID` first, and on development toolchains suspect the standard library too.

#### Subscribe, then snapshot, then de-duplicate

**Seen in:** hobby-os (once)

**What happened:** A VM test saw 2 or 3 pointer devices at random: the display server scanned `/dev/input` once at start, and the PS/2 mouse was sometimes probed later.

**What's beneath:** Device probing is asynchronous to userspace. A scan is a snapshot; scanning before starting a watcher leaves a gap.

**Fix:** Start the inotify watch first, then enumerate, then de-duplicate. Drop a device cleanly on `ENODEV`. Prove it by hot-plugging a device in the VM.

**Rule:** For any list that changes concurrently (devices, files, rows with change feeds), subscribe before you snapshot.

#### Treat change notifications as "re-read soon", not as a delta stream

**Seen in:** hobby-os (once)

**What happened:** A file manager only saw external changes after F5.

**What's beneath:** inotify can deliver thousands of events in a burst and can overflow its queue. Patching state from each event is fragile.

**Fix:** Add the inotify fd to the event loop's `poll` set; on any event schedule one re-read 200 ms later; keep selection and scroll by name.

**Rule:** Use notifications as a debounced dirty flag; the directory listing is the source of truth.

#### The kernel deduplicates repeated absolute input values

**Seen in:** hobby-os (once)

**What happened:** A VM test sent the same absolute pointer position twice; the second move never arrived.

**What's beneath:** The input core drops an `EV_ABS` event whose value equals the last one for that axis: absolute devices report state, and unchanged state is not an event. Relative (`EV_REL`) events are deltas and are not deduplicated.

**Fix:** Move somewhere else before the final position.

**Rule:** Never expect a wake-up from re-sending the same absolute coordinates.

#### Replace setuid with a root daemon that checks `SO_PEERCRED`, and grant services only the capabilities they need

**Seen in:** hobby-os (several related sessions)

**What happened:** The desktop session had to run as an ordinary user while still allowing power-off and admin commands, and the DHCP client and display server ran as root.

**What's beneath:** A setuid program runs as root inside an environment the caller controls (env, fds, rlimits, cwd). A root service started by init has a clean environment, and for a Unix socket the kernel reports the caller's uid (`SO_PEERCRED`), which the client cannot forge. Linux capabilities split root: DHCP needs only `CAP_NET_ADMIN`, `CAP_NET_RAW` and `CAP_NET_BIND_SERVICE`. Access to DRM and evdev nodes is only file ownership.

**Fix:** An admin daemon on a socket that reads `SO_PEERCRED`, receives the client's stdio fds (`SCM_RIGHTS`) so pipes still work, runs commands in a fixed environment and logs them. Services declare `user =` explicitly (an unknown user never falls back to root) and a `capabilities =` list. Init chowns the needed device nodes to the one service that declares them. Verify from `/proc/<pid>/status` (uid and capability mask) in a test. Use a reviewed crate for password hashing, confined to one file.

**Rule:** Grant the narrowest privilege that works, declare it, and test it from `/proc/<pid>/status`.

#### Integrity checks need a deliberate corruption test, and kernel syntax comes from the kernel source

**Seen in:** hobby-os (once)

**What happened:** Adding dm-verity so offline tampering with the system partition is caught at read time.

**What's beneath:** dm-verity keeps a Merkle hash tree over a read-only block device; the kernel checks each block on read against a single trusted root hash. Without an initramfs, `dm-mod.create=` sets up the mapping from the kernel command line.

**Fix:** The agent grepped `drivers/md/dm-init.c` and the in-tree documentation for the exact parameter syntax instead of guessing. A VM test flips one byte and expects `verity: ... data block ... is corrupted` and `Input/output error`. The test also caught an off-by-one for a one-block image (an empty hash tree).

**Rule:** For kernel features, read the in-tree source of the version you build, and test with a deliberate corruption plus the degenerate size.

#### A distro BusyBox may ignore `PATH` for its own applets

**Seen in:** hobby-os (once, with a follow-on in the `/bin/sh` choice)

**What happened:** After installing GNU coreutils, typed commands and `#!/bin/sh` scripts still ran BusyBox `ls` and `tar`. A check that `sh -c '[[ 1 ]]'` fails also passed wrongly.

**What's beneath:** Ubuntu's BusyBox is built with `FEATURE_PREFER_APPLETS` and `FEATURE_SH_STANDALONE`, so its `ash` runs a built-in applet before searching `PATH`. Copying a host binary imports the distro's build choices.

**Fix:** Build BusyBox from pinned source with those options off; stop creating applet links for names real tools provide; check with `command -v ls` and `ls --version`. For `/bin/sh` the team chose static dash: strict POSIX fails loudly on bashisms, and a static shell survives a broken libc. (Measured size: 1.2 MB static, not the "100 KB" first quoted.)

**Rule:** Never vendor a distro binary for a base component; verify which binary a shell actually executes.

**Working with the LLM:** Make the model measure built artifacts instead of quoting typical sizes.

#### A replacement interactive shell must hand non-interactive use to `/bin/sh`

**Seen in:** hobby-os (once)

**What happened:** Designing an interactive shell with safer rules than sh.

**What's beneath:** Editors and tools call `$SHELL -c` with POSIX syntax. A shell with a new language breaks them when set as `$SHELL`.

**Fix:** `-c`, script arguments and non-tty stdin `exec /bin/sh`. Interactively: no word-splitting of variables, a glob that matches nothing is an error, globbed names starting with `-` get `./`, and pasted text uses bracketed paste so it never runs before Enter.

**Rule:** Detect the non-interactive case first (`isatty(0)`, `-c`, a script argument) and delegate it.

#### When userspace takes over a hardware key, turn off the kernel's own handling

**Seen in:** hobby-os (once)

**What happened:** Implementing brightness keys in the display server.

**What's beneath:** The ACPI video driver can also change the backlight on the key press, so one press moves two steps. Several backlight devices exist (`firmware`, `platform`, `raw`).

**Fix:** `video.brightness_switch_enabled=0` on the kernel command line; pick one device by preference; never step to zero.

**Rule:** Exactly one component owns each hardware event.

#### A pipe stays writable while any process holds its read end

**Seen in:** hobby-os (once)

**What happened:** Designing the system log so services never die when the logger crashes.

**What's beneath:** If the logger holds the only read end, its crash gives every writer EPIPE or SIGPIPE (fatal by default).

**Fix:** PID 1 creates the pipe, gives the write end to every service as stdout and stderr, and keeps a copy of the read end; a small keeper process reads it and is restarted with the same read end.

**Rule:** The supervisor, not the consumer, owns long-lived IPC endpoints that many clients depend on.

#### Derive status from facts the kernel already exposes

**Seen in:** hobby-os (once)

**What happened:** A network indicator was wanted; the network service published only a resolver file.

**What's beneath:** `/sys/class/net/<if>/carrier` is readable by any user. Carrier plus a lease file gives disconnected, connecting and connected.

**Fix:** The panel reads those facts on its refresh tick; no new IPC. Screenshots wait for the steady state.

**Rule:** Check sysfs, procfs and runtime files before adding a protocol for status.

### Toolchains, cross-platform builds and Windows

#### Separate "it compiles" from "it runs", and say which one you verified

**Seen in:** zig-game, paint-app, course-videos, an RPA experiment (several times)

**What happened:** "Ship it" was meant to publish binaries for Linux, macOS and Windows from one Linux machine. A WinUI 3 app was built on Linux. A Windows DLL was cross-built with mingw.

**What's beneath:** A local build links against this machine's glibc and libraries, so it runs only on similar systems. Compilation and analyzers are platform-neutral; packaging and running are not. Zig defaults the minimum macOS to 15.0, and Apple Silicon refuses unsigned binaries.

**Fix:** One script for CI and local builds. Release only what is on the remote (refuse a dirty or unpushed tree), tag, push, wait for CI. Target an old glibc with a checksum-verified sysroot. Check outputs with `file`, `objdump -T` / `objdump -p` (exports, imports), and an ad-hoc signature. For WinUI on Linux: `-p:EnableWindowsTargeting=true -p:AppxGeneratePriEnabled=false` compiles and runs analyzers. Release notes list which binaries were run and which were only compiled.

**Rule:** Never call a binary "working" when it was only compiled.

**Working with the LLM:** A vendor doc said single-file builds do not load analyzers; the real build showed they do. Trust the run over the doc.

#### Unpack packages without sudo, and use real binary names, not alternatives links

**Seen in:** an RPA experiment (once)

**What happened:** With no sudo, `apt-get download` + `dpkg -x` of mingw-w64 worked, but CMake could not find `i686-w64-mingw32-gcc-posix`. A relative `-DCMAKE_TOOLCHAIN_FILE` was not found.

**What's beneath:** The `*-posix` names are symlinks that `update-alternatives` creates in the package's postinst script, which `dpkg -x` does not run. A relative toolchain path is resolved against the build directory.

**Fix:** Point the toolchain at the real names (`*-gcc-13-posix`), pass absolute paths, link with `-static -static-libgcc -static-libstdc++`, and check exports and imports with `objdump -p`.

**Rule:** When you cannot install, unpack and use real binary names; check cross-built DLLs with objdump before claiming they work.

#### `global.json` steers every `dotnet` command below it

**Seen in:** an RPA experiment (once)

**What happened:** `dotnet tool install PowerShell` failed inside the repo and worked elsewhere; the newest version then crashed on Linux loading a Windows-only tracing DLL.

**What's beneath:** `dotnet` resolves the SDK from the nearest `global.json`, including for tool installs. The newest preview build had a platform bug.

**Fix:** Install helper tools from a folder without the repo's `global.json`; pin the stable line.

**Rule:** Run tool installs outside pinned-SDK folders, and choose stable versions for helpers.

#### Prefer framework-dependent .NET drops when disk is tight

**Seen in:** an RPA experiment (once; disk pressure recurs on this machine)

**What happened:** `MSB3021: Unable to copy file ... No space left on device` during a self-contained publish.

**What's beneath:** A self-contained publish copies the whole runtime (about 284 MB here); framework-dependent output was 2.2 MB.

**Fix:** `--self-contained false`, and install the desktop runtime once on the target with `dotnet-install.ps1`. Check `df -h` before big builds.

**Rule:** Check free disk before a large build, and ship the runtime once, not per build.

#### PowerShell: the comma binds tighter than arithmetic

**Seen in:** an RPA experiment (once)

**What happened:** `@([int]$x + [int]$w / 2, [int]$y + [int]$h / 2)` failed: `[System.Object[]] does not contain a method named 'op_Division'`.

**What's beneath:** The array comma has higher precedence than `+` and `/`, so the expression divides by an array.

**Fix:** Parenthesize each element: `@(([int]$x + [int]$w / 2), ([int]$y + [int]$h / 2))`.

**Rule:** In PowerShell, wrap every computed array element in parentheses.

#### Automating legacy Windows apps: rank drivers from semantic to visual

**Seen in:** an RPA experiment (once, a multi-part design)

**What happened:** The goal was a robot that drives any Windows desktop app, including a VB6 program with windowless controls that UI Automation shows as one blank pane.

**What's beneath:** A windowless control has no window handle; it is pixels the parent paints, so UIA, MSAA and Win32 messages cannot see it. Its text still goes through GDI calls (`ExtTextOutW`, `DrawTextW`) with a rectangle. A hook DLL must match the target's bitness: a process can load only DLLs of its own architecture, and a 64-bit injector cannot reliably compute addresses inside a 32-bit process. Code that runs inside another process must be re-entrancy-safe (`ExtTextOutA` calls `ExtTextOutW`), must not free its state in static destructors (other DLLs may still draw during shutdown), and must normalise mirrored blits.

**Fix:** Try drivers in order per element and store the driver and fallbacks in each selector: UIA, MSAA, Win32 messages (`WM_GETTEXT`, `BM_CLICK`), a GDI text hook, then OCR as last resort. Ship matched x86/x64 injector and DLL pairs and fail with `ERROR_BAD_EXE_FORMAT` on mismatch. Keep the hook's pure logic in a header unit-tested on Linux. To take the foreground, send a zero-distance mouse move with `SendInput` before `SetForegroundWindow` (a synthetic Alt puts the app in menu mode). After any message-based write, read the value back: a subclassed control can swallow `WM_SETTEXT` silently.

**Rule:** Verify the effect of every automation action, and treat OCR as the last resort.

**Working with the LLM:** The model identified the hardest risk (windowless controls) first and proposed a spike to prove the GDI hook before building the rest. Steer for that ordering.

#### Answer "can it run X?" with the mechanism, not a yes

**Seen in:** hobby-os (once)

**What happened:** The user asked whether the OS could run existing Linux apps and Debian packages.

**What's beneath:** Packages assume a distro's package database, layout and library set. Binaries need only the kernel ABI plus the shared libraries they link.

**Fix:** Name the routes (prebuilt glibc archives, app directories with their own `lib/`, a rootless container for a distro userland, building from source) and what is not supported.

**Rule:** Explain capability questions in terms of what the binary actually needs.

#### Strict response schemas turn every new field into a breaking change

**Seen in:** code-agent (once; recurs with every API change)

**What happened:** Adding one field to answers broke a server test, console and extension fixtures, a CLI that used `#[serde(deny_unknown_fields)]`, and restored webview state saved by the old version.

**What's beneath:** Strict parsing of server output is a deliberate security choice, but it couples every client version to every server version.

**Fix:** For each schema change, grep every consumer and update them in one change set; default missing fields when restoring persisted client state; rebuild and reinstall clients and tell the user to reload.

**Rule:** With strict schemas, treat any added field as a versioned contract change and list all clients first.

#### Generate demo data deterministically from reserved ranges

**Seen in:** course-videos (once)

**What happened:** A course needed a realistic 50,000-line access log.

**What's beneath:** Random data without a seed cannot be rebuilt; real-looking IPs might be someone's.

**Fix:** A fixed seed and only RFC 5737 documentation ranges (`192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`); pin the base image by digest. Design the data so naive patterns visibly fail (`grep -c 404` also counts 404-byte responses).

**Rule:** Demo data is seeded, uses reserved identifiers, and teaches its own pitfalls.

#### Before you ask a shared browser tool to do something, know its sandbox

**Seen in:** browser-tools (cold dev-server failures recur)

**What happened:** `browser_run_code_unsafe` failed with `require is not defined`; a screenshot to the scratchpad was denied; a blank page showed 108 `ERR_NETWORK_CHANGED` errors while Vite re-optimised dependencies on a cold start; another session held the Playwright profile lock.

**What's beneath:** The Playwright MCP runs your code with only the `page` API, saves files only under allowed roots, and shares one profile across sessions unless isolated. A cold Vite reloads the page while it optimises.

**Fix:** Use only `page` methods, save under the repo or `.playwright-mcp`, warm the dev server (curl the module URLs) before driving it, and use an isolated context when the profile is locked.

**Rule:** Warm the server and respect the browser tool's limits before concluding the app is broken.

## Checklist

- Run every gate unpiped into a log and record `rc=$?` (or `${PIPESTATUS[0]}`) before filtering.
- Join dependent steps with `&&` or `set -e`; never put `git commit` after `;`.
- Use `grep -F` with single quotes for code snippets, and never let a diagnostic grep gate a build.
- Never use `pkill -f`/`pgrep -f` with a pattern that appears in the same command; kill by saved PID, port owner, or `pkill -x`.
- Start servers with `setsid` and stop the process group; record the server's PID, not a wrapper's.
- Store a start time with every PID file and compare it before killing.
- Before using or killing a port's listener, check its `/proc/<pid>/cwd` and start time.
- Use `--strictPort` and unusual ports for throwaway servers; never discard a server's stderr.
- Wait for readiness with a bounded loop on the real operation (HTTP 200, DB ping), never a fixed sleep.
- After a backend change, confirm the running process started after the change before reading results.
- Start long jobs with `run_in_background`, `systemd-run --user` or `setsid`; pass cwd and `PATH` explicitly.
- Keep one log per run, end it with `exit=<status>`, and watch it with `tail -n0 -F`; make every waiter match failure too.
- Do not edit the working tree, or any script, while a gate or job is running from it.
- Quote heredoc delimiters, choose a delimiter that cannot occur in the body, and pass values as arguments.
- Count escaping layers before generating code through the shell; prefer the Write tool for source files.
- Never put build logic in a long `sh -c '...'` string; run `bash -n` after editing shell scripts.
- Quote `.env` values with spaces or `<>|&;$`; parse config files instead of sourcing them.
- Never print secret values; report "set (N chars)".
- Assert the match count of every scripted edit; read `git diff -U0` after any bulk replace.
- Edit JSON and YAML with a parser; edit by content, not by line number.
- Run `find ... -print` before `find ... -delete`, and never combine `-prune` with `-delete`.
- Before cleaning caches, check running builds and other agent sessions; delete only regenerable data without asking.
- On ENOSPC, look for files truncated at 4096 bytes and for corrupted build caches.
- Validate build inputs before deleting outputs; swap results in atomically.
- Read every recorded or harness output and assert the end state from outside.

## Rules for CLAUDE.md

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
