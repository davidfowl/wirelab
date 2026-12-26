from pathlib import Path
from duplex_bridge import check
import hashlib,re,shutil,subprocess,tempfile
root=Path(__file__).resolve().parent
jar=root.parents[1]/'scratch/tla2tools.jar'
if hashlib.sha256(jar.read_bytes()).hexdigest()!='936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88':
    raise RuntimeError('unexpected TLC jar')
for fault,expect in [('none','No error has been found'),('serial','Deadlock reached'),
                     ('late','Deadlock reached'),('hint','Invariant NoHintStop is violated'),
                     ('partial','Invariant Complete is violated')]:
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        model=Path(shutil.copy(root/'Duplex.tla',work))
        cfg=(root/'Duplex.cfg').read_text().replace('"none"',f'"{fault}"')
        (work/'Duplex.cfg').write_text(cfg)
        print('Model source Duplex',hashlib.sha256(model.read_bytes()).hexdigest(),cfg,flush=True)
        p=subprocess.run(['java',f'-Djava.io.tmpdir={tmp}','-Xmx256m','-XX:+UseParallelGC','-cp',str(jar),'tlc2.TLC',
                          '-dump','paths','-workers','1','-seed','1','Duplex'],cwd=tmp,
                         stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=90)
        print(p.stdout,flush=True)
        if expect not in p.stdout or (p.returncode==0)!=(fault=='none'):
            raise ValueError(fault)
        if fault=='none':
            flags=['java',f'-Djava.io.tmpdir={work}','-Xmx256m','-XX:+UseParallelGC','-cp',str(jar),'tlc2.TLC',
                   '-dump','dot','trial','-workers','1','-seed','1','Duplex']
            subprocess.run(flags,cwd=work,check=True,timeout=90,stdout=subprocess.PIPE)
            check(work,root.parent/'lean/Duplex.lean')
            outcomes=set()
            for section in (work/'paths.dump').read_text().split('\n\n'):
                row=dict(re.findall(r'(\w+) = (.+)',section))
                if row.get('outcome') in ('"failed"','"reported"'):
                    outcomes.add((int(row['seen']),row['content'].strip('"'),row['outcome'].strip('"')))
            if outcomes!={(200,'complete','reported'),(413,'complete','reported'),(413,'short','failed')}:
                raise ValueError(outcomes)
            print('Terminal histories',sorted(outcomes))
        if fault=='serial':
            trace=p.stdout.split('Deadlock reached')[-1].split('State ')[-1]
            last=dict(re.findall(r'(\w+) = (.+)',trace))
            if not (last['reply']=='413' and last['seen']!='413' and
                    int(last['sent'])==int(last['taken'])+1 and int(last['sent'])<4):
                raise ValueError(last)
            print('Serial writer blocked with 413 unread')
