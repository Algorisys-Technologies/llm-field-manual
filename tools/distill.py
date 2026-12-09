#!/usr/bin/env python3
"""Distill Claude Code session transcripts into compact, readable digests.

Keeps: human prompts, assistant prose, tool calls (short), tool errors.
Drops: request blobs, thinking, snapshots, attachments, successful tool output.

Usage: distill.py <projects_dir> <out_dir>
Writes one <project>.md per project folder (sessions in time order).
"""
import json, os, re, sys, glob

ERR = re.compile(r"(error|exception|traceback|failed|fatal|panic|cannot|not found|denied|undefined|segfault|exit code [1-9])", re.I)

def clip(s, n):
    s = s.strip()
    return s if len(s) <= n else s[:n] + f" …[+{len(s)-n}]"

def tool_input(name, inp):
    if not isinstance(inp, dict):
        return clip(str(inp), 200)
    for k in ("command", "file_path", "pattern", "query", "url", "prompt", "description"):
        if k in inp:
            return f"{k}={clip(str(inp[k]), 300)}"
    return clip(json.dumps(inp)[:300], 300)

def result_text(c):
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(b.get("text", "") for b in c if isinstance(b, dict))
    return ""

def distill_session(path):
    out, first_ts, title = [], None, None
    for line in open(path, errors="replace"):
        try:
            o = json.loads(line)
        except Exception:
            continue
        t = o.get("type")
        if t == "ai-title":
            title = o.get("title") or o.get("aiTitle") or title
        if o.get("isSidechain") or t not in ("user", "assistant"):
            continue
        first_ts = first_ts or o.get("timestamp")
        content = (o.get("message") or {}).get("content")
        if t == "user":
            human = o.get("origin", {}).get("kind") == "human" or o.get("turnOrigin") == "human"
            if isinstance(content, str):
                if not content.startswith("<") or human:
                    out.append(f"\n### USER\n{clip(content, 2500)}")
                continue
            for b in content or []:
                bt = b.get("type")
                if bt == "text" and (human or not b.get("text", "").startswith("<")):
                    out.append(f"\n### USER\n{clip(b['text'], 2500)}")
                elif bt == "tool_result":
                    txt = result_text(b.get("content"))
                    if b.get("is_error") or (ERR.search(txt[:1500]) and len(txt) < 20000):
                        tag = "TOOL_ERROR" if b.get("is_error") else "TOOL_OUTPUT(err-like)"
                        out.append(f"  <{tag}> {clip(txt, 700)}")
        else:
            for b in content or []:
                bt = b.get("type")
                if bt == "text" and b.get("text", "").strip():
                    out.append(f"\n**CLAUDE:** {clip(b['text'], 1500)}")
                elif bt == "tool_use":
                    out.append(f"  - {b.get('name')}: {tool_input(b.get('name'), b.get('input'))}")
    if not out:
        return None, first_ts
    head = f"\n\n## Session {os.path.basename(path)[:8]} — {first_ts or '?'}" + (f" — {title}" if title else "")
    return head + "\n" + "\n".join(out), first_ts

def main(src, dst, since=""):
    """since: ISO date; only sessions that start on or after it (for incremental updates)."""
    os.makedirs(dst, exist_ok=True)
    for proj in sorted(os.listdir(src)):
        if proj.startswith("-tmp"):
            continue
        sessions = []
        for f in glob.glob(os.path.join(src, proj, "*.jsonl")):
            body, ts = distill_session(f)
            if body and (ts or "") >= since:
                sessions.append((ts or "", body))
        if not sessions:
            continue
        sessions.sort()
        name = re.sub(r"^-home-[^-]+-", "", proj)
        with open(os.path.join(dst, name + ".md"), "w") as fh:
            fh.write(f"# Digest: {name}\n")
            for _, b in sessions:
                fh.write(b)

if __name__ == "__main__":
    # usage: distill.py ~/.claude/projects digests/ [--since 2026-12-09]
    a = sys.argv[1:]
    since = a[a.index("--since") + 1] if "--since" in a else ""
    main(a[0], a[1], since)
