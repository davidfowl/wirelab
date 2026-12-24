"""Check pinned upstream citations against the local sparse clones."""
from collections import Counter
from pathlib import Path
import re
import subprocess

root=Path(__file__).resolve().parents[1]
repos={}
for line in (root/'evidence/sources.lock').read_text().splitlines():
    name,_,rev=line.split()
    path=root.parent/'comparisons'/name.split('/')[-1]
    actual=subprocess.check_output(['git','rev-parse','HEAD'],cwd=path,text=True).strip()
    if actual!=rev: raise SystemExit(f'{name} has {actual}, expected {rev}')
    repos[name]=(path,rev)

pattern=re.compile(r'https://github.com/([^/]+/[^/]+)/blob/([0-9a-f]{40})/([^# )]+)#L(\d+)(?:-L(\d+))?')
counts=Counter()
errors=[]
for docs in (sorted((root/'spec').glob('*.md')), sorted((root/'evidence').glob('*.md')), [root/'walkthrough.html', root/'docs/JOURNAL.md', root/'tla/README.md']):
    for doc in docs:
        for match in pattern.finditer(doc.read_text()):
            name,rev,file,start,end=match.groups()
            path,pin=repos[name]
            target=path/file
            if (pin!=rev or not target.is_file() or
                not 1<=int(start)<=int(end or start)<=len(target.read_bytes().splitlines()) or
                subprocess.run(['git','diff','--quiet','HEAD','--',file],cwd=path).returncode):
                errors.append(f'{doc.name} {match.group()}')
            counts[name]+=1
if errors: raise SystemExit('\n'.join(errors))
if counts.keys()!=repos.keys(): raise SystemExit(f'Uncited repos: {repos.keys()-counts.keys()}')
print(sum(counts.values()),'pinned line references checked in spec, evidence, walkthrough, journal and TLA+ notes')
for name in sorted(counts): print(name,counts[name])
