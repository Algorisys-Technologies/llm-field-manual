# 15 · Security and privacy

> This chapter covers the security and privacy lessons from real sessions:
>
> - secrets that an agent handles
> - CSRF and other cross-site attacks
> - input that looks trusted but is not
> - authorisation that lives in configuration
> - personal data in logs and lists
> - the software supply chain
>
> An LLM agent writes code fast and favours convenience. It widens a dev server's file root so one import works. It reads a `.env` to find one setting. It runs `npm install` on a package nobody has vetted. Most holes in these sessions came from such small steps, and most were caught by a review that sent real requests rather than reading code.
>
> To steer the agent you need the mechanisms underneath: who controls an input, which credentials the browser sends on its own, where secrets leak, and what a checksum or signature really proves.

## Mental models

### Every input has an owner: find the trust boundary

A security bug is almost always data that crosses a trust boundary without a check. The hard part is to see the boundary, because many inputs look internal:

```
 trusted                         |  NOT trusted (someone else controls it)
---------------------------------+-------------------------------------------------
 user-level editor settings      |  .vscode/settings.json in a cloned repo
 your code's own constants       |  regexes and field keys an admin typed into a form
 the bytes you just verified     |  the manifest inside a file the user opened
 your git config                 |  .git/config, hooks, filters of a repo you index
 the filename table you ship     |  file contents ("sniffing") and app self-registration
```

Ask one question about each value: "who can change this, and does the code treat it with that level of trust?" An admin-authored regex runs in every end user's browser. So the admin is an attacker against every client, and the regex is untrusted input. A repository's `.git/config` can name a program for git to run (`core.fsmonitor`, hooks, `core.sshCommand`). So `git status` in a hostile clone runs the attacker's code. (Chapter 04 covers hardened git runners.)

### Ambient credentials are what make CSRF possible

The browser attaches cookies to a request on its own, even when another site starts the request. That is the whole of CSRF. A credential that the page must add itself, such as an `Authorization: Bearer` header, is never sent by the browser on its own. So a request that carries one cannot be forged from another site.

```mermaid
flowchart LR
  E[evil.example page] -->|form POST, text/plain| B[Browser]
  B -->|adds session cookie by itself| S[your API]
  E -.->|fetch with Content-Type: application/json| P{CORS preflight}
  P -.->|server does not allow evil.example| X[blocked]
```

Some consequences follow:
- A token in the **query string** proves nothing. An attacker can build any URL, and URLs leak into logs, `Referer` headers and history. A CSRF token must come from the body or a header.
- An HTML form can send only `application/x-www-form-urlencoded`, `multipart/form-data` or `text/plain`. A cross-site `application/json` request needs a CORS preflight, which your server refuses. So an endpoint that accepts **only** `application/json` cannot be called by a cross-site form.
- Endpoints with no session, such as sign-in, still need protection. "Login CSRF" signs the victim into the attacker's account.
- Modern browsers also send `Sec-Fetch-Site` and `Origin`. A server can refuse writes that the browser marks as `cross-site`.

### Secrets leak through side channels, not through the code that uses them

The code that uses a secret is rarely the leak. The leaks are the paths next to it:

| Channel | How the secret gets there |
|---|---|
| Process list | `--api-key X` on a command line: any local user can read `/proc/<pid>/cmdline` |
| Error messages | an HTTP client error contains the full URL, so a webhook token or `user:pass@` lands in the log |
| URLs | query-string tokens end up in access logs, `Referer` and browser history |
| Agent transcript | `cat .env` puts the value in the conversation, which may be stored or shared |
| Git history | a secret deleted from HEAD still lives in every older commit |
| Recorded outputs | test fixtures, screenshots and demo transcripts capture live tokens |
| Audit logs | an append-only log cannot be cleaned later |

Secrets belong in files with mode 0600 or in environment variables. Error paths run through a redactor. An agent answers questions about secrets with **names, presence and hashes**, never values.

### A checksum proves sameness; only an independent source proves authenticity

A SHA-256 proves that the bytes you have equal the bytes the hash was made from. If the tarball and its `.sha256` come from the same host, an attacker who owns the host replaces both. Real assurance needs a second, independent party: a distribution's own record of the hash (Fedora's `sources` file), the publisher's API digest for a release asset, or a GPG or Ed25519 signature from a key you already hold. A signature in turn proves who made the bytes, not that they are the newest. An attacker can replay an old, validly signed image with known holes. So an update format must also carry a version **inside the signed part**, and the installer must refuse anything that is not newer.

One number is worth knowing by heart: `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` is the SHA-256 of zero bytes. If a hash check "fails" and this is one of the two values, your download was empty (often a 404 that `curl` without `-f` saved as an empty file).

### Unknown must be a state that denies

Many authorisation bugs share one shape: an empty or failed lookup turns into "allowed". A requirements table with no rows reads as "no credentials needed". A permission check that throws lets the request go on. A corrupt config is read as "no rules". The fix is the same each time. Make "undefined", "not published" and "error" separate states, and make each of them refuse. This is OWASP's new 2025 category A10, Mishandling of Exceptional Conditions. Failing closed must still not lock everyone out. A corrupt stored config should fall back to a safe built-in default, not return an error on every request.

### Scanners are triage, and "0 findings" can be a crash

Heuristic scanners (grep-based OWASP checks, `npm audit`, `govulncheck`, gitleaks) aim for high recall and low precision. They list candidates and they miss logic bugs. In one review the real High finding, a delete-by-ID with no tenant check, came from reading the risky class of code by hand. Scanners also fail silently: trufflehog on a bare mirror printed "failed to stat .git" and reported nothing. Always read the scanner's stderr, and treat "0 findings" as evidence only when the tool clearly ran.

## Lessons

### Secrets in the agent's hands

#### Answer questions about secrets with names, presence and hashes, never values

**Seen in:** a YouTube-content repo, collab-docs, nl-to-sql, a stickman video project (several times)

**What happened:** A user asked whether a voice ID in another repo's `.env` matched the one here. The project rule says never `cat` a `.env` and never print secrets. In another session the user put an API key in `.env.temp` for the agent to move into `.env`.

**What's beneath:** Everything an agent prints goes into the transcript, and the transcript may be stored, shared or shown on screen. Equality survives hashing, so you can compare two secrets without revealing either. Presence ("is it set?") and format ("does it start with `sk-`?") can be checked without printing the value.

**Fix:**
```bash
grep -oE '^[A-Z_]*VOICE[A-Z_]*=' .env | sed 's/=$//'      # key names only
grep -c '^OPENAI_API_KEY=.\+' .env                         # set or empty
sed -E 's/=.*/=<hidden>/' .env.temp                        # show the shape, mask values
python3 -c 'import hashlib,sys; ...'                       # compare sha256, print match/no-match
git diff --cached | grep -cF "$KEY"                        # must print 0 before commit
```
Move the key with a small script that checks its format and writes it without echoing it.

**Rule:** An agent routes secrets but never displays them. It reports names, counts and hash matches.

**Working with the LLM:** Put "never print secret values; compare by hash" in CLAUDE.md. Once written, the model follows it reliably, even inside ad-hoc Python snippets.

#### Learn configuration from code and scripts, not from `.env` files, and respect a denial

**Seen in:** erp-port (once)

**What happened:** `cat infra/.env | grep -i DATABASE_URL` was blocked by Claude Code's auto-mode classifier: "Permission for this action was denied ... Reason: [Unauthorized Access]."

**What's beneath:** `.env` files hold credentials. Reading one to get a single non-secret value still pulls every secret in it through the tool output. The classifier treats it as unauthorised access whatever the intent.

**Fix:** Find how the setting is used instead: `grep -n DATABASE_URL backend/cmd/migrate/main.go`, `cat scripts/test-backend.sh`, `docker ps` for service names.

**Rule:** Learn config from code, scripts and running services. When a security control says no, take a different legitimate route. Do not look for a workaround that reaches the same data.

#### Before the first push, grep the full history for the real secret values

**Seen in:** nl-to-sql (recurring on every sync), a private code-agent project (once)

**What happened:** Before creating a private org repo and pushing, Claude dumped `git log -p --all` to a temp file and grepped it for the actual value of every `*KEY*|*PASSWORD*|*TOKEN*` variable in the `.env` files, printing only counts. In another project, a day of work had piled up in a folder that was never a git repo. Live secrets sat in a dev env file, an inference key file, an editor config and Playwright screenshots.

**What's beneath:** Pattern scanners know the shapes of well-known tokens (`ghp_...`, `AKIA...`). They do not know your internal token format or a random 32-byte key. Your real values are the only exact search terms. `git grep --cached` searches exactly what the next commit will hold, and `git log -p --all` covers every commit on every ref.

**Fix:**
```bash
git grep --cached -nF -e "$(cat .dev/inference.key)" -e "$LIVE_TOKEN_PREFIX"   # before first commit
git log -p --all > "$SCRATCH/hist.txt"; grep -cF "$VALUE" "$SCRATCH/hist.txt"  # before first push
```
Extend `.gitignore` before `git init && git add -A`. Recommend revoking any token that was ever printed in the conversation.

**Rule:** Before a first push or a visibility change, search the index and the whole history for the actual secret values, and print counts only.

**Working with the LLM:** The model should have noticed "not a git repo" early. It was in the first compaction summary. Ask the agent to check `git status` at the start of every project session.

#### Scrubbing history before going public: scan, back up, rewrite, then hunt every ref

**Seen in:** a repo-consolidation project (once, many repos)

**What happened:** Private repos were to become public. Two had committed SQLite `.db` files with personal data. The rewrite hit several traps. trufflehog failed silently on bare mirrors until `--bare` was passed. `git bundle verify` reported 45 failures because it ran outside a repo. Old commits stayed reachable from stale `remotes/<deleted-remote>/*` refs. A "safety" tag of the old history would have leaked the files on the next `git push --tags`. GitHub keeps old commit SHAs and PR commits viewable.

**What's beneath:** A commit is reachable, and so gets pushed, as long as any ref points to it: branches, tags, remote-tracking refs, stash, notes. `filter-repo` rewrites the refs it is given. Anything else still pins the old objects. On the server side, GitHub keeps PR refs and cached views. Only GitHub Support can purge them.

**Fix:** (1) `git clone --mirror`, then run gitleaks and trufflehog over full history. Sort each finding as placeholder, false positive or real. (2) Make full bundles, check their checksums, test one restore, and store them in a never-public backup repo. (3) Run `filter-repo`. Check commit counts and authors, and rescan. (4) Delete stale refs and safety tags, then check `git rev-list --all`. (5) Re-download from GitHub and confirm no branch has the files. (6) Draft the GitHub Support request with the SHAs.

**Rule:** Gate publishing on a recorded scan. Back up before any force-push. After a rewrite, check every ref, not just the branches.

**Working with the LLM:** "0 findings" from a tool that errored looks the same as a clean result. Tell the agent to read every scanner's stderr.

#### Keep secrets out of argv; give every service behind a gateway its own key

**Seen in:** a private code-agent project (once)

**What happened:** A gateway in front of a local llama-server had auth, a model allowlist, limits and an audit log. Any local process could still call llama-server on `127.0.0.1:8788` directly and skip all of it.

**What's beneath:** Binding to loopback limits the *network*, not other users or processes on the same machine. A secret passed as `--api-key X` can be read by every user through `ps` or `/proc/<pid>/cmdline`. A file with mode 0600 can be read only by its owner.

**Fix:** The dev start script creates a random key once in `.dev/inference.key` (umask 077). llama-server starts with `--api-key-file`. The gateway reads the key from an env var and sends it as a bearer token. Verified: a direct call without the key, or with a wrong one, gives 401. Through the gateway it gives 200. The key appears in neither the logs nor the process list.

**Rule:** Loopback is not authentication. Every internal service gets its own credential, passed by file or env, never by argv.

#### A tool that starts writing secrets to disk needs an ADR, mode 0600 and a permission check at start

**Seen in:** nl-to-sql (once)

**What happened:** An on-prem agent gained a setup screen that saves database DSNs and a token. Before this, secrets lived only in environment variables.

**What's beneath:** Moving secrets to disk changes the threat model: backups, other users, editors and `git add` can all see the file now. OpenSSH refuses a private key that others can read for the same reason. Loose permissions mean the file may already be exposed.

**Fix:** A threat model and ADR came first, agreed with the user. The agent writes `agent.secrets` with mode 0600 through a temp file and rename (atomic). On Unix it refuses to start if `mode & 0o077 != 0`, in a file behind `//go:build !windows`. The hand-edited `agent.yaml` holds no secrets. Saving fails if `agent.yaml` changed on disk since it was read.

**Rule:** Secrets files are written atomically with owner-only mode, checked at startup like SSH keys, and kept separate from files people edit by hand.

#### Every error path that formats a URL or connection string must go through a redactor

**Seen in:** web-framework-port (several times)

**What happened:** Upstream Laravel has tests named `failures_never_show_the_webhook_url` (Slack) and `lookups_fail_for_undefined_and_invalid_connections_without_revealing_credentials` (Redis). The port had to match them.

**What's beneath:** A Slack webhook URL is a bearer secret: whoever has it can post. Redis and database URLs carry passwords in the `user:pass@` part. HTTP client errors include the URL by default. Error text then flows into logs, debug pages, test output and error trackers.

**Fix:** The HTTP client's error formatter drops userinfo and the query string. Slack failures name the route, not the webhook. Redis errors name the connection, not its URL. Port the upstream tests that assert this.

**Rule:** Redact URLs in errors by default, and add a test that searches the error text for the secret.

#### Hash bearer tokens at rest; keep slow KDFs for passwords

**Seen in:** a private code-agent project (once)

**What happened:** VS Code extensions cannot use browser cookies, so the console needed API tokens next to its `__Host-` session cookie and CSRF header.

**What's beneath:** A random 256-bit token cannot be guessed, so a fast SHA-256 is enough to store it. A leaked database row still does not give a usable token. Human passwords have little entropy, so they need a slow KDF (argon2id) to make guessing expensive. Session IDs are bearer secrets too, so storing them hashed means a database leak gives no live sessions. And as the mental model explains, a request that authenticates by `Authorization` header cannot be forged cross-site.

**Fix:** Tokens have a name and an expiry (7 to 365 days). They are shown once, stored as SHA-256 and revocable from a console page. The `CurrentUser` extractor accepts a cookie session or `Bearer tok_...`. The CSRF middleware skips bearer-authenticated requests. The editor keeps the token in VS Code `SecretStorage`.

**Rule:** Hash every bearer secret at rest. Use slow KDFs only for low-entropy secrets. CSRF protection is for ambient credentials.

### CSRF and cross-site requests

#### A CSRF token must come from the body or a header, never the query string

**Seen in:** web-framework-port (once)

**What happened:** A ported session/CSRF test failed: a `_token` supplied in the query string was accepted.

**What's beneath:** The framework's generic `inputValue` helper merged body and query, which suits ordinary form fields. For a CSRF token it breaks the threat model: an attacker can build a URL but cannot read the victim's token. Query-string tokens also leak through logs and `Referer`.

**Fix:** Read `_token` from body input only, or from the `X-CSRF-TOKEN` / `X-XSRF-TOKEN` headers. Checked on the real server: a GET sets the session cookie and a cross-site POST gets 419.

**Rule:** Security-sensitive inputs need an explicitly restricted source. Never read them through a "merged input" helper.

#### Sign-in needs CSRF protection too: accept only `application/json`

**Seen in:** nl-to-sql (once)

**What happened:** An OWASP review found that sign-in had no CSRF token (there is no session yet) and that the JSON decoder read any body. Another site could post a `text/plain` form and sign a visitor into the attacker's account.

**What's beneath:** Login CSRF is subtle. The victim then works inside the attacker's account, and any data they enter is visible to the attacker. A form can send `text/plain` with a body that happens to parse as JSON. A cross-site request with `Content-Type: application/json` needs a CORS preflight, which the server does not allow.

**Fix:** Write the spec rule first. Then add a test over `text/plain`, `text/html`, `application/jsonx` and an empty content type, then the fix in the shared `decodeJSON` that every endpoint uses. Confirm the frontend client already sends the header.

**Rule:** Session-less endpoints need CSRF protection. Requiring `application/json` in the shared decoder is a cheap, global way to get it.

#### Refuse writes the browser marks as cross-site

**Seen in:** a client project with dynamic forms (once)

**What happened:** A review found that another site could make the browser create drafts through the API.

**Fix:** A middleware rule refuses state-changing requests whose `Sec-Fetch-Site` (or `Origin`) says cross-site, plus a strict `Host` check.

**What's beneath:** `Sec-Fetch-*` headers are set by the browser, and page script cannot forge them. They give the server a direct statement of where the request came from. That makes them a strong second layer on top of SameSite cookies and tokens.

**Rule:** Check `Sec-Fetch-Site`/`Origin` on every state-changing route that uses cookies.

### Input that looks trusted but is not

#### Admin-authored regexes are untrusted code for every client: check for catastrophic backtracking

**Seen in:** a client project with dynamic forms (once)

**What happened:** Admins write validation regexes that run in end users' browsers. `^(a+)+$` froze a tab for 16 seconds. After a "nested quantifier" check was added, `([a-z]|[a-z0-9])+` and `(a|ab)+` still got through.

**What's beneath:** JavaScript and most other regex engines backtrack. When a quantified group can match the same text in more than one way (nested quantifiers, or alternatives that overlap), a failing match tries an exponential number of splits. This is ReDoS. Overlapping alternation inside a repeated group is the same hazard as nesting, so a check for one shape misses the other.

**Fix:** The slow-pattern check also refuses quantified groups whose alternatives overlap. It runs in both TS and Go, so client and server agree, and the error message names the reason.

**Rule:** Treat user- or admin-supplied patterns as untrusted. Refuse ambiguous quantified groups, or run them in a linear-time engine (RE2-style) with a timeout.

#### Plain JS objects used as maps inherit `constructor`, `__proto__` and friends

**Seen in:** a client project with dynamic forms (once)

**What happened:** A form field keyed `constructor` read `Object`'s built-in constructor as its answer, so the form could never be submitted.

**What's beneath:** `answers[key]` on a plain `{}` walks the prototype chain. Keys like `constructor`, `toString` and `hasOwnProperty` always "exist". `__proto__` as a key can go further and change the prototype (prototype pollution).

**Fix:** Use `Object.create(null)` or a `Map` for user-keyed data, check with `Object.hasOwn`, and reserve built-in names in the key validator.

**Rule:** Never use a plain object as a dictionary for user-controlled keys.

#### CSV exports must neutralise formula cells

**Seen in:** a client project (ticket system) (once)

**What happened:** The spec said "export cells cannot be formulas". The test titles were `=HYPERLINK("x")`, `+cmd /c calc`, `-2+3+cmd`, `@SUM(A1)`, `\tTabbed` and `\rReturned`.

**What's beneath:** Excel and LibreOffice treat a cell that starts with `=`, `+`, `-`, `@`, tab or carriage return as a formula. A user-controlled title can then run DDE or HYPERLINK payloads on the auditor's machine when they open the export. CSV quoting does not help, because quoting is about delimiters, not formulas.

**Fix:** Prefix such cells with `'` when writing. Use the standard CSV writer for quoting. Test by parsing the output back with a CSV reader.

**Rule:** Any CSV a human may open in a spreadsheet escapes leading `= + - @ \t \r`.

#### Validate a container file's offsets and sizes before trusting its manifest

**Seen in:** paint-app (once, extended later for new chunk types)

**What happened:** `.paint-app` files are a header, a deflated JSON manifest and chunks. The readers trusted the manifest, so a damaged or hostile file could hang or exhaust the tab: huge declared sizes, chunk references outside the file, an absurd canvas size.

**What's beneath:** A decompression bomb is small on disk and huge once inflated. If you inflate first and check after, the damage is already done. Every offset in a manifest is attacker-controlled until it is compared with the real byte length.

**Fix:** A shared `container-guard.ts` checks the magic bytes and that the declared manifest span fits the file. It stream-inflates with a hard cap and aborts once the cap is exceeded. It then checks the schema, the canvas size, and every chunk reference against the real length. It throws a `FileFormatError` that the UI shows to the user. End-to-end tests corrupt specific fields of a real file. When a new chunk list was added later, the guard had to learn about it too.

**Rule:** Readers of user-supplied binary formats cap size while decoding, bounds-check every offset, validate the schema, and raise a readable error.

#### Opening files safely: an explicit extension table, no execution, no content sniffing, no shell

**Seen in:** hobby-os (once)

**What happened:** The home-grown file manager gained "Enter opens the file".

**What's beneath:** Desktops have known risks here. Executable files run on double-click. Content sniffing lets a disguised file pick a dangerous handler. Apps register themselves as handlers and hijack types. Paths passed through a shell allow injection.

**Fix:** A plain table maps filename endings to applications: a system file, with a user file that wins. A file is never run, even if it is executable. Nothing is guessed from contents. Applications cannot register themselves. The path goes as one argv element, never through a shell. With no handler, the status line says so.

**Rule:** File-open dispatch should be explicit, controlled by the user, and exec-without-shell.

#### In editor extensions, workspace settings are attacker-controlled

**Seen in:** a private code-agent project (once)

**What happened:** A thin VS Code client sends a bearer token to a server.

**What's beneath:** `.vscode/settings.json` comes from whatever repo the user cloned. If the server URL could be set there, a malicious repo could redirect the user's token to its own host. Paths returned by the server could point outside the workspace, directly or through symlinks.

**Fix:** Read the server address only from user (global) settings. Require https except for loopback. Send the token only to that origin and refuse redirects. Keep the token in `context.secrets`. Validate responses with a strict schema and a size cap. Show model text as plain text. Open a server-supplied path only if its `realpath` lies inside a workspace folder. Check the packaged VSIX with `unzip -l`: `vsce package --no-dependencies` had dropped the runtime dependency `zod`.

**Rule:** Never let workspace content decide where credentials go. Canonicalise paths before you compare them.

**Working with the LLM:** Claude did not install the extension into the user's editor without asking, and said "I haven't tried it inside VS Code" instead of claiming it was done.

#### Never widen Vite's `server.fs.allow` to the repo root

**Seen in:** a private code-agent project (once)

**What happened:** To import a shared theme from outside the app folder, Claude set `fs: { allow: [repoRoot] }`. Its own OWASP review then showed `curl http://127.0.0.1:5173/@fs/<repo>/scripts/dev.local.env` returning 200, along with logs and `Cargo.toml`.

**What's beneath:** Vite's dev server serves any file under `fs.allow` through the `/@fs/` prefix. The default `fs.deny` covers names like `.env`, `.env.*` and `*.{crt,pem}`, so a custom name such as `dev.local.env` is not protected. Another local user, or a malicious web page using DNS rebinding, can fetch it.

**Fix:** Allow only `[appDir, themesDir]`, add `fs.deny: ['*.env', '.dev/**', '*.pem', '*.key']`, and confirm with curl that the files now return 403 while the theme still loads.

**Rule:** Whitelist exact directories for dev-server file access, and probe `/@fs/<secret file>` with curl after every config change.

**Working with the LLM:** The model made the hole for convenience and then caught it in a self-run review that used live HTTP probes. Ask for reviews that send real requests, not just reviews that read code.

#### An iframe with a CSP is not a complete network seal

**Seen in:** browser-tools (twice, different tools)

**What happened:** The HTML/JS playground promises "no uploads". Its agent found that sandboxed user code could still send data out. A separate idea, "dark mode for any website", hit the same browser rules from the other side.

**What's beneath:** Two channels escape a frame's CSP. Navigation (`location = ...`, meta refresh) sends one request before the frame can be stopped. `RTCPeerConnection` (WebRTC) is not governed by `connect-src`. In the other direction, a cross-origin iframe cannot be styled, and "paste a URL" needs a proxy, which breaks the no-uploads promise.

**Fix:** Claude interrupted its status updates to report the leak at once and named both channels. For dark mode, the design became a bookmarklet that applies an `invert + hue-rotate` filter through CSSOM, with stated limits.

**Rule:** Before building, check the browser security model for the obvious version of an idea. Close navigation and WebRTC separately, or disclose them honestly.

**Working with the LLM:** Report privacy findings the moment they are found, not in the final summary.

### Authorisation and privacy by design

#### When authorisation becomes configuration, the validator must enforce the invariants

**Seen in:** a client project (ticket system) (once)

**What happened:** A fresh-context reviewer of the permission matrix showed with tests that a receiver granted an approval permission could approve their own ticket. A grant could leave a lifecycle step that nobody could take. A broken stored matrix returned 422 on every request and locked everyone out. Audit rows recorded an acting role the person did not hold. Separately, `audit.view` on one site let a user read every site's audit entries, because the list query had no site filter.

**What's beneath:** Once rules are data, an admin can produce any combination, including ones the code never expected. Segregation of duties, "every step stays reachable" and per-site scoping are invariants. They must be checked when the config is saved, not assumed. A corrupt config needs a safe fallback, not a hard failure.

**Fix:** Test-first fixes. Requester and receiver roles may carry steps only on their *own* tickets. Every step keeps at least one eligible role. The audit records the role that actually matched, plus the matrix version. A remaining two-person-rule question was escalated as a design decision instead of being patched inside the same change.

**Rule:** Encode SoD, liveness and scoping in the config validator. A corrupt config falls back to a safe default. Look for ways an admin can manufacture the "second person".

#### Eligibility and requirement lookups must fail closed

**Seen in:** a client project (ticket system) (once; same family as the fail-safe config lesson)

**What happened:** A site publishes a versioned matrix of the credentials a crew member needs. Before anything is published, or when no row covers a ticket type, an empty result would read as "no credentials required".

**Fix:** The lookup returns a distinct "requirements undefined" result, and eligibility refuses on it. What is needed is the union of every matching row. Each publish needs the current version number, a reason and a signature, and a trigger keeps old versions immutable.

**Rule:** In safety and authorisation code, "unknown" is its own state and it denies. It never collapses into an empty allow-list.

#### Sweep every by-ID operation for tenant scoping; don't trust your earlier manual pass

**Seen in:** crm-saas (once)

**What happened:** A tenant-isolation pass had already been done. A structured security review then found `DELETE /roles/:id` deleting by ID with no company check (High). It could also delete the protected `admin` and `owner` roles (Medium).

**What's beneath:** IDOR/BOLA, an object ID with no ownership check, is the most common access-control bug (OWASP A01). A manual pass misses some handlers. A grep for the *shape* of the risky call does not.

**Fix:** Grep every repository call shaped like `ByID|Delete|Update(c.Context()` and check each one. Write a failing handler test first and commit it on its own. Then fix: load the role, return 404 for another company's role, and refuse protected names by reusing the service's rule.

**Rule:** To clear a bug class, enumerate every call of that shape mechanically. Commit the failing test separately so the regression is provable.

#### Mask identifiers in lists; keep personal values out of append-only logs

**Seen in:** a client project (ticket system) (once)

**What happened:** A contractor register holds tax and registration numbers and a contact person's name and phone.

**What's beneath:** List endpoints are scraped, cached and exported far more than detail views. An append-only audit log cannot be cleaned later, so any personal data that enters it stays for good, and an erasure request cannot be honoured.

**Fix:** The list returns registration numbers masked to the last four characters (`****F1Z5`). Full values appear only on the detail endpoint, for users with the permission. The audit entry records only *whether* contact name and phone are set.

**Rule:** Decide per field what lists, details and logs may hold. Immutable logs get presence flags, not personal values.

#### Cross-tenant signals share the minimum fact that changes the decision

**Seen in:** a client project (ticket system) (once)

**What happened:** A worker blocked at one site (for safety, conduct, security or identity reasons) must be flagged at other sites without leaking the reason.

**Fix:** Other sites see only "blocked elsewhere". Lifting a block needs the permission for that block's category, a reason and a signature. Whoever raised the block cannot lift it. Blocks are never deleted, and the database lets a block change only once, when it is lifted.

**Rule:** Share across tenants only the fact that changes the decision. Keep the details with the owning tenant.

### Supply chain

#### Install unvetted packages with `--ignore-scripts`

**Seen in:** web-framework-port (once); related checks in browser-tools and paint-app

**What happened:** Claude ran `npm install` in a scratch app that pulled in an unpublished, GitHub-only adapter. The user rejected the tool call.

**What's beneath:** npm runs `preinstall`/`install`/`postinstall` scripts from every package in the tree, with your user's rights. For unvetted code that is arbitrary code execution on the developer machine. npm itself warned that some packages had install scripts not covered by its allow list.

**Fix:** `npm install --ignore-scripts`. Pin the adapter to a commit SHA. The package shipped TS source, so a `file:` dependency worked without a build. To inspect a library, `npm pack pkg@ver` into a scratch folder and read it. Nothing runs that way.

**Rule:** An agent never runs install scripts for unknown packages. Use `--ignore-scripts` and commit pins.

**Working with the LLM:** The user's rejection was the steering signal. Claude recorded it as a standing rule in its compaction summary.

#### Download third-party binaries and models only with the publisher's digest

**Seen in:** a private code-agent project (once)

**What happened:** llama.cpp's server and a coder GGUF model were needed on a CPU-only box. The GitHub "latest" release had no binary assets at that moment, so a naive "download latest" would have failed.

**What's beneath:** Release assets are attached after the tag, sometimes per tag. The GitHub releases API returns a `digest` for each asset, and the Hugging Face tree API returns the `lfs.oid` (the SHA-256) of each file. These bind the bytes to the publisher's record. Downloading to `.part` and renaming after verification means a half-written file is never used.

**Fix:** Query `releases?per_page=8`, pick the newest tag that has the needed asset, `curl -sSL --fail -o file.part`, run `sha256sum -c`, then rename. Ask the user before large downloads (here 2 GB).

**Rule:** Pin to a tag, verify the publisher's sha256, store under a git-ignored directory, and ask before large downloads.

#### Verify pinned sources against a second, independent source; recognise the empty-file hash

**Seen in:** hobby-os (across sessions: X.org tarballs, glibc, bash, kernel)

**What happened:** While pinning 14 X.org tarballs, a mirror check returned a hash that matched nothing. It was `e3b0c442...b855`. The bash tarball also did not match Fedora's checksum.

**What's beneath:** The mirror path did not exist, and `curl` without `-f` saved the 404 body, or a pipe swallowed the error, so an empty input was hashed. A mismatch with a distribution's record can also mean they package a different tarball or patch level. It is a reason to verify another way, not proof of tampering.

**Fix:** Download from the primary site and compare against an independent record: Fedora's `src.fedoraproject.org/rpms/<pkg>/raw/rawhide/f/sources` (SHA-512), or the release manager's GPG signature checked in a throwaway `GNUPGHOME`. Use `curl -sSfL`. Write the verification method next to each pin in the env file.

**Rule:** Pin every external source with a version and a checksum checked against an independent party. Always use `curl -f` in scripts.

#### Pin a runtime built from source, and test compatibility with binaries built elsewhere

**Seen in:** hobby-os (once)

**What happened:** The goal was to run third-party Linux binaries, dynamically linked against glibc, and C++ apps that need libstdc++ and libgcc_s. Claude chose to build pinned glibc and GCC runtime libraries from source rather than copy a distribution's libraries.

**What's beneath:** glibc is backward compatible in one direction. A binary linked against an older glibc runs on a newer one, not the reverse. So the image should ship a *newer* glibc than the machines that built the apps. A probe compiled against the new runtime proves nothing about that direction.

**Fix:** `runtime/glibc.env` pins the version and a sha256 checked against two mirrors and the release signature. Probe programs are compiled with the container's *older* compiler and run in the VM: threads, maths, `dlopen`, C++ exceptions, thread cancellation.

**Rule:** Keep version and checksum in an env file next to each build script. Test compatibility with binaries built elsewhere.

#### Signed updates need anti-downgrade, and tests must try the bad inputs

**Seen in:** hobby-os (once); compare the desktop auto-updater lessons in chapter 04

**What happened:** `hos-update install` accepted any system image. Anyone with admin rights, or a tampered download, could install arbitrary code.

**What's beneath:** An unauthenticated update channel is a root-level code execution path. A signature alone still allows replaying an older signed image with known holes. The version must sit inside the signed header, and the installer must compare it with the running version.

**Fix:** The bundle header holds the format, build ID, version, sizes and the SHA-256 of the payload. It is signed with Ed25519 (`ed25519-dalek` v2, default features off, confined to one module). The public key is built into the system, and a signing tool lives on the build host. Crypto is tested against the RFC 8032 vectors. The VM test tries unsigned, altered and older bundles before the good one.

**Rule:** Every installer rejects unsigned, tampered and downgraded inputs, and the test suite tries all three.

**Working with the LLM:** The project had a "libc only" dependency rule. Claude recorded cryptography as a deliberate, contained exception rather than hand-rolling crypto. Write such exceptions into AGENTS.md.

#### Run the dependency auditors on every change set, and recheck which tools are installed

**Seen in:** a private code-agent project (once), nl-to-sql (once)

**What happened:** Earlier reviews noted "cargo audit / cargo deny not installed". On the next review Claude found them installed and ran them. They reported two serde_json advisories, one a stack overflow when parsing untrusted `Value`, which the server did on every request. In nl-to-sql, `govulncheck` reported 24 reachable advisories, all in the Go standard library and all fixed in a later patch release.

**What's beneath:** Advisories are published continuously, so a clean audit last week says nothing about today. Standard-library CVEs are fixed by a toolchain patch bump, not a module bump.

**Fix:** Use a separate `security-fixes` branch and `cargo update -p serde_json --precise <fixed>`. Re-run audit, deny, `npm audit` and all tests, then restart and check health. Update the memory note about installed tools. For Go, raise the `go` line in every `go.mod` and let `GOTOOLCHAIN=auto` fetch the patch release. Write up findings for the owner rather than fixing silently when the decision is theirs.

**Rule:** Put `cargo audit`, `cargo deny check`, `npm audit` and `govulncheck` in the per-change checklist. Re-check tool availability instead of trusting an old note.

#### Bump even unreachable transitive advisories, and close them on the default branch

**Seen in:** erp-port (once)

**What happened:** "Fix the dependabot alert" was about `klauspost/compress`, an indirect dependency through Fiber. The flaw was in its `s2` package, which nothing in the app imports.

**What's beneath:** Dependabot tracks the manifest on the **default branch**. An alert closes only when the fix lands there. Reachability decides real risk, but an open alert is noise that hides the next real one.

**Fix:** `gh api repos/<o>/<r>/dependabot/alerts`, then `go mod why -m <mod>` to see the path, then `go get mod@fixed && go mod tidy`. Build, vet and run the full suite. Write a commit message with the advisory ID and a reachability note. Push to both `dev` and `main`, then confirm GitHub shows the alert as fixed.

**Rule:** Fix cheap advisories even when unreachable, and say in the commit whether the code was reachable.

#### For PR security checks, report what the branch introduced, not the whole backlog

**Seen in:** crm-saas (once)

**What happened:** On a branch, `npm audit` showed 39 vulnerabilities (2 critical) and `govulncheck` showed 46 reachable. Raw numbers like these say nothing about the PR under review.

**Fix:** List changed files with `git diff --name-only --diff-filter=ACMR develop...HEAD`. Parse `git diff -U0` hunks into `file:line` and intersect them with scanner hits. Rebuild the base branch's lockfile in a scratch folder and diff the audit outputs. Check that `git diff develop...HEAD -- go.mod go.sum` is empty. Then review by hand the risk class the branch touched.

**What's beneath:** Splitting "introduced here" from "pre-existing debt" makes the report actionable. Heuristic scanners give a triage list. The real High finding in this session came from the manual read.

**Rule:** Report security findings as a delta against the base branch, then read the touched risk class by hand.

**Working with the LLM:** Claude deleted scratch files containing login tokens after use, and printed only key names and truncated cookie values when inspecting auth responses.

#### Turning off default features can remove TLS without a compile error

**Seen in:** a private code-agent project (once)

**What happened:** Before adding an HTTPS cloud provider, Claude checked whether TLS was compiled in. reqwest had been added with `default-features = false` for a local HTTP server.

**What's beneath:** In reqwest the TLS backend is a default feature. Turning defaults off removes it, and HTTPS requests then fail at runtime, not at compile time.

**Fix:** Read the crate's `[features]` table in `~/.cargo/registry/src/*/reqwest-<ver>/Cargo.toml`, add the TLS feature explicitly, and build.

**Rule:** When you disable default features, list what you lost by reading the crate's real `[features]` table.

#### Record security-relevant defaults as decisions, with a probe

**Seen in:** hobby-os (once)

**What happened:** The user asked "Do we have io_uring?" Claude checked the resolved kernel `.config`, not the project's fragment. `CONFIG_IO_URING=y` came from the upstream defconfig, and no spec mentioned it.

**What's beneath:** A feature that exists only because of an upstream default can vanish silently on a version bump. io_uring has been a frequent source of kernel exploits, and some platforms restrict it. That makes it a security choice whether or not anyone made it on purpose.

**Fix:** Claude answered, flagged the trade-off and recommended keeping it on. The owner chose "on, with a spec and a test". Claude pinned the option in the fragment (the build fails if a listed option is missing) and added a probe that does a raw `io_uring_setup` as an ordinary user.

**Rule:** Pin what you depend on, and write security-relevant defaults down as decisions.

**Working with the LLM:** A good pattern: answer the question, flag the implication, then offer a recommendation.

### TLS and certificates

#### TLS does not encrypt your data with RSA

**Seen in:** a YouTube-content repo (explainer planning) (once)

**What happened:** An explainer on public-key cryptography needed a correct one-line summary.

**What's beneath:** In TLS 1.3 (RFC 8446), public-key cryptography does two jobs. The certificate signature authenticates the server, and an ephemeral Diffie-Hellman exchange agrees on a shared secret. Bulk data is then encrypted with a fast symmetric cipher keyed from that secret. RSA's security rests on factoring being hard. The toy example is p=61, q=53, n=3233, e=17. Its private exponent is d=2753 using φ(n), or the smaller d=413 using λ(n); both work. 65 encrypts to 2790. Shor's algorithm would break RSA and classical DH on a large quantum computer. NIST published post-quantum standards FIPS 203/204/205 in August 2024.

**Fix:** The toy RSA was real code whose output was shown and checked. A claim about the current factoring record was dropped because sources disagreed.

**Rule:** "Public keys prove identity and agree a key; symmetric ciphers carry the data."

#### A lab CA certificate needs real CA extensions, and ACME test servers inject faults

**Seen in:** a YouTube-content repo (Let's Encrypt lab) (twice)

**What happened:** certbot against a local Pebble ACME server failed with `CERTIFICATE_VERIFY_FAILED ... CA cert does not include key usage extension`. Later it failed now and then, and then every time after Pebble restarted.

**What's beneath:** Newer OpenSSL and Python verification rejects a hand-made CA certificate that lacks `basicConstraints=critical,CA:true` and `keyUsage=keyCertSign`. Pebble rejects 5% of nonces on purpose to test client retries (`PEBBLE_WFE_NONCEREJECT`). It keeps accounts only in memory, so after a restart certbot's saved account no longer exists.

**Fix:** `openssl req ... -addext 'basicConstraints=critical,CA:true' -addext 'keyUsage=critical,keyCertSign,cRLSign'`. For recordings, set `PEBBLE_WFE_NONCEREJECT=0` and `PEBBLE_VA_NOSLEEP=1`, and delete the stale certbot account after a Pebble restart. Clients must trust Pebble's root (`REQUESTS_CA_BUNDLE`, `curl --cacert`).

**Rule:** Lab CAs need explicit CA extensions, so test them with `openssl s_client` and `curl --cacert`. Test servers inject faults by default: turn them off for demos and keep them on for client tests.

## The team's security skills

The team keeps a set of Claude Code security skills in `~/lab/skills`. Use them instead of asking the agent for an unstructured "security review". They give the model a fixed category list, per-language references and a report format, so results are comparable across projects. Several lessons above (the Vite `/@fs/` leak, login CSRF, the missing tenant check on `DeleteRole`) were found by these structured passes.

- **`owasp`** (`~/lab/skills/owasp`) finds, explains and, on request, fixes OWASP-class vulnerabilities. It now follows the **OWASP Top 10:2025** plus 10 extended categories (CSRF, XSS, mass assignment, path traversal, insecure upload, open redirect, deserialization, secrets, race conditions, AI/ML risks). It has per-language references for JS/TS (Node, TypeScript, React, SolidJS), Python, Go, Rust and Elixir in `references/`, and a 2021-to-2025 mapping in `references/catalog.md`. Its scanner, `scripts/scan.sh`, is a grep-based pre-filter: high recall, low precision, a triage list and not a verdict. It accepts a path, `--diff` for changed files only, or `--lang <name>` (including `supply`). The skill reports by default and changes code only with `--fix` or an explicit request. Invoke it as `/owasp`, `/owasp --diff` before a PR, or `/owasp <topic>`.
- **`pii-guard`** finds personal and payment data leaking into logs, error trackers, analytics, API responses, URLs, caches and non-prod, plus plaintext at rest and missing masking or tokenisation. Use it for the "mask identifiers, keep PII out of logs" class of lesson.
- **`threat-model`** produces a STRIDE threat model for a feature or journey: a data-flow diagram, trust boundaries, rated threats and a mitigation for each. Use it *before* building, in the spirit of the "ADR and threat model first" lesson.
- **`sec-sweep`** runs the detective skills together. It verifies each finding adversarially to remove false positives, deduplicates across skills, diffs against an accepted baseline and emits one ranked report plus SARIF for CI. Use it when you want "what is new and real" rather than a raw list.

### What the 2025 Top 10 changed

Old reports, tickets and tools still use 2021 IDs. Translate them, and do not mix editions in one report. The changes that matter most:

- **A03 Software Supply Chain Failures** replaces 2021's "Vulnerable and Outdated Components" and goes wider. It covers known-vulnerable dependencies, and also lockfiles that CI does not enforce (`npm install` instead of `npm ci`), install scripts that run code (`postinstall`, `build.rs`, `setup.py`), typosquatted or brand-new packages, dependencies from git URLs or moving branches, CI actions not pinned to a SHA, unsigned artifacts and over-privileged CI tokens. The supply-chain lessons in this chapter and chapter 04 (`--ignore-scripts`, digest checks, moving tarball URLs, signed updaters) all belong here.
- **A10 Mishandling of Exceptional Conditions** is new. It covers checks that fail open when they throw or time out, swallowed errors (`catch {}`, `except: pass`, Go `_ = err`, Rust `let _ =`), panics an attacker can trigger (`unwrap()` on request data), error responses that leak internals, and partial failures that leave state half-written. The fix is to fail closed, handle errors at the boundary with one policy, and use transactions for multi-step writes. The "unknown must deny" model above is this category.
- **SSRF is folded into A01 Broken Access Control.** It was A10 in 2021. The server fetching a user-controlled URL is now treated as an access-control failure. Typical places are webhooks, fetch-by-URL, provider callbacks, link previews and LLM agent tools. The fix is a host allowlist, resolving the name and then blocking private, link-local and loopback addresses (which defeats DNS rebinding), and capping redirects.
- Other categories moved: Security Misconfiguration rose to A02, Cryptographic Failures fell to A04 and Injection to A05. "Identification and Authentication Failures" became A07 Authentication Failures, and A09 became "Logging and **Alerting** Failures" (alerts must be actionable).

## Checklist

- Before a first push or a visibility change, grep the index and full history for the real secret values, and print counts only.
- Never `cat` a `.env`. Report key names, presence and hash matches.
- Pass secrets by file (mode 0600) or env, never by command-line argument.
- Give every internal service behind a gateway its own credential. Loopback is not authentication.
- Route every error that formats a URL or DSN through a redactor, and test that the secret is absent.
- Read CSRF tokens only from the body or a header. Require `application/json` on session-less endpoints.
- Refuse cookie-authenticated writes that `Sec-Fetch-Site`/`Origin` mark as cross-site.
- Treat admin-authored regexes and keys as untrusted. Refuse ambiguous quantified groups and use null-prototype maps.
- Escape leading `= + - @ \t \r` in every CSV a person may open in a spreadsheet.
- Cap decompression while streaming, and bounds-check every offset in user-supplied containers.
- Never let workspace or repo config choose where credentials are sent. Canonicalise paths before comparing.
- Keep dev-server `fs.allow` to exact directories, and probe `/@fs/<secret>` with curl.
- Make "undefined", "not published" and "error" separate states that deny. Fall back to a safe default on corrupt config.
- Grep every by-ID repository call for tenant and ownership checks.
- Keep personal values out of append-only logs. Mask identifiers in list views.
- Install unvetted packages with `--ignore-scripts`, and pin git dependencies to a commit SHA.
- Verify downloads against the publisher's digest or a second independent source, using `curl -f` and a `.part` file plus rename.
- If a hash check fails, first check whether one side is `e3b0c442...b855`, the hash of empty input.
- Make installers reject unsigned, tampered and downgraded inputs, and test all three.
- Run `npm audit`, `cargo audit`/`cargo deny`, `govulncheck` on every change set, and report deltas against the base branch.
- Read scanner stderr. "0 findings" from a tool that errored is not a result.
- Report privacy and security findings immediately, not in the final summary.
- Use `/owasp --diff` before a PR and `/threat-model` before building a sensitive feature.

## Rules for CLAUDE.md

- Never print secret values. Answer questions about secrets with key names, presence checks and SHA-256 match/no-match only.
- Do not read `.env` or credential files to discover configuration. Read the code and scripts that use it. If a permission check denies an action, choose a different legitimate route and do not work around it.
- Before the first push to any remote, or before changing a repo's visibility, grep the staged tree and the full history for the actual secret values and for personal data, then report counts and any remaining exposure (such as author emails).
- Pass secrets to processes through files with mode 0600 or environment variables, never through argv.
- Treat input from workspace settings, cloned repositories, uploaded files and admin-authored rules as untrusted. Validate, bound and canonicalise it before use.
- Never widen a dev server's file-serving root to the repository. After changing it, probe a secret path with curl and confirm a 403.
- Any CSRF token must come from the request body or a header. Session-less JSON endpoints must reject non-`application/json` content types.
- Authorisation and eligibility lookups must fail closed: an empty, unknown or errored result denies.
- Never run `npm install` (or another package manager's install) with lifecycle scripts on unvetted packages. Use `--ignore-scripts` and pin to a commit or exact version.
- Verify every downloaded binary, model or source tarball against the publisher's digest or an independent source before use, and use `curl -sSfL`.
- Report security and privacy findings to the user the moment you find them. Escalate design-level decisions (two-person rules, licence or exposure trade-offs) instead of deciding them yourself.
- For security reviews, use the `owasp` skill (`/owasp --diff` for a branch), report OWASP 2025 IDs, separate findings the branch introduced from pre-existing ones, and confirm suspected holes with real requests.
