#!/usr/bin/env python3
"""Replace private names with generic labels before publishing.

usage: anonymize.py --map names.tsv FILE...      rewrite files in place
       anonymize.py --map names.tsv --check FILE...  exit 1 if any private name is left

names.tsv (keep it out of every repo):
  exact<TAB>old text<TAB>new text   case-sensitive substring, applied first
  regex<TAB>pattern<TAB>replacement  Python regex, case-sensitive, applied second
  old<TAB>new                       case-insensitive whole token, applied in file order;
                                    keeps a leading capital and fixes "a"/"an" before it
"""
import re, sys, pathlib

def load(path):
    exact, rx, tok = [], [], []
    for line in pathlib.Path(path).read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        f = line.split("\t")
        if f[0] == "exact": exact.append((f[1], f[2]))
        elif f[0] == "regex": rx.append((re.compile(f[1]), f[2]))
        else: tok.append((f[0], f[1]))
    return exact, rx, tok

def pat(word):
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])", re.I)

def article_pat(word):  # optional preceding a/an, then the token
    return re.compile(r"(?<![A-Za-z0-9])(?:([Aa]n?) )?" + re.escape(word) + r"(?![A-Za-z0-9])", re.I)

def replace_token(s, word, new):
    def sub(m):
        rep = new[:1].upper() + new[1:] if m.group(0)[len(m.group(1) or "") and len(m.group(1)) + 1:][:1].isupper() else new
        art = m.group(1)
        if art:
            vowel = rep[:1].lower() in "aeiou"
            a = ("an" if vowel else "a"); a = a.capitalize() if art[0] == "A" else a
            return a + " " + rep
        return rep
    return article_pat(word).sub(sub, s)

def main(argv):
    if "--map" not in argv:
        sys.exit(__doc__)
    i = argv.index("--map"); exact, rx, tok = load(argv[i + 1]); rest = argv[:i] + argv[i + 2:]
    check = "--check" in rest; files = [a for a in rest if a != "--check"]
    left, changed = 0, 0
    for p in map(pathlib.Path, files):
        s = o = p.read_text()
        if check:
            for r, _ in rx:
                for m in r.finditer(s):
                    left += 1; print(f"{p}:{s.count(chr(10), 0, m.start()) + 1}: {m.group(0)}")
            for word, _ in tok:
                for m in pat(word).finditer(s):
                    left += 1; ln = s.count("\n", 0, m.start()) + 1
                    print(f"{p}:{ln}: {m.group(0)}")
            continue
        for a, b in exact: s = s.replace(a, b)
        for r, b in rx: s = r.sub(b, s)
        for a, b in tok: s = replace_token(s, a, b)
        if s != o: p.write_text(s); changed += 1
    if check:
        print(f"{left} private names left"); sys.exit(1 if left else 0)
    print(f"anonymized {changed} files")

if __name__ == "__main__":
    main(sys.argv[1:])
