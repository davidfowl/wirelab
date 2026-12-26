"""Explore both release orders, check every terminal decision against exact boundaries."""
from pathlib import Path
import hashlib,itertools,os,re,shutil,subprocess,tempfile
root=Path(__file__).resolve().parent
jar=Path(os.getenv('TLC_JAR',root.parents[1]/'scratch/tla2tools.jar'))
if hashlib.sha256(jar.read_bytes()).hexdigest()!='936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88':
    raise RuntimeError('unexpected TLC jar')
for fault,prop in [('none',None),('front','FrontBoundary'),('back','BackBoundary'),('sent','BackBoundary'),('ignore','HonorClose')]:
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        model=Path(shutil.copy(root/'ExpectPool.tla',work))
        cfg=(root/'ExpectPool.cfg').read_text().replace('"none"',f'"{fault}"')
        (work/'ExpectPool.cfg').write_text(cfg)
        print('Model source ExpectPool',hashlib.sha256(model.read_bytes()).hexdigest()+'\n'+cfg,flush=True)
        p=subprocess.run(['java',f'-Djava.io.tmpdir={tmp}','-Xmx256m','-XX:+UseParallelGC','-cp',str(jar),'tlc2.TLC',
                          '-dump','paths','-workers','1','-seed','1','ExpectPool'],cwd=tmp,
                         stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=90)
        print(p.stdout,flush=True)
        expect=f'Invariant {prop} is violated' if prop else 'No error has been found'
        if expect not in p.stdout or (p.returncode==0)!=(prop is None): raise ValueError(fault)
        if fault=='sent':
            last=dict(re.findall(r'(\w+) = (.+)',p.stdout.rsplit('State ',1)[-1]))
            if not (last['back']=='"reuse"' and last['forwarded']==last['received'] and
                    int(last['consumed'])<int(last['forwarded'])): raise ValueError(last)
            print('Even complete forwarding failed',last)
        if prop: continue
        size=int(re.search(r'Size = (\d+)',cfg)[1])
        rows=set()
        for section in (work/'paths.dump').read_text().split('\n\n'):
            row=dict(re.findall(r'(\w+) = (.+)',section))
            if not row or '"busy"' in (row['front'],row['back']): continue
            rows.add((*[int(row[k]) for k in ('received','forwarded','consumed')],
                      row['closeFront']=='TRUE',row['closeBack']=='TRUE',row['front'],row['back']))
        def decision(n,close): return '"reuse"' if n==size and not close else '"closed"'
        targets={(a,b,c,x,y,decision(a,x),decision(c,y))
                 for c,b,a in itertools.combinations_with_replacement(range(size+1),3)
                 for x,y in itertools.product((True,False),repeat=2)}
        if rows!=targets: raise ValueError(rows^targets)
        print(len(rows),'terminal decisions matched the independent boundary table')

        # Turn actual terminal rows into closed kernel-checked propositions.
        src=root.parent/'lean/PoolView.lean'
        print('Lean source PoolView',hashlib.sha256(src.read_bytes()).hexdigest(),flush=True)
        statements=[]
        for i,(r,f,c,x,y,a,b) in enumerate(sorted(rows)):
            flags=' '.join(str(v).lower() for v in (x,y,a=='"reuse"',b=='"reuse"'))
            statements.append(f'theorem row{i} : PoolView.check {size} {r} {f} {c} {flags} = true := by decide')
        (work/'Projected.lean').write_text(src.read_text()+'\n'+'\n'.join(statements)+'\n')
        result=subprocess.run(['lean','Projected.lean'],cwd=work,text=True,capture_output=True,timeout=90)
        print(result.stdout,flush=True)
        if result.returncode or 'sorryAx' in result.stdout or "'PoolView.meaning'" not in result.stdout:
            raise ValueError(result.stderr)
        print('Lean checked',len(statements),'projected TLC rows')
