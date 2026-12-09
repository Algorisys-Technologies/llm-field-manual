#!/usr/bin/env python3
"""Assign each entry in entries.jsonl to one KB chapter by keyword scoring."""
import json, re, collections
CH = {
 '01-llm-collaboration': 'claude-code claude code llm subagents subagent autonomy honesty memory permissions handoff planning communication review code-review agents.md hooks mcp prompting scope approvals consent context skills skill workflow reporting accuracy spec-first agent agents delegation',
 '02-verification-testing': 'testing tests verification tdd playwright flaky-tests flaky fixtures differential-testing difftest oracle e2e vitest go-test regression screenshots benchmarking mutation test jest coverage visual-regression',
 '03-shell-processes-env': 'bash shell pkill process-management background-tasks disk-space sed heredoc grep dev-server linux monitor systemd quoting awk find oomd tmux ports port make powershell windows wsl',
 '04-git-release-ci': 'git github gh-cli ci github-actions release npm publishing versioning git-worktree git-stash gitignore monorepo changelog semver tags merge rebase bun pnpm package-manager dependencies licensing',
 '05-zig': 'zig comptime ziglings allocator allocators',
 '06-rust': 'rust cargo axum tokio tauri wasm unsafe borrow',
 '07-go': 'go golang fiber goroutine go-test gorm',
 '08-typescript-node': 'typescript javascript node nodejs json vite hmr esbuild deno',
 '09-python-dotnet-elixir': 'python csharp dotnet .net elixir phoenix django fastapi linqpad c#',
 '10-frontend-ui': 'solidjs solid react css canvas webgl webgl2 accessibility a11y ui-kit ux rendering yjs prosemirror i18n fonts web-components kobalte indexeddb pointer-events undo animation compositor wayland dom svg tailwind unocss angular design layout responsive theming dark-mode anim-engine paint-app vector',
 '11-data-backend': 'postgres sqlite sql mysql mongodb migrations transactions concurrency race-condition api-design caching database websocket sse background-jobs queue orm redis auth',
 '12-erp-porting': 'erpnext frappe erp porting accounting payroll gst tax ledger invoice oracle-port laravel upstream',
 '13-media-content': 'ffmpeg tts elevenlabs youtube narration thumbnails video audio remotion seo stickman subtitles captions shorts',
 '14-systems-os-vm': 'qemu vm-test os kernel boot hobby-os uefi bootloader x86 drivers firmware iso vm',
 '15-security-privacy': 'security owasp secrets privacy supply-chain xss csrf injection sandbox pii cors tls encryption',
 '16-infra-docker-perf': 'docker docker-compose performance profiling memory-leak nginx caddy deploy deployment kubernetes oom cloud',
}
KW={k:set(v.split()) for k,v in CH.items()}
order=list(CH)
E=[json.loads(l) for l in open('entries.jsonl')]
for e in E:
    words=set(re.findall(r'[a-z0-9.#+-]+', e['title'].lower()))
    sc=collections.Counter()
    for k,kw in KW.items():
        sc[k]+=2*sum(1 for t in e['tags'] if t in kw)+sum(1 for w in words if w in kw)
    if e['category']=='llm-workflow': sc['01-llm-collaboration']+=3
    best=max(order,key=lambda k:(sc[k],-order.index(k)))
    e['chapter']=best if sc[best]>0 else ('01-llm-collaboration' if e['category'] in('llm-workflow','workflow') else '99-misc')
with open('entries.jsonl','w') as fh:
    for e in E: fh.write(json.dumps(e)+'\n')
c=collections.Counter(e['chapter'] for e in E)
for k in sorted(c): print(f"{k:28} {c[k]:4} {sum(len(e['raw']) for e in E if e['chapter']==k)//1000}KB")
