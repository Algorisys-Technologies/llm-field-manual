# 16 · Containers, infrastructure and performance

> This chapter covers what happens when code leaves the editor: it runs in a container, behind a proxy, on a machine shared with other work, and someone asks why it is slow.
>
> An LLM agent can write a Dockerfile, a Caddy config or a "faster renderer" in minutes. The failures in this chapter come from the gap between "the image built" and "the system behaves":
>
> - a server that ignores SIGTERM
> - redirects that downgrade to http behind TLS
> - a cleanup command that deleted other people's volumes
> - optimisations planned before anyone measured
>
> The common thread is that the built artifact and the real topology are the test subject, not the source tree, and that a performance claim needs a measurement with a mechanism behind it.

## Mental models

### 1. A container is an ordinary Linux process with a different view

There is no container kernel. A container is a process tree that the host kernel shows a
different view of the world:

```
namespaces  -> what it can see: own PID numbering (it is PID 1 inside), mounts, network, hostname, users
cgroups     -> what it can use: memory.max, cpu.max, pids
overlayfs   -> its filesystem: read-only image layers + one writable upper layer
capabilities, seccomp -> which root powers remain
```

Recorded facts from a teaching session make this concrete: `uname -r` is the same inside and
outside; the container's process is PID 2519 on the host and PID 1 inside; `readlink /proc/PID/ns/*`
differs; `--memory 50m` appears as `52428800` in the cgroup's `memory.max`, and a 200 MB hog was
killed by the kernel under that limit; deleting a file in the container leaves a whiteout character
device in the overlay's upper layer; a hand-made `unshare` + chroot container fails with "cannot open
/dev/null" until you create device nodes; `--cap-drop ALL` removes root's powers. Everything in this
chapter follows from "it is just a process": it gets signals like a process, it sees only the files
mounted into it, and its runtime calls ordinary Linux tools.

### 2. PID 1 is special, and `docker stop` is a signal with a deadline

`docker stop` sends SIGTERM to the container's PID 1, waits 10 seconds, then sends SIGKILL (exit
137). The kernel does not apply default signal actions to PID 1 of a namespace: PID 1 receives only
signals it installed a handler for. So:

```
CMD /app/server          shell form -> /bin/sh -c "/app/server" is PID 1; sh does not forward SIGTERM
                                       -> 10 s wait, SIGKILL, exit 137, in-flight work cut by force
CMD ["/app/server"]      exec form  -> server is PID 1; with no handler SIGTERM is ignored or, in Go,
                                       the runtime's default exits at once (exit 2, requests cut)
exec form + handler      -> stop accepting, drain in-flight requests, exit 0 within a deadline
```

Graceful shutdown is code you write: catch SIGTERM, stop accepting, finish in-flight work, wait
for background tasks up to a deadline, exit 0.

### 3. Behind a TLS-terminating proxy, the app sees a different request than the browser sent

```
browser --https://app.example:8443--> Caddy (ends TLS) --http://app:3000--> container
                                                         request.url = http://app:3000/...
```

Every origin-sensitive decision (absolute redirects, the cookie `Secure` flag, CSRF Origin checks)
computed from `request.url` is now wrong. The proxy passes the real origin in `X-Forwarded-Proto` and
`X-Forwarded-Host`. The app must rebuild its public origin from those (trusting them only from the
proxy) or from a configured `APP_URL`. "Works in the container" does not test this path.

### 4. Each virtual network layer needs its own address range

A VM's user-mode network, a rootless container network, a Docker bridge and a VPN each run NAT
with a private subnet. If two layers claim the same range (for example both use `10.0.2.0/24`),
the routing table at some hop has two meanings for one address and packets go nowhere. List every
layer's subnet before you stack them.

### 5. Measure the shape of the cost before choosing the fix

A single timing tells you little. Run it at several sizes (N = 20, 100, 200, 1,000) and look at the
curve: linear growth per edit means something re-does all the work on every change. Then find which
component waits: CPU (`top`), locks (`SHOW PROCESSLIST`), DOM size (a profiler), memory bandwidth.
Timing noise is real: a loaded machine, a hidden browser tab (Chromium throttles background tabs),
debug builds, and other jobs on the same database all move numbers by large factors. A regression
is real when it repeats and you can name its mechanism.

### 6. Compute-bound and memory-bound phases scale differently

Some work scales with cores (batched matrix multiply, prompt processing in an LLM). Some is limited
by memory bandwidth (token-by-token generation): past a few threads, more threads only contend. A
single "threads" setting tuned for one phase is wrong for the other, and auto-detection on hybrid
CPUs (performance plus efficiency cores) can pick badly. Benchmark the phases separately.

## Lessons

### Running services in containers

#### Use exec-form CMD, handle SIGTERM, and set Go's memory limit yourself

**Seen in:** course-videos (once, measured on camera)

**What happened:** A Go server was stopped with `docker stop` one second into a three-second request. Shell-form CMD: 10.27 s, exit 137, request finished only because SIGKILL came late. Exec form without shutdown code: 0.46 s, exit 2, request cut (curl exit 52). Exec form with `signal.NotifyContext` and `srv.Shutdown(ctx)`: 2.32 s, exit 0, request finished, logs "shutting down... bye".

**What's beneath:** See mental model 2. With shell form, `sh` is PID 1 and does not forward SIGTERM. With exec form, the Go runtime's default handling of SIGTERM exits immediately. Only an explicit handler drains. Separately: with `--cpus=2`, Go 1.25 sets GOMAXPROCS to 2 (container-aware), but `--memory=256m` does not set `GOMEMLIMIT`, so the garbage collector does not know the limit and the process can be OOM-killed before it collects.

**Fix:**
```dockerfile
FROM gcr.io/distroless/static:nonroot
COPY server /app/server
ENV GOMEMLIMIT=200MiB
ENTRYPOINT ["/app/server"]
```
```go
ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, os.Interrupt)
defer stop()
go srv.ListenAndServe()
<-ctx.Done()
shutdownCtx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
defer cancel()
srv.Shutdown(shutdownCtx)
```

**Rule:** Exec-form ENTRYPOINT, a SIGTERM handler with a deadline shorter than the stop timeout, a non-root user, and an explicit `GOMEMLIMIT` in memory-limited containers.

#### Graceful shutdown: stop accepting, drain requests, wait for background work up to a deadline

**Seen in:** web-framework-port (once; same idea in the Node SSR image below)

**What happened:** After background tasks were added, a stopped server dropped work that was still running.

**What's beneath:** "Fire and forget" work has no owner at shutdown. Without a count of in-flight requests and a tracker for background tasks, exit is abrupt.

**Fix:** A serving state counts in-flight requests. On stop: refuse new connections, finish current requests, then wait for the background tracker until a configurable timeout (the upstream framework defaults to 20 s). Route the normal teardown through the same path so the full test suite exercises it, and test it in-process against a real socket.

**Rule:** Pair every fire-and-forget feature with a tracker that shutdown waits for, within a deadline.

#### Test the production artifact: health, stop time, persistence, and what leaked into the client bundle

**Seen in:** course-videos (once)

**What happened:** A plan for a Solid start-mode app with SQLite said "the Docker image runs" before anyone had run it. Checking found real gaps, including `Cannot find module '/app/scripts/seed.mjs'` (a file written after the image was built).

**What's beneath:** Many failures exist only in the built artifact. Server-only code can leak into the client bundle. Native modules (better-sqlite3) must be built for the image's libc. A Node entry without a SIGTERM handler is SIGKILLed after 10 s, which can interrupt SQLite writes. npm now blocks install scripts by default, so native builds need explicit approval.

**Fix:**
```bash
grep -rl -E 'better-sqlite3|argon2|SESSION_SECRET|drizzle' dist/client || echo none   # leak boundary
```
List the bare imports the server bundle still makes (those are the runtime deps the image needs). Add a `server.mjs` wrapper that handles SIGTERM. Run as the unprivileged `node` user with a volume at `/data`, a healthcheck, and a backup script that runs SQLite's integrity check. Then test: health endpoint, the full browser suite against the container, how long `docker stop` takes, and whether data survives a restart. Node 24's built-in `crypto.argon2Sync` removed a native dependency.

**Rule:** Do not write "deploys fine" until the image has passed the end-to-end suite and a stop/restart test.

**Working with the LLM:** The model corrected itself: "I wrote that before checking it. I'll confirm it once the build finishes." Ask for that distinction between planned and verified claims.

#### Behind a TLS-terminating proxy, rebuild the public origin; do not weaken CSRF

**Seen in:** course-videos (once)

**What happened:** A 17-step browser test passed against the dev server, the built server and the container. Behind Caddy on HTTPS only 1 of 17 passed. The network log showed `resp 400 http://app.localhost:8443/workspaces`: after login the redirect went to **http** on the HTTPS port, and the session cookie was `secure=true`.

**What's beneath:** See mental model 3. Redirects built from `request.url` downgraded to http; the browser then dropped the Secure cookie, or the HTTPS port rejected plain HTTP. The browser's `Origin: https://...` also did not match the origin the app computed, so server functions failed CSRF. The first workaround, listing the app URL as a "trusted origin", weakened CSRF protection instead of fixing the cause.

**Fix:** One middleware, first in the chain, that rewrites the request URL from `X-Forwarded-Proto` / `X-Forwarded-Host` (or a configured `APP_URL`), then remove the CSRF exception. Basic security headers went in the same place. Verify: a cross-site POST with `Origin: https://evil.example` got 403 and a same-origin POST got 200.

**Rule:** Run the end-to-end suite once through the real proxy on HTTPS before calling a deployment done.

**Working with the LLM:** The model caught its own false check: a `curl` CSRF probe returned 200 for both origins because the endpoint grep had come back empty, so both requests hit the home page. It then took the real endpoint URL from a browser session. When a security probe "passes" for both the good and the bad case, the probe is broken.

#### Never run daemon-wide prune commands to clean up your own test resources

**Seen in:** course-videos (once, high severity)

**What happened:** While removing its own test container, the agent ran `docker volume prune -f` with output hidden. It then had to tell the user: "That deletes every unused unnamed Docker volume on this machine... I hid the output, so I can't tell you what else went."

**What's beneath:** `prune` acts on the whole Docker daemon, not on a project. An anonymous volume left by any stopped or removed container, including the user's unrelated databases, counts as unused. Sending the output to `/dev/null` destroyed the only record of what was deleted.

**Fix:** Remove only what you created, by name: `docker rm -f -v <container>` (`-v` also removes that container's anonymous volumes), `docker volume rm <name>`, `docker network rm <name>`. Better: label everything you create and filter on the label.
```bash
docker run --label owner=agent-test ...
docker volume prune -f --filter label=owner=agent-test
```

**Rule:** No `prune`, `system prune`, `rm -rf $VAR` or `git clean -fdx` in cleanup; delete by explicit name or label, and never hide a destructive command's output.

**Working with the LLM:** The model treated "clean up after myself" as permission for a global action. It reported the mistake openly, which is right, but the rule must be in CLAUDE.md before the next session.

#### Symlinked inputs dangle inside a container that mounts one directory

**Seen in:** hobby-os-zig (once)

**What happened:** `build/` was full of symlinks into a sibling checkout. The disk-image step runs in Docker and mounts only `build/`.

**What's beneath:** A symlink stores a path, not data. Inside the container, a target outside the mount does not exist.

**Fix:** Find which linked files the container reads (only the kernel image) and replace that link with a copy: `cp --remove-destination "$(readlink -f build/bzImage)" build/bzImage`.

**Rule:** Before a containerised step, make sure every input it reads is a real file inside the mounted tree.

**Working with the LLM:** The model checked this before starting the build, so no build was wasted. Ask "what does the container actually see?" before every containerised step.

#### Container readiness: test the real operation after the image's init sequence

**Seen in:** hobby-os, crm-saas (several times across chapters)

**What happened:** A test hit `psql: FATAL: the database system is starting up` after a `select 1` loop had already succeeded.

**What's beneath:** The official Postgres image starts a temporary server to run init scripts, stops it, then starts the real server. A readiness loop can succeed against the temporary server, and the next query hits the restart. A container that is "Up" is not a database that accepts connections.

**Fix:** Retry the real query until it succeeds twice in a row, or check for the final server (for example the "ready to accept connections" message after init completed). Pinging inside the container with the DB's own client is more reliable than checking container status.

**Rule:** A readiness check runs the operation you need, after the image's own startup sequence has finished.

#### Wire a lint rule into whatever actually runs; with no CI, that is the Dockerfile

**Seen in:** crm-saas (once)

**What happened:** Asked to "add a lint rule" to a webapp with no linter, the first `npm run lint` failed with dozens of `Definition for rule '@typescript-eslint/no-explicit-any' was not found`. Later review found the rule missed dynamic `import("lucide-solid")` and that nothing ran the lint.

**What's beneath:** ESLint validates rule names in `// eslint-disable` comments; if the plugin defining them is not loaded, each directive is an error. `no-restricted-imports` sees only static import declarations. A lint rule that nothing runs is documentation.

**Fix:** A flat config that loads the `typescript-eslint` plugin with no rules enabled (so directives resolve), `reportUnusedDisableDirectives: "off"`, and only the one restriction; `no-restricted-syntax` with `ImportExpression[source.value='lucide-solid']` for dynamic imports. Prove it with a throwaway file holding one bad and one good import. In the Dockerfile: `npm run lint` before `npm run build`, then `npm prune --omit=dev` so ESLint does not ship.

**Rule:** Every new check gets a negative probe and a place in an automated gate.

#### ASP.NET Core looks for `wwwroot` under the content root, which defaults to the cwd

**Seen in:** an RPA experiment (once)

**What happened:** The web console returned 404, and the log said `The WebRootPath was not found: <repo>/wwwroot`.

**What's beneath:** `WebApplication.CreateBuilder` sets the content root to the current working directory, and the web root is `<contentRoot>/wwwroot`. Starting the published DLL from the repo root makes it look in the wrong place. This is mental model 7 of chapter 03 (inherited cwd) again.

**Fix:** Start with `--contentRoot <publish dir>`, or set `ContentRootPath = AppContext.BaseDirectory` in code. Test the start command from another directory.

**Rule:** Published services resolve their files from their own location, and their start command is tested from a different cwd.

**Working with the LLM:** The model reported the bug and asked before changing server code; the fix went into the start scripts the user had asked for.

### Building and running container tooling on a minimal system

#### Container runtimes assume a full util-linux and iproute2 userland

**Seen in:** hobby-os (once)

**What happened:** Running Docker's static release rootless inside the custom OS failed in sequence: `[rootlesskit:parent] error: failed to setup network ... nsenter ... ip tuntap add name tap0 mode tap: exit status 1`, then `runc create failed: ... pivot_root .: invalid argument`.

**What's beneath:** rootlesskit shells out to `nsenter` and `ip`. BusyBox versions of both lack `ip tuntap` and the options used, and `/dev/net/tun` was root-only. `pivot_root(2)` cannot move the initial ramfs, because that is the namespace root that can never be unmounted. A system running from memory must use a move-mount plus chroot instead, which runc does when `DOCKER_RAMDISK=true`.

**Fix:** Build real iproute2 and util-linux `nsenter`/`unshare` into the image; make `/dev/net/tun` mode 0666; add the needed kernel options (overlayfs, veth, bridge, netfilter, tun); set `DOCKER_RAMDISK=true` when the root is a ramdisk. Implement `newuidmap`/`newgidmap` as ordinary programs that ask the privileged admin service, which allows only the caller's own id and its `/etc/subuid` block, instead of setuid binaries. Fetch images with a small registry client and `docker load` so tests run offline. Postgres then ran as subordinate uid 100069 with a reachable published port.

**Rule:** When a minimal userland replaces coreutils, expect container tooling to call GNU/util-linux semantics, and supply the real tools.

**Working with the LLM:** The model formed the right hypothesis from `strings rootlesskit | grep nsenter` before adding packages. Reading what a binary shells out to is a cheap first step.

#### Stacked NAT layers must not share a subnet

**Seen in:** hobby-os (once)

**What happened:** After adding netfilter support and a self-contained `iptables`, containers still could not reach a server outside the VM.

**What's beneath:** rootlesskit's default network is `10.0.2.0/24`, the same range QEMU's user-mode network gives the guest (10.0.2.15 via 10.0.2.2). See mental model 4.

**Fix:** Move the rootless network to another range (rootlesskit `--cidr=...` through `DOCKERD_ROOTLESS_ROOTLESSKIT_FLAGS`), assert outside reachability in a test, and record the clash in the spec. Two side lessons from the same fetch script: guard empty variables (`[ -n "$V" ] || exit 1`; an empty version gave `curl: option -o: is badly used here`), and some sites return 403 to curl's default User-Agent.

**Rule:** When stacking VM, container and VPN networks, list each layer's subnet and make them disjoint.

#### In library directories, some `.a` and `.so` files are linker scripts

**Seen in:** hobby-os (once)

**What happened:** Shipping glibc development files and kernel headers failed twice: `rsync: not found` → `make[1]: *** [...: headers_install] Error 127`, then `strip` failed on `libm.a`.

**What's beneath:** The kernel's `make headers_install` uses rsync; exit 127 inside make means a missing program, not a code bug. In glibc, some `.a` and `.so` names are GNU ld linker scripts (text such as `GROUP ( libm-2.xx.a libmvec.a )`) that let one library name pull in several parts. `strip` cannot parse text.

**Fix:** Run `make headers` and copy the sanitised `.h` files yourself (or add rsync to the image). Before stripping, detect scripts and copy them unchanged:
```sh
for f in *.o *.a; do
  if head -c 200 "$f" | grep -q "GNU ld script"; then cp "$f" "$dev/lib/$f"
  else strip --strip-debug -o "$dev/lib/$f" "$f"; fi
done
```

**Rule:** Check file types before running binary tools over a library directory; read exit 127 as "command not found".

#### Verify the target distribution's real tools before writing about them

**Seen in:** course-videos (several times)

**What happened:** Planning a Linux course for Ubuntu 26.04. That release ships the Rust uutils coreutils for some commands (`ls` resolves to `/usr/lib/cargo/bin/coreutils/ls`) while others stay GNU, so messages differ from older tutorials. The official Docker image has no `sudo`. An earlier README claim that `cp`/`mv` were also Rust turned out wrong when checked with `type -P`.

**What's beneath:** Distributions change base tools between releases. Tutorials and model memory describe older releases.

**Fix:** Check claims in `docker run --rm ubuntu:26.04`; for server topics without a VPS, use local KVM VMs from the verified official cloud image, a test ACME server for HTTPS, and label any re-enactment as such on screen. Check `/dev/kvm`, RAM and disk first.

**Rule:** Every terminal output shown for a release comes from that exact release.

#### A recorded demo must show exactly the command that ran

**Seen in:** course-videos (several times)

**What happened:** Recorded Docker outputs had to be redone: `docker top shelf -o uid,args` errored ("Couldn't find PID field in ps output"; a `pid` column is required); the displayed build command omitted the real `--no-cache`; `docker images` listed a leftover tag from a manual test; a limits demo trimmed log lines to start at a key the command does not print first; a rebuild test left a temporary line in `main.go`.

**What's beneath:** A harness that edits files or adds flags behind the scenes produces outputs that do not match what viewers can reproduce. Leftover state from manual tests leaks into "clean" runs.

**Fix:** Keep a "parts to re-record" table, fix the harness, re-run only those parts, remove temporary edits when a run stops, and warn the user not to commit files the harness edits mid-run.

**Rule:** Read every recorded output; the displayed command, its flags and the full output must be what actually ran.

### Performance

#### A slowdown is a finding: isolate it before you fix it, and before you dismiss it

**Seen in:** web-framework-port (several times), code-agent (once)

**What happened:** In web-framework-port a test suite jumped from about 10 s to a minute, and the MariaDB run took 20-60 s against 6 s on MySQL. The causes differed: one was real (a TLS fallback on every connection), one was noise (container load), and some were inherent (MariaDB DDL is slower in a container; P-256 handshakes are slow in debug builds). In code-agent, an index test file went from 9 s to 75-100 s after embedding tests were added, though everything passed.

**What's beneath:** Wall time mixes your code with the machine's other work. Load average 6-9 from a background embedding run and a CPU-hosted model was enough to make every test slower. Without per-component timing, "slow" cannot be attributed.

**Fix:** Time each component alone (`cargo test -- --list`, then each test with `--exact`; each DB server separately), time the suspect operations directly (`CREATE/DROP DATABASE`), watch `SHOW PROCESSLIST` for lock waits during a run, and check `top` for other load. Change code only when the slowdown repeats and has a mechanism.

**Rule:** Reproduce a perf change twice, find the waiting component, and check machine load before blaming or excusing the code.

#### Measure cost against object count before planning a rewrite

**Seen in:** paint-app (several times)

**What happened:** The user asked for "faster rendered shapebuilder". The plan put "measure where vector rendering time goes" before a new GL renderer. A browser test timed one move and one undo at N = 20/100/200 shapes: 102/458/1133 ms, linear in N.

**What's beneath:** Linear growth per edit meant every edit re-rasterised every path through the brush engine. The cost was the work's shape, not the rasteriser's speed. In a later measurement at 1,000 shapes, the same method overturned a roadmap plan for a GPU rasteriser.

**Fix:** Render an all-vector layer in one Canvas 2D pass and upload it once, as text layers already did. That reused an existing path and met a 100 ms budget, which stayed in the suite as a test.

**Rule:** Before a renderer or engine rewrite, measure a scaling sweep, find the O(N) step, and turn the budget into a test.

#### Profile in a foreground tab with paired runs; DOM size often beats computation

**Seen in:** tutorial-channel (once)

**What happened:** A lecture planned "measure, then `useMemo`" on a 10,000-row table. First measurements swung widely with how long the page had been open. The React Profiler then showed the pager rendered 2,002 buttons.

**What's beneath:** Chromium throttles timers and rendering in hidden tabs, so a tab left in the background all day measures nonsense. The largest cost was the number of DOM nodes, not the array work memoisation would save.

**Fix:** Bring the tab to the front and measure variants back to back on one fresh page with a `<Profiler>` logging commit durations. A windowed pager took a checkbox commit from 200 ms to 20.2 ms and keystrokes from 171.6 ms to 26.6 ms; memo's marginal effect was then measured separately. The lecture was rewritten around the real finding.

**Rule:** Measure before memoising, in a foreground tab, with paired runs on one page.

#### Tune CPU inference threads per phase on hybrid CPUs

**Seen in:** code-agent (once)

**What happened:** Local agent turns took minutes: about 2,350-token prompts read at about 20 tok/s and output at about 6 tok/s. The server had auto-picked 2 threads on an i5 with 2 performance cores (4 threads) and 8 efficiency cores.

**What's beneath:** See mental model 6. Prompt processing is batched matrix work and scales with threads. Token generation is limited by memory bandwidth and peaks early.

**Fix:**
```bash
llama-bench -m model.gguf -t 2,4,6,8,10,12 -p 512 -n 64 -r 2 -o md
llama-server ... --threads 6 --threads-batch 10     # leave cores for the desktop
```
Prompt speed kept improving up to 12 threads; generation peaked at about 6 threads (about 10.5-10.9 tok/s against 7.2). A live 3,286-token prompt then read at 31 tok/s. The start scripts validate the values (non-numeric input is refused). Side notes: the prompt cache is not reused when the system prompt changes between modes, and several slots (`-np 4`) reduce cache reuse.

**Rule:** Never trust auto thread detection on hybrid CPUs; benchmark a thread sweep and set generation and batch threads separately.

## Checklist

- Use exec-form `ENTRYPOINT`/`CMD`; handle SIGTERM with a deadline shorter than the stop timeout.
- Time `docker stop` and check the exit code (137 means SIGKILL).
- Set `GOMEMLIMIT` (or the runtime's equivalent) explicitly in memory-limited containers.
- Run containers as a non-root user; mount data on a volume; add a healthcheck.
- Test data survival across a container restart.
- Grep the client bundle for server-only identifiers after every production build.
- Run the end-to-end suite once against the built image and once through the real TLS proxy.
- Rebuild the request origin from `X-Forwarded-*` (or `APP_URL`) instead of adding trusted-origin exceptions.
- Remove Docker resources by name or label; never run `prune` without a label filter, and never hide its output.
- Check that every file a containerised step reads is a real file inside its mounts.
- Wait for a database container with the real query after its init sequence, not on "Up" or the first ping.
- Give each stacked virtual network (VM, containers, VPN) a disjoint subnet.
- Check file types before stripping or post-processing library directories; read exit 127 as "command not found".
- Start published services from a different cwd to prove they find their own files.
- Put new lint rules into an automated gate and prove them with a negative probe.
- Reproduce a slowdown twice and time components separately before changing code.
- Check machine load and background tabs before trusting a timing.
- Measure at several sizes to find the cost curve before planning a rewrite.
- Keep performance budgets as tests.
- Benchmark thread counts per phase instead of trusting auto-detection.

## Rules for CLAUDE.md

- Never run `docker system prune`, `docker volume prune`, `docker image prune` or similar daemon-wide cleanup. Remove only containers, volumes and networks you created, by name or by a label you set (`--label owner=agent-test`), and never send a destructive command's output to `/dev/null`.
- Write Dockerfiles with exec-form `ENTRYPOINT`, a non-root user, and a server that handles SIGTERM by draining work within a deadline. Verify by timing `docker stop` and checking the exit code is 0.
- Do not claim an image or deployment works until it has passed the end-to-end suite as built, and once through the production reverse proxy on HTTPS.
- Behind a reverse proxy, derive the public origin from trusted `X-Forwarded-Proto`/`X-Forwarded-Host` or a configured `APP_URL`. Do not add CSRF trusted-origin exceptions to make tests pass.
- After a production build, grep the client bundle for server-only modules and secret names, and report the result.
- Before a containerised build step, list the files it reads and make sure none are symlinks pointing outside the mount.
- Wait for database containers with the real query, retried until it succeeds twice, not with container status.
- When stacking VMs, containers and VPNs, list each network's subnet and keep them disjoint.
- Before attributing a slowdown to code, rerun it, time each component separately, and check machine load; report noise as noise.
- Before proposing a performance rewrite, measure a scaling sweep (several input sizes) and name the step that grows. Encode the agreed budget as a test.
- Measure browser performance only in a foreground tab, with paired runs on one fresh page.
- State the evidence level for every claim: planned, compiled, ran locally, ran in the image, ran behind the proxy.
