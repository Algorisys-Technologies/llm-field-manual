#!/usr/bin/env python3
"""Parse raw/*.md learning entries into entries.jsonl (one entry per line)."""
import re, json, glob, os
FIELDS = {'category':'Category','tags':'Stack/Tags','source':'Source','context':'Context / Symptom',
          'root_cause':"Root cause (what's beneath)",'fix':'Fix / Approach','why':'Why it works',
          'rule':'Prevention / Rule of thumb','llm':'LLM angle','recurrence':'Recurrence'}
out=[]
for f in sorted(glob.glob('raw/b*.md')):
    txt=open(f).read().split('\n## Batch summary')[0]
    for blk in re.split(r'\n(?=### )', txt):
        if not blk.startswith('### '): continue
        title, _, body = blk.partition('\n')
        e={'id':f"{os.path.basename(f)[:3]}-{len(out):04d}", 'title':title[4:].strip(), 'raw':blk.strip()}
        for k,label in FIELDS.items():
            m=re.search(r'\*\*'+re.escape(label)+r'[^*]*:\*\*\s*(.*?)(?=\n- \*\*|\Z)', body, re.S)
            e[k]=m.group(1).strip() if m else ''
        e['category']=e['category'].split('|')[0].strip().lower()
        e['tags']=[t.strip().lower() for t in re.split(r'[,;/]', e['tags']) if t.strip()]
        out.append(e)
with open('entries.jsonl','w') as fh:
    for e in out: fh.write(json.dumps(e)+'\n')
print(len(out),'entries')
