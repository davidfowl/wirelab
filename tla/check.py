from pathlib import Path
from histories import pipeline, uploads, reuse, switches, framing
import re
import hashlib, subprocess, tempfile, shutil, urllib.request
root = Path(__file__).resolve().parent
jar = root.parents[1]/'scratch/tla2tools.jar'
jar.parent.mkdir(exist_ok=True)
digest = '936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88'
if not jar.exists():
    urllib.request.urlretrieve('https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar',jar)
if hashlib.sha256(jar.read_bytes()).hexdigest() != digest:
    raise ValueError('unexpected TLC artifact')
def run(fault, weak, expected, model="Pipeline", extra=False, claim=False):
    cfg = (root/f'{model}.cfg').read_text().replace('"none"',f'"{fault}"')
    if extra: cfg = cfg.replace('Extra = FALSE','Extra = TRUE')
    if claim: cfg += 'INVARIANT NoRejectedBody\n'
    if weak:
        cfg = cfg.replace(' Ownership','').replace(' Content','')
    with tempfile.TemporaryDirectory() as d:
        shutil.copy(root/f'{model}.tla',d)
        (Path(d)/f'{model}.cfg').write_text(cfg)
        p = subprocess.run(['java',f'-Djava.io.tmpdir={d}','-Xmx512m','-XX:+UseParallelGC','-cp',str(jar),'tlc2.TLC',
                            '-dump','paths','-workers','1','-seed','1',model],cwd=d,
                            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=90)
        print('Model source',model,hashlib.sha256((Path(d)/f'{model}.tla').read_bytes()).hexdigest())
        print(model,cfg,p.stdout,flush=True)
        if expected not in p.stdout or (p.returncode == 0) != (expected == 'No error has been found'):
            raise RuntimeError('unexpected model result')
        if p.returncode == 0 and model=='Reframe':
            outcomes=set()
            for state in (Path(d)/'paths.dump').read_text().strip().split('\n\n'):
                row=dict(re.findall(r'(\w+) = (.+)',state))
                if row['done']=='TRUE':
                    outcomes.add((row['src'].strip('"'),row['dst'].strip('"'),int(row['n'])))
            if outcomes!=framing():
                raise ValueError(('framing outcomes differ',outcomes ^ framing()))
            print('Checked framing outcomes',sorted(outcomes))
        elif p.returncode == 0 and model=='Switch':
            outcomes=set()
            for state in (Path(d)/'paths.dump').read_text().strip().split('\n\n'):
                row=dict(re.findall(r'(\w+) = (.+)',state))
                if row['decision']=='"refuse"' or (row['accepted']=='TRUE' and
                    row['relayed']=='4' and row['output']==row['payload']):
                    outcomes.add((row['kind'].strip('"'),row['reply'].strip('"'),row['accepted']=='TRUE'))
            if outcomes!=switches():
                raise ValueError(('switch outcomes differ',outcomes ^ switches()))
            print('Checked switch outcomes',sorted(outcomes))
        elif p.returncode == 0 and model=='Reuse':
            outcomes=set()
            for state in (Path(d)/'paths.dump').read_text().strip().split('\n\n'):
                row=dict(re.findall(r'(\w+) = (.+)',state))
                if row['action']=='"drop"' or row['parsed']=='TRUE':
                    outcomes.add((int(row['limit']),row['closing']=='TRUE',row['action'].strip('"')))
            if outcomes!=reuse():
                raise ValueError(('reuse outcomes differ',outcomes ^ reuse()))
            print('Checked terminal outcomes',sorted(outcomes))
        elif p.returncode == 0:
            field,cursor,expected_set = (('wire','seen',uploads(extra)) if model=='Continue'
                                         else ('replies','read',pipeline()))
            histories=set()
            for state in (Path(d)/'paths.dump').read_text().strip().split('\n\n'):
                fields=dict(re.findall(r'(\w+) = (.+)',state))
                seq=tuple(map(int,re.findall(r'\d+',fields[field])))
                if seq and seq[-1] in (204,417,200) and int(fields[cursor])==len(seq):
                    if model=='Continue' or seq[-1]==204:
                        histories.add(seq)
            if histories!=expected_set:
                raise ValueError(('terminal histories differ',histories ^ expected_set))
            print('Checked terminal histories',sorted(histories))
run('none',False,'No error has been found','Reframe')
run('swap',True,'No error has been found','Reframe')
for fault, prop in [('swap','Content'),('length','Boundary'),('omit','Boundary'),('duplicate','Suffix')]:
    run(fault,False,f'Invariant {prop} is violated','Reframe')

run('none',False,'No error has been found','Switch')
for fault, prop in [('cr','HeadComplete'),('token','Consent'),('advert','Consent'),('unsolicited','Consent'),('discard','Exact')]:
    run(fault,False,f'Invariant {prop} is violated','Switch')

def reuse_checks():
    run('none',False,'No error has been found','Reuse')
    for fault, prop in [('zero','Complete'),('data','Boundary'),('close','Persistence')]:
        run(fault,False,f'Invariant {prop} is violated','Reuse')

reuse_checks()
run('none',False,'No error has been found')
for actor in ['proxy','client']:
    run(actor,False,'Invariant Ownership is violated')
    run(actor,True,'Deadlock reached')

for extra in [False,True]:
    run('none',False,'No error has been found','Continue',extra)
run('hint',False,'Invariant Granted is violated','Continue')
run('twice',False,'Invariant Once is violated','Continue',True)
run('hold',False,'Deadlock reached','Continue')
run('none',False,'Invariant NoRejectedBody is violated','Continue',True,True)
