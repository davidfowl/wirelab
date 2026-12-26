"""Check two distinct promises about completion and ordered successors."""
from pathlib import Path
from after_final_bridge import graph
import hashlib, re, shutil, subprocess, tempfile, sys
root=Path(__file__).resolve().parent
jar=root.parents[1]/'scratch/tla2tools.jar'
if hashlib.sha256(jar.read_bytes()).hexdigest()!='936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88':
    raise RuntimeError('unexpected TLC jar')
outcomes=set()
for fault,expect in [('none','No error has been found'),('suppress','Deadlock reached'),
                     ('wait','Deadlock reached'),('skip','Invariant Written is violated'),
                     ('head','Invariant StreamEnd is violated'),('eager','Invariant Consumed is violated'),
                     ('persist','Invariant Persistence is violated')]:
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        model=Path(shutil.copy(root/'AfterFinal.tla',work))
        cfg=(root/'AfterFinal.cfg').read_text().replace('"none"',f'"{fault}"')
        (work/'AfterFinal.cfg').write_text(cfg)
        print('Model source AfterFinal',hashlib.sha256(model.read_bytes()).hexdigest()+'\n'+cfg,flush=True)
        p=subprocess.run(['java',f'-Djava.io.tmpdir={tmp}','-Xmx256m','-XX:+UseParallelGC','-cp',str(jar),'tlc2.TLC',
                          '-dump','paths','-workers','1','-seed','1','AfterFinal'],cwd=tmp,
                         stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=90)
        print(p.stdout,flush=True)
        if expect not in p.stdout or (p.returncode==0)!=(fault=='none'): raise ValueError(fault)
        def decode(section):
            return {k:v.strip('"') for k,v in re.findall(r'(\w+) = (.+)',section)}
        if fault=='none':
            subprocess.run(['java',f'-Djava.io.tmpdir={tmp}','-Xmx256m','-XX:+UseParallelGC','-cp',str(jar),'tlc2.TLC',
                            '-dump','dot','trial','-workers','1','-seed','1','AfterFinal'],cwd=tmp,
                           stdout=subprocess.PIPE,check=True,timeout=90)
            graph(work,root)
            states=[decode(section) for section in (work/'paths.dump').read_text().split('\n\n') if section.strip()]
            for r in states:
                if r['outcome']!='open':
                    outcomes.add((r['kind'],r['close']=='TRUE',int(r['sent']),int(r['read']),r['outcome']))
            expected={('stream',False,3,3,'parsed'),('stream',True,3,3,'closed'),
                      ('empty',False,3,3,'parsed'),('empty',True,0,0,'closed')}
            if outcomes!=expected: raise ValueError(outcomes)
            early={int(r['read']) for r in states if r['queued']=='TRUE' and r['kind']=='empty'}
            if early!={1,2,3}: raise ValueError(early)
            print('Queued successor with origin counts',sorted(early),'terminal projections',sorted(outcomes))
        if fault in ('wait','suppress','eager'):
            last=decode(p.stdout.rsplit('State ',1)[-1])
            if (last['kind'],last['close'],last['seen'])!=('empty','FALSE','TRUE'): raise ValueError(last)
            if fault=='wait' and (last['sent'],last['relayed'],last['read'])!=('2','1','0'): raise ValueError(last)
            if fault=='suppress' and last['sent']!='0': raise ValueError(last)
            if fault=='eager' and int(last['read'])>=3: raise ValueError(last)
            print('Changed schedule',fault,last)
if '--replay' in sys.argv:
    sys.path.insert(0,str(root.parent))
    from tests.models.after_final_checks import replay
    replay(sorted(outcomes))
