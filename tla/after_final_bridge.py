"""Compare the projected set of available moves, including missing edges."""
from pathlib import Path
import hashlib, os, re, shutil, subprocess

def graph(work,root):
    rows={}
    edges=set()
    for line in (work/'trial.dot').read_text().splitlines():
        edge=re.match(r'^(-?\d+) -> (-?\d+) ',line)
        if edge: edges.add(edge.groups())
        node=re.match(r'^(-?\d+) \[label="(.*?)",',line)
        if not node: continue
        key,label=node.groups()
        d=dict(re.findall(r'(\w+) = ([^\n]+)',label.replace('\\n','\n').replace('\\"','')))
        if len(d)!=9 or key in rows or d in rows.values(): raise ValueError(d)
        rows[key]=d
    if len(rows)!=52 or any(a not in rows or b not in rows for a,b in edges):
        raise ValueError((len(rows),len(edges)))
    def counts(row): return tuple(int(row[k]) for k in ('sent','relayed','read'))
    def literal(c): return '⟨'+','.join(map(str,c))+'⟩'
    lines=['import AfterFinal','open AfterFinal']
    moves=0
    active=0
    missing=None
    for key,r in rows.items():
        here=counts(r)
        eligible=r['outcome']=='open' and (r['kind']=='stream' or
                (r['close']=='FALSE' and r['seen']=='TRUE'))
        successors={counts(rows[b]) for a,b in edges if a==key}-{here}
        if not eligible and successors: raise ValueError(r)
        lines.append(f'example : Ordered 3 1 {literal(here)} := by unfold Ordered; decide')
        if not eligible: continue
        active+=1
        moves+=len(successors)
        ordered=sorted(successors,reverse=True)
        code=f'moves 3 1 {literal(here)}'
        target='['+','.join(map(literal,ordered))+']'
        lines.append(f'example : {code} = {target} := by decide')
        if r['kind']=='empty' and here==(2,1,0) and ordered==[(2,1,1)]:
            missing=code
    if not missing: raise ValueError('missing full-window state')
    env=dict(os.environ,LEAN_PATH=str(work))
    for name in ('FixedDrain','AfterFinal','Graph'):
        path=work/(name+'.lean')
        if name=='Graph': path.write_text('\n'.join(lines)+'\n')
        else: shutil.copy(root.parent/'lean'/path.name,path)
        p=subprocess.run(['lean','-o',name+'.olean',path.name],cwd=work,env=env,
                         text=True,capture_output=True,timeout=120)
        if p.returncode or 'sorryAx' in p.stdout: raise RuntimeError((p.stdout+p.stderr)[:2000])
        print(name,hashlib.sha256(path.read_bytes()).hexdigest(),p.stdout)
    print('Lean checked',len(rows),'TLC states,',active,'available move sets,',moves,'byte edges')
    # A forward-only inclusion check accepts removal of the only drain.
    (work/'Omit.lean').write_text('import AfterFinal\nopen AfterFinal\n'
        f'example : ∀ q ∈ ([] : List Counts), Move 3 1 ⟨2,1,0⟩ q := by simp\n'
        f'example : {missing} = [] := by decide\n')
    p=subprocess.run(['lean','Omit.lean'],cwd=work,env=env,text=True,capture_output=True,timeout=60)
    if p.returncode!=1 or 'Omit.lean:4:' not in p.stdout or 'Omit.lean:3:' in p.stdout or 'false' not in p.stdout:
        raise ValueError(p.stdout+p.stderr)
    print('One-way inclusion accepted an empty edge set. Lean rejected equality after removing the sole drain.')
