"""Ask Lean to check every edge of the fault-free TLC graph after projection."""
from pathlib import Path
import hashlib, os, re, shutil, subprocess

def witness(a,b):
    sent,taken,reply,seen,content,outcome=a
    if outcome: return None
    if b[0]!=sent: return '.write (by decide) (by decide) (by decide)'
    if b[1]!=taken: return '.read (by decide) (by decide)'
    if b[2]!=reply:
        return {103:'.hint (by decide)',200:'.accept (by decide) (by decide)',
                413:'.refuse (by decide) (by decide) (by decide)'}[b[2]]
    if b[3]!=seen: return '.observe (by decide)'
    if b[4]!=content: return f'.supply (by decide) (by decide) {b[4]} (by decide)'
    return '.publish (by decide) (by decide)'

def check(folder,src):
    graph=(folder/'trial.dot').read_text()
    rows={}
    edges=[]
    initial=[]
    for line in graph.splitlines():
        edge=re.match(r'^(-?\d+) -> (-?\d+) ',line)
        if edge:
            edges.append(edge.groups())
            continue
        node=re.match(r'^(-?\d+) \[label="(.*?)",',line)
        if not node: continue
        key,label=node.groups()
        d=dict(re.findall(r'(\w+) = ([^\n]+)',label.replace('\\n','\n').replace('\\"','')))
        if (int(d['seen'])==413)!=(d['stopped']=='TRUE'): raise ValueError(d)
        row=tuple(int(d[k]) for k in ('sent','taken','reply','seen'))+(
            ['waiting','complete','short'].index(d['content']),
            ['pending','reported','failed'].index(d['outcome']))
        if key in rows or row in rows.values(): raise ValueError('non-injective projection')
        rows[key]=row
        if 'style = filled' in line: initial.append(key)
    if len(rows)!=80 or len(edges)!=151 or len(initial)!=1: raise ValueError((len(rows),len(edges),initial))
    names={key:f's{i}' for i,key in enumerate(rows)}
    lines=['import Duplex','open Duplex']
    for key,row in rows.items():
        name=names[key]
        lines.append(f'def {name} : State := ⟨'+','.join(map(str,row))+'⟩')
        lines.append(f'example : valid 4 1 {name} := by unfold valid; decide')
    lines.append(f'example : {names[initial[0]]} = initial := rfl')
    loops=0
    for start,end in edges:
        a,b=names[start],names[end]
        proof=witness(rows[start],rows[end])
        if not proof:
            lines.append(f'example : {a} = {b} ∧ {a}.outcome ≠ 0 := by decide')
            loops+=1
        else:
            lines.append(f'example : step 4 1 {a} {b} := ⟨by decide, {proof}⟩')
    env=dict(os.environ,LEAN_PATH=str(folder))
    shutil.copy(src,folder/'Duplex.lean')
    code=folder/'Graph.lean'
    code.write_text('\n'.join(lines)+'\n')
    for name in ('Duplex','Graph'):
        p=subprocess.run(['lean','-o',name+'.olean',name+'.lean'],cwd=folder,env=env,
                         text=True,capture_output=True,timeout=180)
        if p.returncode or 'sorryAx' in p.stdout: raise RuntimeError((p.stdout+p.stderr)[:2000])
        print(name,hashlib.sha256((folder/(name+'.lean')).read_bytes()).hexdigest(),p.stdout)
    print(f'Lean checked {len(rows)} projected states, {len(edges)-loops} work transitions and {loops} terminal loops')
