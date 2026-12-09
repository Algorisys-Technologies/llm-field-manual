# 04 · Git, releases, packages and CI

> This chapter covers how changes leave a developer's machine: staging and committing exactly what you mean, moving branches without losing work, rewriting history, publishing repos, shipping releases, publishing packages to npm, managing dependencies, and running CI pipelines.
>
> These are the places where an LLM agent's habits do the most damage:
>
> - `git add -A` sweeps in someone else's files.
> - A "successful" `npm publish` is reported as done before anyone can install it.
> - A version bump is called a release.
> - A branch switch under a running dev server blanks every page.
>
> The lessons come from about 200 entries across nearly every project. The same few mechanisms recur: what a commit and a ref really are, what a fast-forward proves, what `.gitignore` does and does not do, and why "the command exited 0" is not "the user can see it".

## Mental models

### Commits are snapshots, refs are pointers, and reachability decides everything

A git commit stores a full snapshot of the tree plus a pointer to its parent. A branch, a tag, a remote-tracking ref (`origin/dev`) or a stash entry is just a name pointing at a commit. Three facts follow from this, and they explain many lessons below:

1. **A commit exists, and gets pushed or published, as long as any ref can reach it.** Deleting a file in a new commit does not remove it from history. Rewriting history with `filter-repo` does not remove old commits that a stale remote-tracking ref, a "safety" tag or a stash still points at.
2. **Rewriting changes every later commit ID.** Every commit's ID is a hash over its tree, its parent's ID and its message. Change one old blob and every descendant gets a new ID. Other clones still hold the old IDs, and a normal `git pull` merges the old history back in.
3. **"Behind" and "ahead" are about ancestry, not content.** Two branches can hold identical files and still be "hundreds of commits apart" if the same changes exist as different commits (after a rebase, or because of merge commits). To ask "is any *content* missing?", compare trees (`git rev-parse A^{tree} B^{tree}`) or patch identity (`git cherry`), not commit counts.

### A fast-forward is a proof that no work can be lost

```
 before:  main ---A---B                  feature: A---B---C---D
                                                        ^ main is an ancestor
 git merge --ff-only feature   =>  main just moves to D. No new commit, nothing dropped.

 if main had gained E (A---B---E), E is not in feature: ff-only refuses.
```

`X..Y` means "commits reachable from Y but not from X". So `git log HEAD..origin/main` being empty proves that `origin/main` has nothing your branch lacks. Pushing `dev:main` can then only add commits on top. `--ff-only` and a plain push (without `--force`) enforce the same rule on the server side. When the rule fails, stop and look: something you did not expect is on the target. When you must overwrite (after a history rewrite), use `--force-with-lease=<branch>:<full-sha>`. It refuses if the remote moved since you looked. A bare `--force` does not check.

### The index is the commit; `.gitignore` only filters untracked files

Git has three places: the working tree (files on disk), the index (the staging area, which *is* the next commit), and the repository. Agents work in the working tree, but a commit takes only the index. This explains several traps:

- **Tests passing in the working tree prove nothing about a partial commit.** The working tree may hold the missing pieces. `git checkout-index -a --prefix=$SCRATCH/snap/` writes exactly the index to a folder, where you can build and test it.
- **`.gitignore` affects only untracked files.** A path already in the index stays tracked until `git rm --cached`. A force-added file (`git add -f`) stays tracked while its siblings are silently ignored.
- **Patterns have exact semantics.** `node_modules/` (trailing slash) matches directories only, so a *symlink* named `node_modules` is not ignored. A file under an ignored directory cannot be re-included by a negation. `.env.*` also matches `.env.example`.
- **`.gitignore` is a file in the tree.** Anything that copies the tree (`git archive`, a publish script) copies the ignore rules. The next `git add -A` in the copy obeys them.
- **Some commands stage for you.** `git submodule add`, `git mv` and `git rm` change the index directly, so the next commit picks them up.

`git check-ignore -v <path>` names the rule that ignores a path. `git add -n` (dry run) shows what would be staged. `git diff --cached --stat` shows what is staged.

### "Pushed" is not "live": every release step is eventually consistent

```mermaid
flowchart LR
  C[commit] --> P[push] --> M[mirror / CI build] --> H[host deploy or registry processing] --> X[CDN cache] --> U[user's browser / npm install]
  P -. check: git ls-remote .-> P
  H -. check: build log, release assets .-> H
  U -. check: fetch the real artifact, grep for the change .-> U
```

Each arrow is asynchronous and can fail silently. A host rebuilds 1 to 5 minutes after a push, and some hosts report only "build failed" with no log. npm accepts a tarball and then processes it for 90 seconds to 10 minutes before `npm view` shows it. CDNs and the local npm cache serve stale metadata. GitHub Pages takes minutes to serve a new commit. So a release is done when you have **fetched what the user receives and found the change in it**: the hashed JS bundle containing the new version string *and* a new UI string, or a fresh `npm install` of the exact version that type-checks. A version number alone proves nothing, because a stale build can carry a new number.

### Lockfiles assume URLs are immutable

A lockfile records, for each resolved package, a source and a content hash (`integrity: sha512-...`). Registry versions are immutable: `pkg@1.2.3` is the same bytes forever. So the hash stays true. A URL dependency is *assumed* immutable too. Point it at a moving branch (`.../refs/heads/dev/pkg.tgz`) and the bytes change on the next commit, the hash no longer matches, and `npm ci` fails with EINTEGRITY. The same idea explains why npm package pages cannot be edited (a published version is frozen), and why `overrides` exist (to force one version of a transitive package across the whole tree, past the parent's declared range).

### CI failures come in two kinds: the code failed, or nothing ran

Before reading logs for a code error, check whether any step ran. A job that is "cancelled" with zero steps, after about 15 minutes, means no runner was acquired. This happens with macOS capacity limits, or with no macOS minutes on a private repo. It is an infrastructure problem: rerun only the failed job (`gh run rerun <id> --failed`). A job that hangs with no timeout is usually a child process holding a pipe open. Keep workflow YAML thin, and put the real logic in scripts you can run and test locally.

### Output can hide failure

Many lessons here have the same shape as the shell lessons in chapter 03. `cmd ; git commit` commits even when `cmd` failed. `a && b && c` stops at the first failure, so later checks never run. `| tail` hides all output until the producer exits. `| head -2` cuts a listing and leads to a false "there is no second remote". A cached build step prints nothing at all. Read the exit code and the summary line, and never draw an "absence" conclusion from truncated output.

## Lessons

### Staging and committing exactly what you mean

#### In a dirty tree, dry-run the add, stage explicit paths, and read what is staged

**Seen in:** a YouTube-content repo, erp-port, zen-ui, paint-app, a WordPress publishing project, a client project, a Linux course repo (across projects, many times)

**What happened:** The user said "commit the series" in a repo that also held their own unrelated edits. Other sessions show the same failure in many forms. `go.work.sum` was changed by Go tooling. A browser test rewrote a tracked PNG on every run. `.repograph/graph.json` slipped into commits three times despite a standing rule. A `git submodule add` staged `.gitmodules` and the gitlink, and a later "docs" commit swept them in. In a WordPress publishing session, `git add` picked up four half-written files from parallel writers.

**What's beneath:** `git add -A` and `git commit -a` stage everything that differs, whatever its owner or intent. Several commands (`submodule add`, `git mv`, `git rm`) stage on their own, so "I only added X" is not the same as "only X is staged". Generated outputs and recorded transcripts can also hold tokens that `.gitignore` knows nothing about.

**Fix:**
```bash
git add --dry-run <paths> > "$S/add.txt"            # what would go in
grep -iE '\.env|secret|\.key|\.pem|\.db' "$S/add.txt"
git add <exact paths>                                # or: git add -A -- . ':!go.work.sum'
git diff --cached --name-only                        # nothing outside the scope
git diff --cached | grep -E '^[+].*(SECRET|TOKEN|KEY|PASSWORD)='
git show --stat HEAD                                 # after committing: matches the message?
```
Restore tooling churn (`git checkout go.work.sum`, lockfile edits from an unrelated `bun install`) before staging. List what you left uncommitted, and why.

**Rule:** Never `git add -A` in a tree with work you did not make. Dry-run, stage by path, read `git diff --cached --stat`, and scan for secrets.

**Working with the LLM:** Agents default to `git add -A`. Write "stage explicit paths; never commit files you did not change" into CLAUDE.md. When something slips in anyway (`.repograph`), add it to `.gitignore` instead of relying on attention.

#### Test the index, not the working tree, before a partial commit

**Seen in:** erp-port, browser-tools, a Zig regex library in hobby-os (several times)

**What happened:** Four features were built in one working tree, and the user wanted one commit per feature that builds on its own. In browser-tools, a subset of 36 tools was committed by filtering the others out of shared registry files.

**What's beneath:** The working tree hides missing pieces. Commit 1 can reference a function that exists only in the unstaged part, and every test in the working tree still passes. Bisecting and reverting later depend on each commit building alone.

**Fix:**
```bash
git checkout-index -a --prefix="$S/snap/"      # exactly the staged content
cd "$S/snap/backend" && go build ./... && go vet ./... && go test ./engine/...
# JS: symlink node_modules into the snapshot, then tsc --noEmit and the tests
```
When per-item commits are impossible (here, tools linked to each other in cycles), say so and commit by family instead.

**Rule:** When you split work into several commits, build and test each staged snapshot in a scratch copy.

#### Split mixed work by subtraction when interactive staging is unavailable

**Seen in:** browser-tools, hobby-os-zig, paint-native, erp-port (several times)

**What happened:** Two finished features shared edits in the same files (registries, `TODO.md`, `main.rs`). The project rule is one feature per commit, and the agent cannot use `git add -p` interactively.

**What's beneath:** `git apply --cached patch` applies a patch to the index only and leaves the working tree whole. Alternatively, a file's content in commit 1 can be built from `git show HEAD:file` plus feature A's edits alone.

**Fix:** One of three ways:
- Save the full shared files to scratch. Reset them to `git show HEAD:<file>`, apply only feature A's edits with an asserting script, and commit. Then restore the full files and commit feature B.
- List hunks with `git diff -U1 file | grep -n '^@@'`, build a patch of chosen hunks with a small script, `git apply --cached`, and commit.
- Park later work with `git stash push -- <paths>` (untracked files need `-u` or moving aside).
A replay tool must apply in dependency order. If the order is wrong, reset the shared files and re-apply. Run `set -e` and the tests around the whole sequence, and check the tree is clean at the end.

**Rule:** Build each commit's version of a shared file from HEAD plus that feature's edits, then verify the snapshot.

#### Gate the commit on the test exit code: `&&`, never `;`

**Seen in:** vector-editor, zen-ui (several times)

**What happened:** Claude chained `npm test ... ; git add ... && git commit`. Two tests failed, and Claude admitted "I committed before reading them". In zen-ui, a commit went in early because a check script did not stop on `check:strings` failing. In another run, `bun run check` stopped at a deliberately red `check:parity`, so four later checks never ran.

**What's beneath:** `;` runs the next command whatever happened. `&&` stops at the first failure, which is right for a commit gate but wrong for a report: checks after a known-red one are skipped and look as if they passed.

**Fix:** `npm test && git commit ...`. While one check is expected to be red, run the others one by one, and make the commit conditional on each. When a bad commit has gone in, commit the fix separately so the history shows it.

**Rule:** Commit only behind `&&` on the gates. Know which checks a chained gate actually ran.

#### Know the pre-existing errors before judging a type check or lint run

**Seen in:** erp-port, zen-ui CRM migration (several times)

**What happened:** `tsc` printed four `vite.config.ts` errors next to new code. `gofmt -l` listed three files after an edit to a fourth. After a calendar swap in a CRM, `tsc` reported 124 errors.

**What's beneath:** Without a baseline you cannot tell your regressions from existing debt. Chasing "zero errors" invites unrelated edits that bloat the diff and hide the real change.

**Fix:**
```bash
git stash -u -q && (npx tsc --noEmit > "$S/before.txt" 2>&1); git stash pop -q
npx tsc --noEmit > "$S/after.txt" 2>&1; diff "$S/before.txt" "$S/after.txt"
git show HEAD:path/file.go > "$S/x.go" && gofmt -l "$S/x.go"   # was it unformatted already?
```
Fix new errors, and errors on lines you touched. Leave the rest and say so. If the baseline is cheap to fix (add `@types/node` for the config file), fix it in its own commit.

**Rule:** Record a baseline first and judge by the delta. Format only files that were clean at HEAD, or only your own lines.

#### A commit message must describe what the commit contains

**Seen in:** zen-ui (several times)

**What happened:** An integration commit said "13 previews generated", but the previews are gitignored build output and were not in it.

**Fix:** `git show --stat HEAD` after each commit. Amend the message ("regenerated (gitignored build output)").

**Rule:** Compare `git show --stat` with the message before moving on.

#### Commit the tool changes new content depends on, first

**Seen in:** a YouTube-content repo (once)

**What happened:** A new video's scene called `SceneKit.boldTitle`, which existed only in an uncommitted change to a shared tool file.

**Fix:** Check that the uncommitted diff is only that change, commit tools and docs first, then the content.

**Rule:** Before committing content, grep it for symbols defined only in uncommitted files.

#### Restore and report before deleting what the owner committed; stash files of unknown ownership

**Seen in:** erp-port, browser-tools (several times)

**What happened:** A tracked `backend/seed` binary was overwritten by `go build`. Claude restored it and mentioned it rather than deleting it. The user said "yes you can remove it". In browser-tools, a publish script refused a dirty tree because of an untracked test fixture that was not Claude's.

**Fix:** After permission: `git rm --cached` (the file stays on disk), ignore it *and its siblings* (`/backend/migrate`), and grep Dockerfiles and scripts to confirm nothing used it. For the stranger's file: `git stash push -u -- <file>`, publish, `git stash pop`, and tell the user it is still uncommitted.

**Rule:** Files you did not create are set aside, never committed or deleted, until the owner decides. When you do remove one, fix the whole class.

#### Do smoke tests in a temp directory, and remove what you created in the repo

**Seen in:** web-framework-port (once)

**What happened:** Smoke-testing file serving needed `mkdir -p storage/app/public`. The new directory was ignored, so `git status` never showed it.

**Fix:** `git ls-files storage` and `git check-ignore -v storage/app/public` showed it was new and ignored, so it was removed with `rmdir`. Other smoke tests used scratch directories and env vars (`DATABASE_URL=sqlite:///tmp/...`).

**Rule:** Smoke-test outside the repo. If you must touch it, list what you created, including ignored paths, and remove it.

### `.gitignore` traps

#### `node_modules/` with a trailing slash does not ignore a symlinked `node_modules`

**Seen in:** paint-app (several times)

**What happened:** A pushed branch contained `frontend/node_modules`, a symlink created in a worktree to share the main checkout's install.

**What's beneath:** A trailing slash makes a pattern match directories only. To git, a symlink is a file, even if it points at a directory. A second hazard came from the same setup: a worktree with `node_modules` symlinked to the main checkout shares Vite's dependency cache (`node_modules/.vite`). Running dev servers from both at once left the main server hanging at load.

**Fix:** `git rm --cached frontend/node_modules && git commit --amend --no-edit && git push --force-with-lease` on the feature branch. Then add the path to `$(git rev-parse --git-common-dir)/info/exclude`, which applies to every worktree and is not committed. Run A/B dev servers one at a time, or give the worktree its own install.

**Rule:** Write `node_modules` without a trailing slash if you ever symlink it, and do not run two dev servers on one shared cache.

#### Ignore rules silently swallow files you wanted

**Seen in:** a client project, zen-ui (several times)

**What happened:** `.env.*` also ignored `dev/.env.example`, a template with placeholders only. In zen-ui, `*.tgz` is ignored, and the React and Solid tarballs had been force-added long ago. New tarballs for two more bindings were silently never tracked. The same repo ignores `*.md` and re-includes allowlisted paths, so a new review doc outside them would never be committed.

**What's beneath:** A force-added file stays tracked, so it hides the fact that the rule matches its siblings. `git add -A` skips ignored files with no warning. `git add -n` on a path that does not exist yet says "pathspec did not match", which is misleading: the file must exist for the dry run to answer.

**Fix:** `git check-ignore -v <file>` names the rule. Add a negation after it (`!dev/.env.example`, `!dist-pkg/*.tgz`) with a comment explaining why.

**Rule:** After adding a template, tarball or doc, run `git check-ignore -v` or `git status --ignored`. A tracked file that is also ignored is a trap for the next sibling.

#### `.gitignore` does not untrack, and a nested `.git` makes an embedded repo

**Seen in:** site-rebuild, a Hr-agent-spike repo (once)

**What happened:** A `frontend/dist/` entry in `.gitignore` had no effect, because the folder was already staged. In another repo, `cargo new crates/x` after a root `git init` created nested `.git` folders, and `git add -A` failed with `'crates/connectors/' does not have a commit checked out`.

**What's beneath:** Ignore rules apply only to untracked paths. Git treats a folder with its own `.git` as an embedded repository, not as files. Cargo skips `git init` only when it detects an enclosing repo, and here it did not.

**Fix:** `git rm -q --cached frontend/dist`. Remove the empty inner `.git`, or use `cargo new --vcs none` for workspace members.

**Rule:** To stop tracking, `git rm --cached`. Create workspace members without their own VCS.

#### `.gitignore` travels with `git archive`, so generated files vanish from a mirror

**Seen in:** vector-editor (once; the "pipeline said OK, production disagreed" theme recurred)

**What happened:** v0.8.276 shipped a sitemap `lastmod` fix. The publish log said "build-lastmod: 43 files, 15 distinct dates" and every deploy check passed. The live sitemap still had 42 identical dates. The mirror's `lastmod.json` returned 404.

**What's beneath:** The generated map was gitignored in the source repo, sensibly, since a committed copy could only go stale. The publish script exported the tree with `git archive HEAD`, which includes the `.gitignore` file itself. The mirror clone's `git add -A` obeyed it and never staged the generated file. No check looked at the user-facing symptom.

**Fix:** After `git add -A` in the publish script, `git add -f frontend/src/prerender/lastmod.json`, with a log line. A new deploy check fails if every sitemap URL has the same `lastmod`. It flagged the live bug at once. Ship and confirm with `curl` (15 distinct dates).

**Rule:** Verify a fix by observing the symptom in production, and add a deploy check for that symptom.

**Working with the LLM:** Claude reported "the fix didn't work in production" plainly, and turned the miss into a lasting check.

#### Keep large rebuildable artifacts out, and match how the repo already tracks things

**Seen in:** a YouTube-content repo, a Story-channel video repo, a WordPress-tutorial repo (several times)

**What happened:** A long-form pilot produced about 200 MB of intermediate WAVs. A new SSR example folder was 33 MB without `node_modules`. A stickman engine's caches were committed by mistake. A repo ignores `**/out/` and needed files inside `out/`.

**What's beneath:** Git cannot re-include a file under an ignored directory: once `out/` is excluded, git never looks inside it, so `!out/publish.md` has no effect. Large binaries in history bloat every clone forever.

**Fix:** Check the convention first: `git ls-files <dir> | awk -F/ '{print $1}' | uniq -c`. Before adding a directory, run `git status --ignored`, `du -sh` on each entry and `git add -n`. Ignore big rebuildable files, with a comment on how to rebuild them. Keep authored inputs (`publish.md`) tracked outside the ignored folder, and let a script build `out/`. Add ignore rules for a tool's caches *before* the first commit.

**Rule:** Before committing a new directory, look at its real size and contents, and track inputs rather than rebuildable outputs.

### Branches, merges and pushes

#### Move `main` only as a proven fast-forward

**Seen in:** erp-port (every push), paint-app, browser-tools, anim-engine, zen-ui (across projects)

**What happened:** The user often says "push, fast-forward and continue". `main` had once been left behind `dev`, so a feedback memory was saved: push `dev`, then `git push origin dev:main`. Merges of feature branches followed the same pattern.

**What's beneath:** `git push origin dev:main` sets the remote `main` to local `dev`. The server accepts it only as a fast-forward. If `main` has commits `dev` lacks, the push is rejected, and a `--force` would destroy them. So prove the ancestry first.

**Fix:**
```bash
git fetch -q origin
[ -z "$(git log --oneline HEAD..origin/main)" ] || { echo "main has commits dev lacks"; exit 1; }
[ -z "$(git log --oneline HEAD..origin/dev)" ]  || { echo "dev moved"; exit 1; }
git checkout dev && git merge --ff-only feature/x
git push origin dev && git push origin dev:main
```
If `--ff-only` fails, stop and inspect. Do not merge or force. Report both refs at the same commit.

**Rule:** Before pushing one branch onto another, check that the reverse range is empty. Never force, and push only on an explicit request.

**Working with the LLM:** A saved feedback memory turned a one-time correction into a stable habit. When a chained check after the push failed (`fatal: Needed a single revision`), Claude correctly reported that the push had succeeded and only the check had failed.

#### Never switch branches while a dev server watches the working tree

**Seen in:** an ERPNext port, a private code-agent project, hobby-os (several times)

**What happened:** The user reported "Page is empty on reload". Every page was blank. To sync `main`, the agent had briefly checked out `main`, which held older files. The Vite dev server picked them up during the switch and kept serving a mixed state after switching back. The code was never wrong.

**What's beneath:** `git checkout` rewrites files on disk. File watchers (Vite, nodemon, air, `cargo watch`) react to every write. A long test that rebuilds from the working tree is tainted the same way by edits during the run.

**Fix:** Move refs without touching files: `git push origin dev:main`, or `git branch -f main dev`. For branch work (a rebase, an older version), use a worktree:
```bash
git worktree add "$S/wt" cli-hardening      # or: --detach "$S/old" HEAD
# rebase / build / test there; share CARGO_TARGET_DIR to avoid a full rebuild
git worktree remove "$S/wt"                 # delete a symlinked node_modules first
```

**Rule:** With a watcher or a long gate running, never change the checked-out branch. Use ref pushes or a worktree.

**Working with the LLM:** Agents sync branches by habit. Put "no checkout while the dev server runs" in CLAUDE.md or memory. If something goes blank right after a git operation, suspect the watcher before the code.

#### Use a worktree of HEAD as the baseline for "did I break it?"

**Seen in:** paint-app, browser-tools (several times)

**What happened:** Claude claimed "no breaking changes" after adding flags and CRCs to the file format. In browser-tools, a bundle-size budget was blown and some e2e tests failed, and it was unclear whether the batch caused them.

**What's beneath:** Unit tests of new code show new-reads-new and new-reads-old. They cannot show that the *shipped* reader opens a file from the new writer, because the suite contains only the current decoder. Likewise, a failure is "pre-existing" only if it fails on a clean HEAD.

**Fix:** `git worktree add $S/old HEAD`, symlink `node_modules` in, write a file with the new encoder, and open it with the old decoder there. For the budget: build HEAD in the worktree, attribute bytes per source file with source maps, and compare. (The baseline was already near the limit. The real fix was lazy-loading release notes that every visitor downloaded.)

**Rule:** Prove compatibility and "pre-existing" claims against the real old code in a worktree, and report it as a checked fact.

#### Bring an open PR up to date by merging main in, and regenerate generated files

**Seen in:** an office-suite repo, vector-editor (several times)

**What happened:** Two feature PRs touched the same files, including a generated `parity.md`. After PR 1 merged, PR 2 had seven conflicts. In vector-editor, `merge --ff-only` was refused because a help-link fix had landed on `dev` after the branch was cut. A pre-commit hook regenerated a committed `.repograph/graph.json` on every commit, so it conflicted every time.

**What's beneath:** Parallel features that append to shared lists conflict on every list. Rebasing an open PR requires a force-push. A generated file carries no human intent, so any side is fine *if you rebuild it after*. Hand-merging it gives a spliced file that matches neither input.

**Fix:** `git merge origin/main` into the PR branch. For "both added here" conflicts, keep both. For generated files, take either side and re-run the generator (`make parity`). For a rebase, use a loop that auto-resolves only paths matching `.repograph/*` and aborts with "REAL CONFLICT" on anything else. Then run every gate: the first pass caught a missing `});` and a doubled import from the manual resolution. Tell the user rebased commits got new IDs.

**Rule:** Never hand-merge generated output. After resolving conflicts, the gates are mandatory even when every hunk "obviously" combines.

#### Merge parallel agent branches one at a time and compare test counts, not just "green"

**Seen in:** a Zig regex library in hobby-os, zen-ui (several times)

**What happened:** Four agent worktrees branched from one commit. Integrating them surfaced five failing tests in one branch, a rebase conflict in a hot file, a branch whose test step reported 6 tests instead of 166, a streaming adapter passing 902 cases but skipping 2,759, and a seed sweep that printed "failed command" for every seed. In zen-ui, two agents' constant-folding passes interleaved into a syntax error that got committed. An ESLint rule ended up with two `{ allowList }` option objects, and ESLint reads only the first.

**What's beneath:** Each branch is green only against its own base. A lower test count can mean a build file dropped a test step, or a cache hit. High skip counts hide how little a feature is exercised. Config merges can be *structurally* wrong (duplicate keys or option objects) with no textual conflict. "failed command" is printed for passing Zig tests that write to stderr.

**Fix:** Commit WIP in the worktree, `git rebase main`, and merge in dependency order, one at a time. Run the whole suite after each. Compare total test counts with main and explain every drop and every skip. Map each roadmap item to a specific test. Check config files for duplicated entries (`sort | uniq -d`). Remove worktrees only when clean and when `git cherry` shows their patches landed (cherry-picks change hashes).

**Rule:** "Green" means the same or a higher test count than main, explained skips, and each feature mapped to a test.

#### Encode each merge failure you hit twice into the integration script

**Seen in:** zen-ui (several times)

**What happened:** Rounds of cherry-picking produced duplicate `imports:` keys, nav drift and stale worktrees. A helper script still had a commit ID hard-coded, so one family's commit got another's message. After one pick stopped, the loop carried on, and three families landed together uncommitted.

**Fix:** The pick script now sorts the nav and fails on unknown routes, and refuses to commit a decorator with two `imports:` keys (tested on a planted file). Helper scripts take every variable as an argument (`c=${1:?commit}`). Batch loops stop on the first failure (`|| break`). The syntax guard covers every file type a merge can touch (`node --check` for scripts, a TS parse for sources).

**Rule:** After a merge bug appears twice, add its detector to the integration script.

#### "dev is behind main": tell merge commits and rewritten history apart from missing content

**Seen in:** zen-ui, vector-editor, paint-app (several times)

**What happened:** GitHub showed `dev` hundreds of commits behind `main`. In vector-editor, two stale branches looked unmerged. In paint-app, `git branch -d` refused a branch that had just been fast-forwarded into `dev`.

**What's beneath:** In zen-ui there were two causes. First, each release did `git merge --no-ff dev` on main, which creates a merge commit only on main, so dev fell one commit behind per release (45 of them). Second, 218 commits were a duplicate copy of history: dev had been rebased, so its commits got new hashes, while main kept the old ones. Tree hashes were identical, so no code was missing. `git merge-base --is-ancestor` misses squash or rebase merges. `git branch -d` also checks the branch's *upstream*, not only HEAD.

**Fix:** Compare `git rev-parse A^{tree} B^{tree}` and use `git cherry` for patch identity. In zen-ui: one `git merge --no-ff origin/main` into dev (0 files changed), then end each release with `git checkout dev && git merge --ff-only main`. For `-d`: prove it with `git merge-base --is-ancestor feat dev && git branch -D feat`.

**Rule:** Behind/ahead counts measure ancestry. Check trees and patch identity before concluding work is missing, and never rewrite shared history without merging back.

#### After an ambiguous push or a mid-pipeline failure, read the remote before retrying

**Seen in:** erp-port, browser-tools, zen-ui (several times)

**What happened:** `git push` printed `! [remote rejected] dev -> dev (cannot lock ref ... is at b4abe8d but expected e4eaa88)`, yet the push had landed. In browser-tools, a publish script failed with "Could not resolve host: github.com" after typecheck, tests and build. Pushes chained with `&&` had hidden intermittent SSH failures in an earlier release.

**What's beneath:** The error can describe a race on the server after the update applied. Local remote-tracking refs may be stale or missing. Release steps are not idempotent, so re-running a half-finished one can double-publish or skip a step.

**Fix:** `git ls-remote origin dev main` reads the server's refs directly. Compare with `git rev-parse` (use `tag^{}` to dereference annotated tags). Push each ref in its own command and check its exit status. Then retry only the steps that did not happen.

**Rule:** After any ambiguous push or pipeline error, confirm the remote state with `git ls-remote` before retrying, and never force on a guess.

#### "Push" sends every local commit, and "merge" can mean two things: say which

**Seen in:** collab-docs, browser-tools (several times)

**What happened:** A push also sent earlier local commits the user had not mentioned. "You can merge" was done as a fast-forward push to main, with no PR and no CI. In browser-tools, "commit push and let's complete the pending tools" was correctly done on a new branch, with "nothing went to main, nothing is released" stated.

**What's beneath:** Push publishes the whole branch, not the last commit. A PR merge and a direct push carry different review guarantees. "Commit and push" is not "ship": in these repos, shipping means a version bump, release notes, a merge and a publish.

**Fix:** Before pushing, list `git log origin/<branch>..HEAD`. Afterwards, report exactly what happened ("pushed N commits including X; main fast-forwarded with no PR or CI").

**Rule:** When an action is broader than the request, say so, and name the method used for a merge.

#### Hold a push that moves main until the full regression is green

**Seen in:** erp-port (several times)

**What happened:** The user said "commit/push and continue" while a regression run of more than 10 minutes was in progress. Claude pushed only after the run finished, and kept working on the next feature meanwhile. When the user restarted the stack mid-run (`FATAL: the database system is shutting down`), Claude ran it again.

**What's beneath:** In this repo a push fast-forwards `main`, so an unverified push publishes untested code to the production branch. A run whose environment changed is invalid.

**Rule:** Treat "push" as "push after green", and rerun if the environment changed during the run.

#### Find where a behaviour came from with `git log -S`

**Seen in:** web-framework-port (once)

**What happened:** A simple paginator kept the request's query string in its page URLs, which upstream does not do.

**What's beneath:** Pickaxe (`-S"<string>"`) lists commits where the number of occurrences of a string changed, so it finds the commit that added a line even if the line moved later. Here a line meant only for `simplePaginateWith` had been added to the shared `simplePaginate`.

**Fix:** `git log --oneline -S"<line>"`, remove the line, and run the pagination and search tests.

**Rule:** When a behaviour surprises you, find its origin with `git log -S` before deciding. When one feature needs a helper to behave differently, add a variant rather than changing the shared helper.

#### End a revision list with `--` when a branch name matches a path

**Seen in:** nl-to-sql (once)

**What happened:** `git log --merges -5 dev` failed: "ambiguous argument 'dev': both revision and filename". The same check showed that Claude had drifted onto a stray feature branch while earlier phases were committed on `dev`.

**Fix:** `git log dev --` (or `refs/heads/dev`). Switch back, delete the empty branch, and keep the branch convention of earlier work.

**Rule:** Use `--` to separate revisions from paths, and check `git branch` before committing a new phase.

#### Never conclude "there is no X" from output piped through `head`

**Seen in:** a YouTube-content repo (several times)

**What happened:** The model reported that a repo's only remote was a local mirror, and did not push. `git remote -v | head -2` had shown only the first remote. `git branch -vv` later showed `main` tracking `origin`.

**Rule:** Absence claims need the full listing. Never trim output you will use as evidence.

**Working with the LLM:** The model said plainly that it had been wrong and why. Ask the agent to rerun without truncation before any "not found" conclusion.

#### Vendored submodules: inspect divergence, back up local commits, and pin only remote commits

**Seen in:** erp-port (twice), a client project

**What happened:** "Get the latest zen-ui": the update script's `git merge --ff-only` failed with "Not possible to fast-forward". The submodule's local branch had a commit that was a duplicate, with a different hash, of a change already upstream.

**What's beneath:** A submodule pin is a commit ID that every clone must be able to fetch. Pinning a local-only commit breaks every other checkout. Resetting a diverged branch throws away its unique commits unless something else references them.

**Fix:** `git status -sb`, `git log origin/dev..HEAD`, `git cherry` and `git log --grep` to identify the local commits. Create a backup branch (`zen-dev-before-13.4.1`), then `git checkout --detach origin/dev`, rebuild and run all gates. Before committing the parent, `git branch -r --contains HEAD`. Tell teammates to run `git submodule update --init` and the build script, because a pull alone does not rebuild the vendored `dist`.

**Rule:** Never pin a submodule to a commit that is not on a remote, and never reset a diverged one without a named backup.

#### A rename is done only when every spelling and every reference is updated

**Seen in:** an Obs-saas rebrand, a YouTube-content repo, browser-tools legal pages (several times)

**What happened:** Renaming a product (and an older variant of its name) touched 74 files. A Shorts reorganisation moved folders one level deeper. A legal-operator change touched pages in 12 languages. Running `bun install` to typecheck also rewrote lockfiles.

**What's beneath:** Names appear in many case variants and in paths as well as contents. Relative path depth changes when folders move (`parents[3]` became `parents[4]`). An unused `OPERATOR` constant suggested a single source, but the literals lived in each page. Tool runs add unrelated churn to the diff.

**Fix:** List every variant with `grep -rIoh -i 'old[ _-]\?name' | sort | uniq -c`. Rename paths with `git mv` so history shows renames. Run a case-preserving `sed` per variant, re-grep and expect 0, then build and typecheck. `git checkout` the lockfiles and apply only the rename to them. Load each moved module once. Update docs, memory files and on-screen text. Wait for background writers, and `cd` out of a folder before renaming it. Point out side effects, such as Docker now looking for new volume names, so old data stays in the old volume.

**Rule:** For renames, count variants first, `git mv` paths, verify zero hits plus a build, and revert incidental churn.

### History rewrites and publishing repositories

#### Making a repo public publishes its whole history

**Seen in:** a Zig regex library, an RPA project, collab-notes, paint-app (several times)

**What happened:** Users said "make the repo public". Each time Claude scanned first.

**What's beneath:** A visibility change publishes every commit: every secret ever committed, every author name and email, every large or third-party binary. Forks and clones cannot be recalled. Public code with no LICENSE file is all-rights-reserved by default: people can read it but not legally use it.

**Fix:**
```bash
git clone --bare <repo> "$S/scan.git" && cd "$S/scan.git"
git log --all --format='%an <%ae>' | sort | uniq -c                       # exposed identities
git log --all --diff-filter=A --name-only --format= | sort -u | grep -iE '\.env|\.pem|\.key|id_rsa|credential|secret'
git log --all -p -S'SOME_SECRET_NAME'                                       # added then deleted?
git rev-list --all --objects | git cat-file --batch-check='%(objectsize) %(rest)' | sort -n | tail
gh repo edit ORG/REPO --visibility public --accept-visibility-change-consequences
```
Then tell the user what stays exposed (for example the author email in every commit, which only a history rewrite could hide). Point out a missing LICENSE and leave the choice to them. Default new repos to private unless told otherwise.

**Rule:** Any "make public" request triggers a history-wide scan for secrets, PII and large or third-party files, and a report of what remains exposed.

**Working with the LLM:** In these sessions Claude did the irreversible step the user asked for only after the check. It put the trade-offs to the user instead of rewriting history on its own.

#### Rewrite history only with a backup, a tree-equality check and a lease on a known SHA

**Seen in:** a YouTube-content repo, collab-notes (twice); compare the public-repo scrub in chapter 15

**What happened:** One user asked to delete a video folder "permanently". Another asked to "remove <reference project> (edit commit message)". No commit message mentioned it: the mentions sat in old versions of README and ARCHITECTURE files across 33 commits.

**What's beneath:** Removing content "from history" means rewriting the blobs in every commit that holds them, which changes every later commit ID. The tip tree should stay identical, or differ only by what you removed. That is a check you can run. Other clones still hold the old history, and a normal pull brings it back. GitHub may serve old SHAs until garbage collection or a support request.

**Fix:** (1) Find where the text really lives: messages with `git log --all --format='%h %s%n%b' | grep -i x`, content with `for c in $(git rev-list --all); do git grep -h -i x $c; done | sort | uniq -c`. (2) Back up with a never-pushed branch or `git bundle create ~/backups/x.bundle --all`. (3) Rewrite in a separate mirror clone, so the working tree is untouched. (4) Verify that no matches remain and that `git rev-parse main^{tree}` equals the backup's tree. (5) `git push --force-with-lease=main:<full-sha>`. Short SHAs fail with "cannot parse expected object name". (6) Locally, `git reset --mixed origin/main` to keep uncommitted changes. Tell other clones to `git fetch && git reset --hard origin/main`.

**Rule:** Destructive history operations need explicit consent, a backup, an isolated workspace, a tree-equality check and leased force pushes. Always spell out the follow-up for other clones.

**Working with the LLM:** The user's instruction was literally wrong about where the text was. Claude searched more widely, did what the user meant, and explained the difference.

#### Publish code from a clean copy, scrubbed and tested there

**Seen in:** a YouTube-content repo, a tutorial-channel repo, site-rebuild (several times)

**What happened:** Users asked to publish tutorial code as a public repo or gist. Problems found on the way: recorded outputs with `/home/<user>/...` paths, README commands pointing into the private working tree, comments with private paths that would also break a viewer's `docker build`, tool transcripts (`agent-session.jsonl`) with full agent logs, indirect mentions of a reference site ("rebuilt from the original"), and an outro promising a cheat sheet that did not exist.

**What's beneath:** The private working tree is full of things that do not belong in public: machine paths, recorded tokens, agent files and build output. A copy proves what a stranger will get. Brand leaks are often indirect, so a name grep misses them.

**Fix:**
```bash
rsync -a --exclude node_modules --exclude dist --exclude users.json src/ "$S/pub/"
grep -rIl -e '/home/' -e '<personal-name-pattern>' "$S/pub"
git -C "$S/pub" grep -n -i -E '\boriginal\b|recreat|\bclone of|rebuil|clean.room'
(cd "$S/pub" && npm install && npm run build && npm test)            # cold build in the copy
cmp -s "$S/pub/out/x.txt" src/out/x.txt                               # outputs reproduce byte for byte
```
Normalise paths and colour codes as transcripts are captured (`sed "s|$PWD|.|g"`, strip ANSI). Mirror the conventions of the previous public repo (LICENSE, `.gitignore`, description). Make one commit in the user's name, with no tool trailers if their rules forbid them. Make every on-screen promise true. Stop before `gh repo create --public` until the user says go.

**Rule:** Publish from a tested copy, scrub for paths, secrets and indirect references, and push publicly only on explicit consent.

#### Answer "is it public?" and "is it in sync?" with commands

**Seen in:** a YouTube-content repo, a tutorial-channel repo (several times)

**What happened:** The user asked whether any video or narration had gone public, then whether a push to the public course repo was safe. Later: "keep the public repo in sync".

**Fix:** `gh repo view --json visibility`, `git ls-files | grep -iE '\.(mp4|wav)$'`. For a push, run the export into a scratch copy of the public repo, review `git diff --cached`, and grep new files. For sync, clone into scratch and `diff -rq --exclude=bin --exclude=obj`. "Already identical, nothing to push" is a valid answer when it comes with evidence.

**Rule:** Status questions about publication get checked facts, not memory.

#### Moving repositories: a transfer leaves a redirect; mirroring needs refspecs and a ref-by-ref check

**Seen in:** an Obs-saas rebrand, vector-editor and paint-app migrations, a kata-repo consolidation (several times)

**What happened:** A user asked to move a repo to an org "and delete the repo" at the old account. Others wanted primary remotes moved to an org with the old repo kept as a read-only backup. One project consolidated about 27 repos into one org, where many target names were taken by "snapshot" copies, some with more stars than the originals.

**What's beneath:**
- `POST repos/{o}/{r}/transfer` moves the repo with its history and settings. The old URL becomes a redirect, and nothing is left to delete. Creating a repo at the old name later kills the redirect for good. Redirects cover web and git URLs, not GitHub Pages.
- `git push --all` pushes only local branches. Most branches existed only as `old-origin/*` remote-tracking refs. Pushing `refs/remotes/old-origin/*:refs/heads/*` copies them, but the glob also matches `old-origin/HEAD` and creates a branch literally named `HEAD`.
- Collaborators, branch protection and secrets are settings, and they do not travel with a push.
- Commit SHAs are global content addresses. If a repo can resolve a SHA, it holds that history. That is how a "chore: sync from upstream" mirror was traced back to its private source.

**Fix:**
```bash
git remote rename origin old-origin && git remote add origin git@github.com:Org/name.git
git push origin 'refs/remotes/old-origin/*:refs/heads/*'; git push origin --tags
git push origin --delete HEAD
for b in $(git for-each-ref --format='%(refname:short)' refs/heads); do git branch -u origin/$b $b; done
# before removing old-origin: every old-origin/<b> must equal origin/<b>
```
When a snapshot already holds the name, force-push the original's branches into it, which keeps its stars and URL, instead of transferring into a clash. Archive old copies with a "Moved to ..." README. Grep the source for links to the old repo. List the settings the user must redo by hand.

**Rule:** Before deleting or transferring a repo, check stars, forks, Pages, open PRs and name clashes. Migrate by refspec, verify ref by ref, and only then drop the old remote.

**Working with the LLM:** After the mass push, the user asked to "fix those pull requests", shown as yellow "Compare & pull request" bars. GitHub shows that banner for any recently pushed branch, and `gh pr list --state all` was empty. Claude corrected the premise before acting.

#### A 403 from `gh` can be token scopes, not your role

**Seen in:** an Obs-saas rebrand (once)

**What happened:** `gh repo delete` failed with 403 although the user was an org admin. The user ran `gh auth refresh -s delete_repo` twice and said "done", and it still failed.

**What's beneath:** GitHub checks two things: your permission on the repo, and the OAuth token's scopes. The default `gh` scopes do not include `delete_repo`. `gh auth refresh` adds a scope only after the browser device flow completes. A `GH_TOKEN` or `GITHUB_TOKEN` env var overrides the stored login.

**Fix:** `gh auth status | grep -i scopes`, check for token env vars, and `gh api user/memberships/orgs/<org> -q .role`. If the scope never appears, use the web UI.

**Rule:** After the user says "done" on an auth step, verify the token state yourself before retrying a destructive action.

#### Written branch rules need server-side protection, tested with a probe push

**Seen in:** a dev-experience tools repo (once)

**What happened:** The user wanted "all changes in dev or a feature branch from dev, final thing merged to main". The docs were updated, but GitHub still allowed direct pushes, and `main` was the default branch, so new PRs targeted it.

**What's beneath:** Markdown rules steer only agents that read them. The server enforces nothing without branch protection or rulesets. The default branch decides the base of new PRs and what fresh clones check out.

**Fix:** Create `dev` remotely (`git push origin main:refs/heads/dev`), run `gh repo edit --default-branch dev`, and set protection with `gh api -X PUT repos/O/R/branches/$b/protection`. Set required approvals to 0 for a solo developer, plus a bypass allowance for the owner. Verify with an empty-commit push: rejected with `GH006: Protected branch update failed` for others, and accepted with "Bypassed rule violations" for the bypass user. Clean up the probe carefully.

**Rule:** Every written branching rule needs a matching server setting, and every setting needs a probe test.

**Working with the LLM:** The user asked to allow bypass for an email address. The token could not map emails to logins, so Claude used the logged-in login and said the mapping was unverified rather than guessing.

#### GitHub shows the default branch; npm shows the published tarball

**Seen in:** zen-ui (once)

**What happened:** A "Live demo" README line was pushed to `dev`, but GitHub's home page did not show it.

**What's beneath:** GitHub renders the README of the default branch. npm pages come from each published tarball. GitHub Pages serves its own branch. `gh repo edit --homepage` is live at once and does not depend on any branch.

**Fix:** Ask before merging to main (a shared-state action), merge, then verify with `gh api repos/O/R/readme -H 'Accept: application/vnd.github.raw' | grep -c 'Live demo'`.

**Rule:** Know which branch or artifact each surface reads before promising "it's live".

### Releases: "shipped" means verified live

#### "Ship it" is a written, gated pipeline, and each derived artifact is a checklist item

**Seen in:** paint-app (nearly every session), vector-editor, browser-tools, anim-engine, zen-ui, erp-port (across projects)

**What happened:** Bumping `package.json` failed `whats-new.test.ts` ("the current version has a release note": expected true). In erp-port, `TestShippedApps` failed because the version in `metadata/app/core.json` did not match `frontend/package.json`. In anim-engine, a release went out without bumping the CDN pins in the docs, and a snapshot test failed in `prepublishOnly`. In zen-ui, `bun install` did not update the workspace versions in `bun.lock`.

**What's beneath:** A release touches many derived artifacts: version fields (often in two or more files), release notes, What's New, CHANGELOG, CDN pins, generated LLM guides, prerendered docs, the repo map, branch sync, the OSS mirror, npm, the live site. Skip one and you ship something inconsistent. The good repos turn each item into a failing test or check, so drift cannot pass silently. bun records each workspace package's own `version` in `bun.lock`, and `bun install` reports "no changes" because dependency resolution did not change.

**Fix:** Write the sequence in CLAUDE.md, and back each step with a check. A typical paint-app ship: clean status and fetch. Check nobody else shipped. Bump the version, write the release note and What's New entry, regenerate prerendered docs. Run unit tests, build and the full browser suite on the exact tree that ships. Commit, `merge --ff-only` dev and main, publish the mirror, poll the live bundle. For bun workspaces, edit the version lines in `bun.lock` directly (`sed -i '<line>s/14.2.1/14.2.2/' bun.lock`) and let `check:release` assert them.

**Rule:** Any value duplicated across files gets a test asserting equality. "Ship it" follows the written list, and failing meta-tests are the checklist, not noise.

**Working with the LLM:** Read the ritual (CLAUDE.md, LOOP.md) before the first edit of a release. Claude noted where it deviated from the documented procedure (ending on a feature branch because the user asked), which is the transparency users want.

#### Check whether a co-maintainer shipped before choosing the version number

**Seen in:** paint-app (several times)

**What happened:** A second contributor ships on their own, so "next version" from the local `package.json` could collide.

**What's beneath:** The ground truth is the deployed bundle, and the version lives inside a hashed JS chunk. Its path is not under the app route (`/assets/...`, not `/app/assets/...`), so guessed curls returned HTML instead of JS.

**Fix:** `git fetch` and confirm `git log dev..origin/dev` is empty. Then read the live version:
```bash
js=$(curl -s "https://host/app/?t=$RANDOM" | grep -oE 'assets/app-[A-Za-z0-9_-]+\.js' | head -1)
curl -s "https://host/$js" | grep -oE '"0\.2[0-9]{2}\.[0-9]+"' | sort -V | tail -1
```

**Rule:** The version is max(origin, live) + 1, decided at ship time, not at the start of the work. Read the `src=` from the HTML instead of guessing asset paths.

#### Verify a deploy by fetching what the user receives and grepping it for the change

**Seen in:** paint-app, vector-editor, browser-tools, zen-ui, a Zig guide site (across projects)

**What happened:** Hosts rebuild from a mirror 1 to 5 minutes after a push, and a failed host build is silent. After one vector-editor release, `verify:deploy` failed: "live build is NOT v0.8.273". Propagation was simply still pending, and the build went live on the 4th poll, about 90 seconds later.

**What's beneath:** A hashed bundle name changes with every build. Grepping the version string inside the bundle proves the new build is being served, independent of CDN-cached HTML (busted with `?t=$RANDOM`). In paint-app the version lives in a lazily loaded chunk, so you must follow the import from the app bundle. A version string alone is not enough: also grep for a new UI string from the change.

**Fix:**
```bash
for i in $(seq 1 40); do
  js=$(curl -s --max-time 20 "https://site/app/?t=$RANDOM" | grep -o 'assets/app-[^"]*\.js' | head -1)
  curl -s --max-time 20 "https://site/$js" | grep -q '"0.208.1"' && echo LIVE && break
  sleep 15
done
```
Then follow to the lazy chunk and grep for the feature string. Report how long it took (75 to 105 seconds was typical). Always pass `--max-time`: an unbounded `curl` of an update feed once hung until stopped.

**Rule:** A ship is done when the production artifact contains the change. Distinguish "not propagated yet" (poll) from "deploy failed" (stop) in verification scripts.

#### Build the exact tree you publish, the way the host builds it

**Seen in:** vector-editor, paint-app (several times)

**What happened:** Past failures (an OOM kill, a missing `articles/` ENOENT) were invisible until a build ran on the published mirror tree, and the host reports only "build failed". In paint-app, a new dependency was added while the host installs with npm, not bun.

**Fix:** vector-editor's `publish-oss.sh --verify` runs `npm ci && npm run build` inside the mirror tree before pushing. paint-app builds a scratch copy made with `git archive HEAD | tar -x`, minus `bun.lock`, using npm. It runs this *after* the browser suite, so the CPU load does not skew timing tests. Dry-run publish scripts and grep their output for warn, error, secret and stray files.

**Rule:** Never push a mirror you have not built, with the host's package manager, from the exact tree that ships.

#### Release steps that write the same outputs must not overlap

**Seen in:** zen-ui (several times)

**What happened:** `deploy.sh` builds the site from the working tree, so edits made during a deploy leak unreleased changes into the published site. A long `ship:check` was reading the version that a dry run was about to change.

**What's beneath:** Two jobs mutating one tree race on shared files (`packages/*/dist`, `package.json`), and the result depends on timing.

**Fix:** Run the steps that write `dist` one after another. Start long checks first and make the next step wait for them. To rehearse a partial deploy, stage a fake release, run `deploy.sh --only solid`, extract the live branch (`git archive origin/gh-pages | tar -x -C $LIVE`), and compare the untouched demos byte for byte. Then reset every change.

**Rule:** Do not run two jobs that mutate the same working tree concurrently, and do not edit source while a deploy builds from it.

#### CI and CDN builds use shallow clones, so git-history data disappears

**Seen in:** browser-tools (once)

**What happened:** 0.32.0 shipped with no `<lastmod>` in the live sitemap. Locally every page had a date.

**What's beneath:** Cloudflare Pages clones with `--depth 1`. The prerender correctly refused to date pages from a single commit.

**Fix:** Reproduce by cloning the mirror `--depth 1` into scratch and running the exact `gitHistory()` there. Then make it run `git fetch --unshallow` (with a timeout) when `git rev-parse --is-shallow-repository` says true. Ship and poll the live sitemap until dates appear.

**Rule:** Anything built from git metadata must be tested at the deploy platform's clone depth.

#### An "in progress" flag must gate every outward-facing path

**Seen in:** zen-ui (once)

**What happened:** After registering an Angular binding as `inProgress`, `bun run check` failed. Generated AGENTS.md and skill files would have advertised the unshipped binding, and the site check would have probed its demo on the published site.

**Fix:** `check-release` skips in-progress bindings on a bare run and fails when one is named explicitly. Doc generators and `deploy.sh` use released bindings only. Each gate was triggered on purpose to verify it, and the check log was grepped to confirm the Angular checks actually ran.

**Rule:** "Not yet released" is one flag that every publish-side script honours. Verify each gate by triggering it, and confirm checks ran, not only that they exited 0.

#### Status questions get evidence; a repeated "ship it" checks state first

**Seen in:** browser-tools, paint-app, a WordPress-tutorial repo (several times)

**What happened:** A user assumed the session's work was live. The new URLs returned 404, `package.json` was unchanged, and the branch had 8 unpushed commits. In paint-app, the user said "ship it" just after a ship had completed.

**What's beneath:** Release steps are not idempotent. Re-running would bump the version again and publish a duplicate. Unpushed work exists on one disk only.

**Fix:** Check the live URLs, the version, `main` against `origin/main`, and unpushed commits. Report "No" plainly and offer "ship it" or a push-only backup. For a repeated "ship it", confirm that `dev`, `main`, both origins and the live site are on the shipped version, then say there is nothing to ship.

**Rule:** Answer "did we ship?" with fresh checks, and verify whether a state-changing command was already done before running it again.

#### Never ship a feature whose end-to-end check fails: discard the draft release

**Seen in:** paint-app (once)

**What happened:** v0.214.0 (the auto-updater) had a draft desktop release when the e2e update test found a progress-bar bug.

**What's beneath:** A draft release is private, so its version number can be abandoned with no user impact. The draft-first design is what made this recoverable.

**Fix:** `gh release delete v0.214.0 --yes` on the unpublished draft, bump to 0.214.1, fix, rerun the 50-minute browser suite. Later, 0.214.1's notes were folded into 0.215.0, because 0.214.1 never shipped.

**Rule:** Publish release drafts only after a real install test, and keep release notes truthful about which versions users could actually get.

#### CHANGELOG and release notes have different readers

**Seen in:** a client project, zen-ui (several times)

**What happened:** Claude added a CHANGELOG line about a dialog fix, then removed it, because the bug had never been released. zen-ui keeps a CHANGELOG for maintainers and user-facing release notes in `release-notes.ts`, deliberately not generated from each other.

**Rule:** A changelog speaks to users of released versions, so fixes to unreleased bugs go in commit history only. Release notes lead with what changed for the user. Read the latest note and the file header before writing a new one.

#### Project rules beat default commit attribution

**Seen in:** anim-engine, paint-native, a kata-repo consolidation (several times)

**What happened:** Claude added a `Co-Authored-By: Claude ...` trailer to a release commit. The project's CLAUDE.md forbids it ("multiple LLMs will be used"). Claude noticed before pushing and amended it out. An OSS publish scanner in browser-tools flagged "Co-authored-by" strings even in shipped source examples.

**Fix:** `git log -1 --format=%B | sed '/^Co-Authored-By:/d' | git commit --amend -F -` before pushing. Read the scanner's exact patterns before rewording.

**Rule:** Read the project's commit rules before the first commit of a session, and check every irreversible step against them.

### Packages and the npm registry

#### The registry is eventually consistent: poll for the exact version with a predicate you have tested

**Seen in:** vector-editor, anim-engine, zen-ui (across projects, many times)

**What happened:** After `+ @scope/pkg@0.127.0`, `npm view` still printed 0.126.0, and `npm view ...@0.127.0` returned 404. Re-publishing gave `E409 Cannot publish over previously staged version`. A background poll reported "still not visible after 10 min" although the version was live, because its success test looked for text the response never contained in that form. In vector-editor, Claude doubted the user's "I published on npm" and flagged a `.d.ts` as missing because unpkg returned 404. The user replied "It takes some time." A brand-new package also showed a `0.0.0-stage` version that nobody published.

**What's beneath:** npm accepts the upload, then processes it before the version appears in the package document and in CDN caches. That took 90 seconds to 10 minutes in these sessions, longer for a package's first upload. E409 is good news: the first publish was accepted and is staging. During that review npm itself creates a "Temporary package placeholder for staged publishing" (`0.0.0-stage`). CDNs like unpkg are derived views. A 404 there is not evidence of absence. `npm view` also reads through a local metadata cache.

**Fix:**
```bash
until npm view @scope/pkg@X.Y.Z version --prefer-online 2>/dev/null | grep -qx X.Y.Z; do sleep 15; done
curl -s https://registry.npmjs.org/@scope%2fpkg | node -e 'let d="";process.stdin.on("data",c=>d+=c).on("end",()=>{const p=JSON.parse(d);console.log(p["dist-tags"].latest, "X.Y.Z" in p.versions)})'
npm pack @scope/pkg@X.Y.Z && tar -tzf scope-pkg-X.Y.Z.tgz     # inspect real contents
```
Run the predicate once against a known-good version before trusting it. Never re-publish on E409. Deprecate the placeholder by exact version only (`npm deprecate "pkg@0.0.0-stage" "..."`), so real releases stay untouched. Never pipe a long publish into `| tail`, which shows nothing until it exits. Log to a file and watch it instead.

**Rule:** "Published" means a fresh client can resolve the exact version and its new entry points. Wait and poll before calling a publish failed.

**Working with the LLM:** Claude was twice too quick to call a publish failed. It corrected itself honestly and saved "registry lags a few minutes" to memory. Put that note in CLAUDE.md for any repo that publishes.

#### Verify the package artifact by content, from outside the repo

**Seen in:** zen-ui, erp-port, collab-docs (across sessions, many times)

**What happened:** Releases passed every gate. Claude then unpacked the tarball and grepped `package/dist` for a string unique to the change (`toast-close`, hydration markers, a `worker`-first export order). A consumer reported that zen-ui declared a vulnerable `uuid` it never imported, and that `./preflight` shipped no types. Both reproduced only on the real published tarball.

**What's beneath:** A pipeline can ship a stale `dist` with a new version number if outputs are cached or clobbered. `files` fields, `exports` maps and type paths can leave out new code while the in-repo build is fine. A bare side-effect import (`import "pkg/preflight"`) fails type-checking only under `noUncheckedSideEffectImports` (TS 5.6+), which is why only some consumers hit it. A test that compiles is meaningless without a control that must fail.

**Fix:**
```bash
tar -xzf dist-pkg/pkg.tgz -C "$T" && grep -rl 'toast-close' "$T/package/dist"
tar -xOzf dist-pkg/pkg.tgz package/package.json | node -e '...assert version and peerDependencies...'
cd "$(mktemp -d)" && npm init -y >/dev/null && npm install /abs/pkg.tgz solid-js typescript@5.9
npx -p typescript tsc --strict --noEmit consumer.ts       # plus a control import of '/nope' that must fail
```
After publishing, repeat with the registry version, using the reporter's own tsconfig. Use `npx -p typescript tsc`: a bare `npx tsc` can fetch an unrelated, deprecated `tsc` package. Before force-pushing a git-install branch, read its staged `package.json` (`git show branch:package.json`).

**Rule:** Verify every release by unpacking, grepping for the change, and installing into a clean consumer with strict types and a negative control.

#### Derive declared dependencies and exports from the built output

**Seen in:** zen-ui, erp-port (several times)

**What happened:** An artifact check reported "tslib is never imported", and three `exports` targets did not exist in `dist`. When erp-port switched from a vendored zen-ui build to the npm package, six libraries (echarts, leaflet, katex, ...) had become external imports, and none were installed. A new "declared but not imported" guard flagged 11 dependencies at first, mostly false positives, because Vite inlines non-external dependencies into chunks with no import statement.

**What's beneath:** `package.json` is a claim. The built files are the truth. Every bare import in `dist` must be a declared dependency or peer. Every declared dependency must be imported or inlined (sourcemaps name `node_modules/<pkg>/` for inlined code). Every `exports` path must exist and have a `types` condition. With an `exports` map, `require("pkg/package.json")` fails with `ERR_PACKAGE_PATH_NOT_EXPORTED` unless it is listed, and a CSS import blocked by `exports` is dropped silently by Vite, so the build is green and the styles are missing.

**Fix:** Grep `dist` for bare imports. Read `vite.config.lib.ts` `external` to see what is bundled. Count "imported or inlined". When a new guard finds more than you asked about, report it and let the owner set the scope. Here the answer was "for now only uuid", so known leftovers went on an explicit allowlist. Read installed versions with `npm ls` or by file path.

**Rule:** Declared dependencies must equal what `dist` imports or inlines, and every `exports` subpath must exist with types.

#### npm pages are immutable per version

**Seen in:** zen-ui (several times)

**What happened:** After changing `homepage` and the README link, npm still showed the old values.

**What's beneath:** The npm page text and `homepage` come from the published tarball. A published version can never be edited, so a metadata-only fix needs a new patch version for each package.

**Rule:** Batch metadata and README changes with the next real release when you can. If it cannot wait, budget a patch release per package.

#### Close the accidental publish paths when you set up a controlled one

**Seen in:** zen-ui (once)

**What happened:** While adding `scripts/publish-npm.sh`, Claude found every package still had `"publish:lib": "npm run build:lib && npm publish"`. With the old GitHub-Packages `publishConfig` removed, two of those scripts would have published to public npm unchecked. A dry run also failed with `npm error code 128 ... unknown git error`.

**What's beneath:** Leftover scripts keep working after the config around them changes, and they silently fall back to the new default registry. `npm publish dist-pkg/x.tgz` reads a bare `dir/file` as GitHub shorthand (`user/repo`). A leading `./` forces a file path.

**Fix:** Delete the old scripts. Add a `prepublishOnly` guard that prints "Publish with scripts/publish-npm.sh" and exits 1, proven by `npm publish --dry-run` exiting 1 while `npm pack` still works. The publish script publishes only the committed, checked tarball. It refuses a dirty tree, a version mismatch, the wrong registry or an already-published version.

**Rule:** When you change a publish target, grep for every other command that can publish, and make the gated path the only one.

#### Leave irreversible, credentialed steps to the human, as one paste

**Seen in:** erp-port, zen-ui, vector-editor (several times)

**What happened:** npm publishing needed the user's OTP or 2FA, which the environment lacked.

**Fix:** Run the full gate and the dry run, then give the user the exact command (`! cd ... && ./scripts/publish-npm.sh solid --publish`), noting anything surprising (here, the script would publish 0.8.273, not 0.8.272). Then poll the registry before moving consumers onto it.

**Rule:** Steps that need human credentials are called out plainly as "needs you", never faked or worked around.

#### Monorepo versioning: decide independent or locked, then enforce it in a check

**Seen in:** zen-ui (several times)

**What happened:** A Solid fix had to wait for one version shared by five packages, and the owner proposed one repo per binding. Later npm showed 13.12.0, 14.1.0, 13.12.0 and 13.13.0 across the bindings, and users asked why. The owner then decided all bindings would share one version.

**What's beneath:** The real bottleneck was the release rule, not the repo layout. Splitting repos would orphan the private `core` package and break the cross-binding parity checks, which work only in one checkout. Independent versions make semver true per package (React alone went to 14.0.0 for a breaking peer change), but users must then decode a compatibility matrix. Either choice works if a check enforces it.

**Fix:** First, per-package versions with tags like `solid@13.9.0`, plus a port queue for gaps. Later, one version for all, with three anchors: a CLAUDE.md rule, a `check:release` assertion that fails when versions differ (tested by bumping one package alone), and memory. For each package release, diff since that package's last tag (`git diff web-components@13.8.1 HEAD -- packages/web-components`) to catch unreleased drift.

**Rule:** Turn every process decision into a doc, an automated check (tested by breaking it) and a memory note. Delete the obsolete note when the decision changes.

**Working with the LLM:** Claude did not just execute "split the repos". It listed the costs, compared prior art, asked the owner, then implemented. That is the right behaviour for architecture-level asks.

#### Parity gates and port queues turn "do the others later" into a checked list

**Seen in:** zen-ui (several times)

**What happened:** `bun run check` failed: "no component exists only in Solid ... (port it, or queue it in port-queue.mjs)". After the queue was emptied, the gate caught two types that the web-components `index.ts` had forgotten to re-export. A doc-comment change made the generated API docs stale in all five packages.

**What's beneath:** The parity gate compares export names across bindings, so it catches omissions that tsc and lint cannot see. Generated references are regenerated in memory and diffed, so any doc-comment edit invalidates them.

**Fix:** Queue new names explicitly. Clear the queue last and trust the gate to list leftovers. Run `gen:*` scripts after touching exported docs. Send long check output to a log file and grep for `FAIL|exited with code [1-9]`.

**Rule:** Do not weaken a gate to pass it. Declare the debt in the queue it reads.

### Dependencies

#### A URL dependency must point at an immutable commit, never a branch

**Seen in:** crm-saas, nl-to-sql, zen-ui consumers (several times)

**What happened:** A fresh `npm install` failed with EINTEGRITY for a package whose spec was `https://raw.githubusercontent.com/<org>/zen-ui/refs/heads/dev/dist-pkg/zen-ui-solid.tgz`. A CRM had three versions in play at once: lockfile 13.6.0, `node_modules` 12.8.4, and the URL serving 13.11.0. A `github:org/zen-ui#release/solid` dependency was stuck at an old version and hung on credentials.

**What's beneath:** See the lockfile mental model. The bytes behind a branch URL change with every repack, so the recorded `integrity` goes stale. `npm ci` fails hard, and `npm install` without a lock entry silently takes whatever the branch holds now. A tag in the URL does not help here, because the tarball is repacked in a later commit than the tag.

**Fix:** Pin to the full commit SHA of the repack commit, or better, a published registry version. To repair a stale lock, re-resolve that one package (`npm install "<same URL>"`), run typecheck and build, and commit the lockfile, flagging it as a decision for the user. After a major upgrade, smoke-test both the dev server and the production build, because optional peers behave differently in each.

**Rule:** Never depend on a mutable URL in a lockfile-driven build.

**Working with the LLM:** Claude found this caveat in the project's own `.claude/skills/zen-ui` file instead of guessing. Project-local skills that explain "why it is installed this way" pay off.

#### A silent `npm install` is often waiting for a git credential prompt

**Seen in:** nl-to-sql (once)

**What happened:** `npm install` with a `github:` dependency ran for 5 minutes and was killed.

**What's beneath:** git was waiting for an interactive credential prompt that never appears in a non-interactive shell.

**Fix:** Probe with `GIT_TERMINAL_PROMPT=0 timeout 30 git ls-remote ...`, and over SSH with `BatchMode=yes`. Rerun with `timeout 1200 npm install --loglevel=http > tmp/npm-install.log`.

**Rule:** Run network installs with a timeout, a log file and `GIT_TERMINAL_PROMPT=0`, so auth problems fail fast.

#### Clear audit findings with targeted updates and `overrides`, then prove the artifact still works

**Seen in:** crm-saas, vector-editor, a private code-agent project, erp-port, an anim-engine demo site (across projects)

**What happened:** `npm audit fix` crashed with `ERR_INVALID_ARG_TYPE ... "from" argument must be of type string` on a URL-tarball dependency. Some advisories offered only semver-major "fixes". A hosting scanner flagged `seroval`, held by `solid-js`'s tilde range (`~1.6.11`) in every 1.9.x release. An earlier override of `minimatch` to 11 had made `glob` match zero files while the build still reported success. Dependabot flagged katex in erp-port, blocked by zen-ui's own peer range `^0.16.0`.

**What's beneath:**
- `npm audit fix` rebuilds the whole ideal tree. It chokes on non-registry dependencies, and it cannot lift a transitive version that an intermediate package pins.
- `overrides` forces one version across the tree, past the parent's declared range. That is powerful, and nothing warns you when it breaks an API.
- Paired packages (`glob`/`minimatch`, `seroval`/`seroval-plugins`) must move together.
- A caret on `0.x` pins the *minor* version (`^0.16.0` means `<0.17.0`), which blocks security fixes downstream.
- Exposure depends on what ships: seroval was used only for SSR serialization and absent from the client bundle.

**Fix:** Snapshot the lockfile. Raise direct ranges where needed. Add `overrides` for pinned transitive packages *and their partners*. Run `npm update` only for packages whose `fixAvailable === true` in `npm audit --json`. Record a behavioural baseline before overriding (for example `npx vsce ls | sort > before.txt`), then diff after. Run lint, typecheck, tests and a production build, then boot the built server and probe. On a path-traversal probe, a 200 was the SPA fallback HTML, not file contents, so read the body. When you own the library, widen its peer range to the API you actually use and test against the newest version. Leave a note to remove the override once the parent allows the fix.

**Rule:** Never `npm audit fix --force` on an app. Use targeted updates and overrides, diff a real output before and after, and report which advisories need major upgrades.

#### Read every message `git push` prints, and audit every lockfile

**Seen in:** erp-port, vector-editor (twice)

**What happened:** After adding six JS dependencies, `git push` printed "1 low-severity Dependabot alert". In vector-editor, the host scanner and Dependabot scanned only the public mirror. `backend/mcp`, stripped by `.ossignore`, had its own lockfile with high-severity advisories that neither saw.

**Fix:** `gh api repos/<o>/<r>/dependabot/alerts/N --jq '{state, pkg: .dependency.package.name, manifest: .dependency.manifest_path, summary: .security_advisory.summary}'`. List every lockfile in the repo and run the auditor in each folder.

**Rule:** "No alerts" from a scanner says nothing about code it does not scan. Audit every lockfile yourself.

#### Before building on a new major version, check the peer ranges and the shipped package

**Seen in:** a YouTube-content repo, a tutorial-channel repo, paint-app, hr-agent-spike (several times)

**What happened:** A 7-episode Solid 2 course plan assumed SolidStart. `npm view @solidjs/start peerDependencies` showed `solid-js: ^1.9.15`. Solid 2 full-stack apps use "start mode" in the Vite plugin instead. The TanStack Table docs 404'd through the fetcher, and the published v9 had renamed the API the model remembered (`useReactTable` moved to `/legacy`). A search did not settle whether opentype.js reads WOFF2.

**What's beneath:** A peer range is the author's machine-readable compatibility promise. The package's own code is ground truth for the exact version you would pin, while blogs, issues and model memory lag by a major version or describe others.

**Fix:** `npm view <pkg> dist-tags` and `npm view <pkg> peerDependencies`, the official migration guide, and the shipped code: `npm pack pkg@ver` into scratch (no install scripts run) and grep `dist`. That showed opentype.js throws "WOFF2 require an external decompressor library", so fontkit was chosen instead. For Rust, read `~/.cargo/registry/src/<crate>-<ver>` before writing code against its API.

**Rule:** Never trust training data for releases from the last 12 months. Check peer ranges and grep the shipped package before planning on it.

**Working with the LLM:** The user's "first confirm" step stopped a course from being built on a stack that does not exist. Ask the agent to verify version claims, its own included, before planning.

#### Switching a dependency's source is also a version upgrade

**Seen in:** erp-port, a client project, browser-tools (several times)

**What happened:** Erp-port moved from a vendored zen-ui submodule (13.4.1) to the npm package (13.8.0). A client project moved from a vendored 13.7.0 tarball to npm 13.8.1. Browser-tools's submodule was 844 commits behind.

**Fix:** Diff the versions: dependencies, peers, publish dates, changed files. Grep the CHANGELOG for "break|removed|renamed|migrat" and check the app against each break. Check for install scripts. Install, remove the vendored copy (`git submodule deinit -f`, `git rm`, `rm -rf .git/modules/...`), and prove a clean `npm ci` works. Grep the repo for every reference to the old path (scripts, Dockerfile, docs, `--recurse-submodules`). Pin to a release tag. Say what was not checked: "I did not look at the screens by eye."

**Rule:** Treat a source switch as an upgrade: review the diff and install hooks, run every gate, and update every reference.

#### Check the licence, including your own company's, before adopting a dependency or reading a reference codebase

**Seen in:** a private code-agent project, browser-tools, vector-editor, collab-notes, zen-ui (several times)

**What happened:** A zen-ui upgrade crossed 10.0.0, which relicensed the library to PolyForm Noncommercial, while the consuming site has sponsors. The Hershey fonts package says "GNU GPL v2" for its software and has a separate licence for the font data. A user wanted a "clean room" rebuild of a third-party app and suggested cloning its repos. Another asked for zero third-party runtime dependencies in a commercial Angular binding, and the first audit missed one bundled library. An on-prem product needed `@monaco-editor/loader`, which loads Monaco from a CDN by default.

**What's beneath:** "Clean room" is a property of the process. Once the agent that writes the new code has read the original source, the output arguably derives from it and inherits its copyleft. AGPL forbids "further restrictions", so it cannot be combined with a noncommercial licence in one distributed app. Licence terms travel with the bundle. CDN defaults are runtime behaviour that no type check reveals. A case-insensitive grep for "MIT" matches "emit".

**Fix:** `npm view <pkg> license peerDependencies` before agreeing to adopt. Read the CHANGELOG for licence changes and ask the owner before upgrading. Fetch the licence file itself, and keep a THIRD_PARTY_NOTICES file for bundled data and adapted code. Settle the output licence before an agent reads a reference tool's source, and keep reference clones outside the repo. Enforce "no runtime deps" in the build: the build fails if any foreign specifier remains, using an AST scan rather than a regex. After building, `grep -ohE "https?://[a-zA-Z0-9.-]+" dist -r | sort | uniq -c` and inspect each origin.

**Rule:** Licence review is part of every dependency decision, and the licence choice belongs to the owner. Enforce licence and offline rules mechanically in the build.

**Working with the LLM:** Claude raised licence issues before acting and left the decisions to the user. It also skipped a third-party tool's `setup` step, which would have registered itself into the user's agent configs.

#### Pin exact versions as the repo's convention says, and lazy-load heavy optional renderers

**Seen in:** paint-app, collab-docs (several times)

**What happened:** `bun add katex@0.16` wrote a range, but the project pins exact versions. Pathfinder needed `polygon-clipping`, already proven in a sibling project.

**Fix:** After `bun add` or `npm i`, check the written version. Pin `"katex": "0.16.47"`, or the exact version the sibling project tested, and record the licence. Inject heavy renderers (KaTeX, about 270 KB) through an interface and `import()` them on first use. Then grep `dist/assets` to prove the library landed only in its own lazy chunk.

**Rule:** Check that the written version matches the pinning convention, and keep heavy optional dependencies out of the eager bundle.

#### Stateful singleton libraries break when two copies are installed

**Seen in:** collab-notes, zen-ui (twice)

**What happened:** A throwaway Vite bundle of the React package rendered nothing: `Cannot read properties of null (reading 'useState')`. In collab-notes, a preventive check followed adding `y-prosemirror` and `prosemirror-*` to two workspace packages.

**What's beneath:** Hooks need the component and the renderer to share one React module instance. With two copies, the dispatcher that `react-dom` sets is not the one the component reads. Yjs `instanceof` checks fail across copies, and ProseMirror rejects nodes from another copy of `prosemirror-model`. Mismatched ranges in a monorepo install duplicates.

**Fix:** `resolve: { dedupe: ["react", "react-dom"] }`. List installed copies (`ls node_modules/.bun | grep -E '^(yjs|prosemirror-model|solid-js)@'`) and expect one each. Pin the same versions everywhere.

**Rule:** `null ... useState` in a monorepo means duplicate React. After adding a singleton library, check that only one copy is installed.

#### Run package-manager commands from the package's own directory

**Seen in:** paint-app (several times)

**What happened:** `bunx tsc` from the repo root printed "Resolving dependencies... Saved lockfile", then `TS5081: Cannot find a tsconfig.json file`.

**Fix:** Check `git status` for stray lockfiles or `node_modules`, then `cd frontend && bunx tsc --noEmit -p .`.

**Rule:** Put an absolute `cd` in the same command as the tool, and after an accidental run, verify nothing new was created.

#### Share code across Go modules by extracting a small module, not by reaching into `internal/`

**Seen in:** nl-to-sql (once)

**What happened:** The backend had to run the same read-only SQL check as the agent. The check lived in `agent/internal/sqlguard`, which another module cannot import.

**Fix:** Measure the coupling first (only dialect types and error codes). `git mv` it to a top-level `sqlguard/` module with its own types, and wire both modules with `go mod edit -require ... -replace=../sqlguard`. Add the module to the Makefile gates, plus a test at the seam where error types convert.

**Rule:** Before moving code into a shared module, measure its coupling, and test the type conversion at the seam.

### CI and release pipelines

#### A job "cancelled" with zero steps means no runner was acquired

**Seen in:** paint-app (several releases), collab-notes (once)

**What happened:** In Tauri desktop releases, a macOS build ended `cancelled` after about 15 minutes with zero steps run, so the update-manifest job was skipped and the draft had 13 of 17 assets. In collab-notes, an iOS job did the same. Android failed in `android-actions/setup-android@v3`, which tried to install a package that no longer exists.

**What's beneath:** This is not a timeout, since the default job timeout is 6 hours. The annotation said "The job was not acquired by Runner of type hosted even after multiple attempts" and warned of macOS arm64 capacity limits. Private org repos often have no macOS minutes, or a policy blocks them, while public repos get free macOS runners. GitHub's Ubuntu runners already ship the Android SDK, and the setup action's default package list had gone stale.

**Fix:** Read the real reason before guessing: `gh run view <id> --json jobs` (check `startedAt` and step conclusions) and the check-run annotations. Run `gh run rerun <id> --failed`, which keeps the other platforms' artifacts. For Android, drop the setup action and install only the NDK the build needs: `sdkmanager --install "ndk;<ver>"`. Send billing or policy questions to the user.

**Rule:** Before debugging a failed CI job, check whether any step ran. Prefer the runner's preinstalled toolchains over setup actions.

#### Create the draft release once, before the matrix starts

**Seen in:** paint-app (four releases in a row; recovery routine, root cause never fixed)

**What happened:** All four platform builds succeeded, but `updater-manifest` failed with "Missing signatures". The draft had 9 of 17 files. Later releases split the assets across two to four drafts. Once, `gh run rerun --failed` sat "queued" for about 9 hours while GitHub said it could not cancel a completed run.

**What's beneath:** Each matrix job ran "find or create the draft release for this tag". Two jobs raced, and GitHub ended up with two drafts of the same version. The manifest job expects every platform's `.sig` in one release.

**Fix (recovery):** `gh api repos/<o>/<r>/releases --jq '.[] | select(.draft)'` to find the drafts. Download the stray drafts' assets, upload them to the main draft with a per-file size check, and `gh api -X DELETE` only the empty drafts (no tag). Rerun the manifest job. When the rerun was stuck, Claude read the job, saw it only assembles `latest.json` from `.sig` files already in the release (no signing key needed), ran the same script locally, compared the result with the previous release, uploaded it with `--clobber` and published.

**Fix (cause):** Create the draft in a setup job that the matrix `needs`, so parallel jobs only upload.

**Rule:** Shared release state is created once, before parallel jobs start.

**Working with the LLM:** Fixing the symptom four times without fixing the workflow guarantees a fifth. End every recovery with a todo, or a change, for the root cause.

#### Diff a signed auto-update release against the last good one before publishing

**Seen in:** paint-app (several times)

**What happened:** Desktop drafts are produced by CI. One Windows run failed with "hash mismatch of downloaded file", a corrupted download of a bundling tool on the runner.

**What's beneath:** Installed apps trust the updater manifest. A draft missing a platform, or signed with a different key, breaks auto-update for every user of that platform. Transient runner faults are common.

**Fix:** Before `gh release edit vX --draft=false --latest`, compare the asset count and sizes with the last release. Compare `latest.json` platform keys and URLs (`KeyError: 'platforms'` meant the manifest was missing). Decode each signature (`base64 -d`, take the second line, `base64 -d` again) and compare the signing key ID with the previous release. After publishing, fetch `releases/latest/download/latest.json`.

**Rule:** Never publish an updater manifest you have not diffed against the last good one.

#### Keep CI YAML thin: one packaging script for local and CI, and a guarded release script

**Seen in:** an RPA project, paint-native, paint-app (several times)

**What happened:** Projects needed release binaries for Windows, Linux and macOS, sometimes for the first time. paint-app's README said only "run `cargo tauri build` on each OS". Its publish script also stripped the `build:desktop` script from the mirror's `package.json`, so CI would have failed there.

**What's beneath:** If the workflow YAML holds its own copy of the packaging commands, local and CI builds drift, and the YAML cannot be tested locally. Plain YAML parsing misses expression and shell errors. Tauri uses each OS's native webview and toolchain, so it cannot cross-compile: each installer must be built on its own OS. Building Linux on the oldest supported Ubuntu keeps glibc old enough for more distros. GUI apps have per-OS details. Windows needs `windows_subsystem = "windows"` in release builds (or a console opens behind the app) and a static C runtime. macOS universal builds need `lipo` and at least an ad-hoc signature. Unsigned builds trigger SmartScreen and Gatekeeper warnings.

**Fix:** `scripts/package.sh <version> <target>` is called by both the workflow and `scripts/release.sh`. The release script checks the version format, a clean tree, being on `main` in sync with origin, and that the tag is new locally and remotely. It runs tests, asks for confirmation, then tags and pushes; the `v*` tag triggers publishing. Trigger on tags, not every push, because macOS minutes cost far more than Linux on private repos. Lint with `actionlint` (downloaded into scratch). Test the release script against a throwaway bare clone acting as origin. Check action inputs against `action.yml` at the pinned tag, and look up current versions with `gh api .../releases/latest`. Publish through a draft release.

**Rule:** Build logic lives in scripts. Workflows stay thin and linted. Release scripts refuse unsafe states and are tested against a local bare remote.

**Working with the LLM:** Claude said honestly that "the desktop builds have never actually run", and after success that "builds passing doesn't prove the apps start". Ask for a smoke test on real machines.

#### Give every CI job a timeout, and never let spawned helpers inherit your stdout

**Seen in:** an RPA project (once)

**What happened:** The first run on a real Windows runner passed 29 smoke checks, then hung in the browser flow for more than 20 minutes, with Edge processes left behind. The job had no timeout.

**What's beneath:** The robot started Edge with `UseShellExecute = false` and no redirection, so Edge and its helper processes inherited the robot's stdout and stderr handles. A caller reading the robot's output until EOF waits until *every* holder of the pipe closes it, and Edge helpers outlive the robot. The WebSocket `ConnectAsync` also had no timeout of its own.

**Fix:** Redirect the browser's stdout and stderr to pipes the robot drains. Add a 30-second timeout to `ConnectAsync`. On close, `Kill(entireProcessTree: true)` with a bounded wait. Add `timeout-minutes` to the job. To diagnose: `gh run view <id> --json jobs` for the stuck step, `gh run cancel`, then `gh api repos/<r>/actions/jobs/<job>/logs`.

**Rule:** Long-lived child processes get their own pipes, and every CI job gets `timeout-minutes`.

**Working with the LLM:** Claude used a Monitor that emitted one line per finished job, noticed "25 minutes is far too long" and investigated instead of waiting.

#### Watch CI after pushing with a background until-loop, not `sleep`

**Seen in:** a Zig guide site, paint-native, paint-app (several times)

**What happened:** The user's standing note says: after shipping, watch CI, because CI builds against a fresh Zig master and deploys only if green. Claude tried `sleep 45`, and the harness blocked it. In paint-app, `release.sh --watch` returned at once because the dispatched run had not been picked up yet. Another time it died on a GitHub API HTTP 500 while polling.

**Fix:**
```bash
id=$(gh run list --branch main --limit 1 --json databaseId -q '.[0].databaseId')
until s=$(gh run view "$id" --json status,conclusion -q '.status+" "+.conclusion') && [[ $s == completed* ]]; do sleep 30; done; echo "$s"
```
Run it in the background. Then check the live site with a cache-busting query, since GitHub Pages caches for minutes. If a watcher dies, confirm with `gh run view <id> --json status,conclusion,jobs` before publishing.

**Rule:** "Shipped" means CI is green and the live site shows the change, not that the push succeeded.

#### Test that what CI signs is what the app verifies, and protect the signing key

**Seen in:** paint-native (once)

**What happened:** A self-updater was ported from paint-app. The `minisign` CLI was not installed, and `sudo` needed a password.

**What's beneath:** If CI signs with a format the app's verifier does not accept, every update fails, and you discover it only after shipping. If the private key is lost, installed apps reject every future update.

**Fix:** Build `rsign2` into the scratchpad. Prove with a throwaway key that `rsign sign -W` signatures (Ed25519, prehashed) pass the app's verifier (`allow_legacy = false`), and store that as a test vector in the unit tests. Only then generate the real key. Store it as an Actions secret, keep a 0600 backup, and pin the CI signer version.

**Rule:** Check signature compatibility with a throwaway key before generating the real one, and back up the signing key.

**Working with the LLM:** Claude caught a bug in its own code: a "nothing to check" branch would have sent `Removed` and wiped the licence. It also refactored a test that had re-implemented the logic instead of calling it.

### Git on untrusted repositories

#### Harden every git invocation on a repository you do not control

**Seen in:** a private code-agent project (several sessions)

**What happened:** A code-search server indexes customer repos at a pinned commit, shows freshness against the user's local HEAD, and creates writable task workspaces for an agent.

**What's beneath:** Repo-local config can run programs: `core.fsmonitor`, hooks, `core.pager`, `core.sshCommand`, smudge and clean filters. Global and system config and `GIT_*` env vars change behaviour. Working-tree reads follow symlinks and pick up uncommitted junk. A `git worktree` writes into the enrolled repo and shares its config. A string prefix check on `root/../..` or a symlink escapes the allowed root.

**Fix:**
- One git runner: argv, no shell; cleared environment; `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`; no terminal prompts; child killed on drop; capped output.
- Read content from the object database (`ls-tree` plus `cat-file --batch`) at a pinned commit, not from disk.
- Canonicalise paths (`realpath`) before comparing them with canonicalised roots. Refuse a symlinked `.git`. Detect a repo by checking for `.git` rather than running git.
- Validate server-supplied commit IDs as hex before passing them to git.
- For writable workspaces, use `git clone --shared` with config that disables hooks, symlinks (`core.symlinks=false`), fsmonitor, submodules and network protocols.
- Test with a hostile fixture repo: planted fsmonitor, hook, pager, smudge filter, and a symlink to `/etc/passwd`. Assert that no marker file appears.

**Rule:** Treat a cloned repo as hostile input. Never run plain `git status` or `git diff` in one from a privileged service.

**Working with the LLM:** One test failed with "a hook ran". The marker came from the *test's own* `git status` on the hostile fixture, not from the server. Test helpers need the same hardening.

### File formats and compatibility

#### Ship the "this needs a newer app" mechanism before any feature needs it

**Seen in:** paint-app (several times)

**What happened:** Before 1.0, a review of the binary format found three problems. The version gate refused any newer version outright. The importer copied a fixed list of fields, so unknown fields were dropped on re-save. A stale tab or old desktop app could silently overwrite a newer drawing. Earlier, the container version had been bumped for every file, even 8-bit drawings that used no new feature.

**What's beneath:** Forward compatibility works only if the *old* reader already knows how to say "this needs a newer app". The rule must ship before any feature relies on it. A version number should mean the minimum reader capability that *this file's content* needs, not the writer's version. Otherwise every file becomes unreadable by older builds for no reason.

**Fix:** A header generation plus CRC. A manifest with `requires: string[]` and `minApp`; readers refuse unknown names. Cut-short files are salvaged with a damage report. Writer stamps, and an older app that sees a newer stamp shows "saved by a newer paint-app" instead of overwriting. Write the new version only when the content uses the new feature, and teach the bounds guard about every new chunk list. Test all four directions of old/new reader against old/new writer, using the real old code in a worktree for the old reader.

**Rule:** Version files by the capability their content requires. Never import by whitelist and then save over the original.

### Build caches and tool state

#### A cache key must list every input, and "no output" from a cached step is not evidence

**Seen in:** a YouTube-content repo, a Zig regex library, collab-notes (several times)

**What happened:** A video segment cache keyed only on each scene's own module, while several chapters reused drawings from a shared file. Later, new helper files were missing from the watch list. `zig build test` printed only a summary with no test count, and a verify run printed nothing at all. After `git mv` of TypeScript project-reference packages, `tsc -b` failed with `TS6305: Output file ... has not been built from source file`. `bun test` reported 42 tests when only 23 existed.

**What's beneath:** A content-addressed cache is only as correct as its input list. Leave out a file and edits to it never invalidate the cache, so you get stale output. Zig's build cache skips a run step whose inputs are unchanged, and prints nothing. `tsc -b` trusts `.tsbuildinfo` and the emitted `.d.ts` of each referenced project, which still recorded the old paths. `tsc -b` emits `.js` copies of tests into `dist/`, and bun's discovery finds `*.test.*` anywhere.

**Fix:** Add every imported helper to the cache's `sources`, and over-include when unsure. Use `--summary all` and real exit codes. Force a rerun by touching an input. After moving TS packages, `find . -name '*.tsbuildinfo' -not -path '*/node_modules/*' -delete` and remove the emitted dirs. Scope tests to sources (`bun test src/`).

**Rule:** Update cache inputs with every new import. An unexpectedly high or low test count is a signal, not a result.

#### Building tools for a minimal system: inspect the tarball's options, and test one real use

**Seen in:** hobby-os (several times)

**What happened:** Building GTK 3 without X11 or D-Bus pulled in accessibility-bus dependencies through `at-spi2-core`. Building git failed with `cargo: not found`. In the VM, `openssl req` failed: "Can't open /etc/ssl/openssl.cnf".

**What's beneath:** Upstream had merged ATK into `at-spi2-core`, whose configure logic requires D-Bus bridge pieces. git 2.5x builds an optional Rust component by default. OpenSSL tools expect their config at `OPENSSLDIR`. Full distributions provide these silently.

**Fix:** Read `meson_options.txt` straight from the tarball (`tar -xOf x.tar.xz path`) before building, and pick the last standalone `atk` release. Build git with `NO_RUST=1 NO_PERL=1 ...`. Install OpenSSL's shipped `openssl.cnf`. Ship one CA bundle checked certificate by certificate against Mozilla's list. Check every program's NEEDED libraries are in the image.

**Rule:** For every tool added to a minimal system, test one realistic end-to-end use (clone over HTTPS, a TLS handshake), not just `--version`.

### Publishing outside git

#### Lint publishing metadata, toggle site state symmetrically, and verify as an anonymous reader

**Seen in:** a YouTube-content repo, a WordPress tutorial site (several times)

**What happened:** A Go tutorial description contained `chan<- int`, which YouTube rejects. A WordPress publish needed a helper snippet switched on during a run and off between runs, and the admin session in the Playwright profile had expired. A tutorial quoted JSON containing `/`, which WordPress can turn into `u002F`.

**What's beneath:** YouTube refuses `<` and `>` in descriptions. Tags have a 500-character limit that counts commas plus 2 extra characters for each tag containing a space. CMS filters rewrite content on save, so what you sent is not what readers see.

**Fix:** A script validates `publish.md` (length, no angle brackets, tag length computed YouTube's way). The user logs in by hand, and no credentials pass through the chat. Small scripts toggle the snippet, and a probe proves each toggle (400 means the route is on, 404 off). Fetch the live page logged out and count the sensitive characters. Stage only the files actually published.

**Rule:** Mirror the platform's own validation in a script. The human does authentication. Write a targeted live probe for each known content hazard.

### Process and planning

#### Gate paid features at the operation, not the button

**Seen in:** paint-app, erp-port (once each)

**What happened:** The user wanted vector features available only with a valid licence, or in dev mode.

**What's beneath:** A gate on a menu item is bypassed by a shortcut, a new menu or a command path that reaches the same operation. Locking something that already shipped free takes it away from current users.

**Fix:** First, diff `origin/dev` against the branch to see what had already shipped free. Ask the UX question with a recommended option. Then build one feature table (feature to tier, with a dev bypass) and gate at choke points: `setTool`, `createVectorLayer`, the shape tool's vector mode, the selection actions object, SVG import, and a layer-count limit in the engine's insertion paths. The choke points were found by grepping every caller of the underlying operation.

**Rule:** Never take away what was free. Gate the action, and enumerate entry points by grepping the operation.

#### Re-check "waiting on X" items when X lands

**Seen in:** web-framework-port (a few times)

**What happened:** After a milestone, a grep for "Not yet" in the porting doc found email verification and password-reset mails still marked as waiting on mail, which had been ported long before. Another paragraph contradicted a later section.

**Fix:** After each subsystem, `grep -n "Not yet\|not yet\|waiting"` in the docs, port what is now unblocked, and fix contradictions in the same commit.

**Rule:** When you finish a subsystem, search the docs for items that depended on it.

## Checklist

- Read `git status` at the start of a session and before every commit. Ask of each changed file: "did I change this on purpose?"
- Dry-run the add (`git add -n`), stage explicit paths, and read `git diff --cached --stat` before committing.
- Scan the staged diff for secrets, including recorded outputs and screenshots.
- Before a partial commit, export the index with `git checkout-index -a --prefix=...` and build and test it there.
- Commit only behind `&&` on the gates. Know which checks a chained gate actually ran.
- Record a baseline (`git stash -u`, run the checks, `git stash pop`) before judging type-check or lint output.
- Check `git show --stat HEAD` against the commit message.
- Use `git check-ignore -v` after adding templates, tarballs or docs that a broad ignore rule could swallow.
- Never switch branches while a dev server or long test watches the tree. Use `git push origin A:B` or a worktree.
- Before pushing one branch onto another, prove `git log HEAD..origin/<target>` is empty, and use `--ff-only`.
- After an ambiguous push or publish error, read the remote with `git ls-remote` before retrying.
- Before going public, scan the full history for secrets, PII, author emails, large blobs and missing licences.
- Rewrite history only with a backup, a tip-tree equality check and `--force-with-lease=<branch>:<full-sha>`. Tell other clones how to resync.
- Publish code from a scratch copy that you scrubbed and cold-built.
- Decide the release version at ship time from max(origin, live) + 1.
- Build the exact tree you publish, with the host's package manager.
- Verify a deploy by fetching the real bundle and grepping for the version and a new UI string, with `--max-time` and cache busting.
- Poll the registry for the exact version with `--prefer-online` or the raw registry document. Never re-publish on E409.
- Unpack every package tarball, grep it for the change, and install it into a clean consumer with strict types and a negative control.
- Pin URL dependencies to a full commit SHA, never a branch.
- Fix audit findings with targeted updates and overrides (moving paired packages together), and diff a real output before and after.
- Check peer ranges, licence and the shipped code of a dependency before adopting or upgrading it.
- Before debugging a CI failure, check whether any step ran. Rerun only failed jobs.
- Give every CI job `timeout-minutes`. Keep the YAML thin and lint it with `actionlint`.
- Diff a draft release (assets, platforms, URLs, signing key) against the last good one before publishing it.

## Rules for CLAUDE.md

- Never use `git add -A` or `git commit -a` in a working tree that contains changes you did not make. Stage explicit paths, run `git diff --cached --stat` and a secret scan, and list what you left uncommitted.
- Commit, push, merge or release only when the user explicitly asks. "Commit and push" is not "ship". Report exactly which commits were pushed and how a merge was done (PR or direct fast-forward).
- Move `main` only by fast-forward. First prove `git log HEAD..origin/main` is empty. Never use `--force`. Use `--force-with-lease=<branch>:<full-sha>` only for an approved history rewrite.
- Never run `git checkout` or `git switch` while a dev server or long-running test uses the working tree. Move refs with `git push origin A:B`, or use `git worktree add` in the scratchpad.
- When splitting work into several commits, build and test each staged snapshot (`git checkout-index -a --prefix=<scratch>/`) before committing it.
- Gate commits on test exit codes with `&&`, never `;`. Do not pipe long-running commands into `head` or `tail`. Log to a file instead.
- Before making a repository public or pushing to a new remote, scan the full history for secrets, personal data and large files, then report what remains exposed. Leave licence choices and history rewrites to the owner.
- A release is done only when the production artifact or registry serves the exact new version and contains the change. Poll for it, and never report "shipped" from a push or publish exit code.
- Before shipping, follow the project's written release procedure step by step, check that no one else has shipped (origin and the live version), and follow its commit-message and attribution rules.
- Verify every package release by unpacking the tarball, grepping for the change, and installing it into a clean consumer project with strict type checks.
- Never depend on a branch URL. Pin git or tarball dependencies to a full commit SHA or a published version, and pin versions exactly where the repo says so.
- Never run `npm audit fix --force`. Use targeted updates and `overrides`, move paired packages together, and compare a real build output before and after.
- Before adopting or upgrading a dependency, check its licence, peer dependency ranges and changelog for breaking changes, and ask the owner when the licence or a major version changes.
- Leave steps that need the user's credentials or OTP (npm publish, auth flows) to the user. Hand over the exact command.
- When running git on a repository you do not control, disable hooks, fsmonitor, pagers and filters, clear `GIT_*` config, and never use a shell.
