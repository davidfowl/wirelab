"""Check bounded progress, extract the two deadlocks, and replay peer actions."""
import argparse,hashlib,re,subprocess,sys,tempfile,shutil
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root.parent))
from tests.client.early_upload_checks import trial,backpressure
from tests.client.request_checks import clients
from tests.client.upload_checks import GO,HINT,REFUSE

jar=root.parents[1]/'scratch/tla2tools.jar'
digest='936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88'
def require(test,msg):
    if not test: raise RuntimeError(msg)

def state(text):
    return dict(re.findall(r'(\w+) = (.+)',text))

def run(src,fault='none',window=1,weak=False,stuck=False):
    cfg=(root/'UploadRace.cfg').read_text().replace('"pipe"',f'"{src}"').replace(
        'Window = 1',f'Window = {window}').replace('"none"',f'"{fault}"')
    if weak: cfg=cfg.replace(' Once ',' ')
    if stuck: cfg=cfg.replace(' Progress ',' ')
    if fault=='unfair': cfg=cfg.replace('SPECIFICATION Spec','SPECIFICATION Unfair')
    expectation={'none':'No error has been found','serial':'Deadlock reached','join':'Deadlock reached',
                 'hint':'Invariant Granted is violated','twice':'Invariant Once is violated',
                 'publish':'Invariant Complete is violated','unfair':'Temporal properties were violated',
                 'write':'Action property NoMoreWrites is violated'}['none' if weak or stuck else fault]
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        model=Path(shutil.copy(root/'UploadRace.tla',folder))
        (folder/'UploadRace.cfg').write_text(cfg)
        print('UploadRace',hashlib.sha256(model.read_bytes()).hexdigest(),cfg,flush=True)
        p=subprocess.run(['java',f'-Djava.io.tmpdir={folder}','-Xmx192m','-XX:+UseParallelGC','-cp',str(jar),'tlc2.TLC',
            '-workers','1','-seed','1','-dump','paths','UploadRace'],cwd=folder,
            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=90)
        print(p.stdout,flush=True)
        require(expectation in p.stdout and (p.returncode==0)==(fault=='none' or weak or stuck),expectation)
        if p.returncode==0:
            states=[state(s) for s in (folder/'paths.dump').read_text().strip().split('\n\n')]
            terminal={(s['outcome'],int(s['sent']),int(s['taken']),int(s['grants'])) for s in states
                      if s.get('outcome') in ('"failed"','"success"')}
            wanted={('"success"',4,4,1)} if src=='finite' else {
                ('"failed"',i,1,2 if weak else 1) for i in range(1,2 if src=='pipe' else window+2)}
            require(terminal==wanted,(terminal,wanted))
            print('Terminal states',sorted(terminal))
            count=int(re.search(r'(\d+) distinct states found, 0 states left',p.stdout)[1])
            distinct={tuple(sorted(s.items())) for s in states}
            require(len(distinct)==count,(len(distinct),count))
            return set(map(projection,states))
        if fault in ('serial','join'):
            trace=[state(s) for s in re.split(r'\nState \d+: ',p.stdout)[1:]]
            last=trace[-1]
            require(last['final']=='417' and last['outcome']=='"pending"' and last['taken']=='1'
                    and last['grants']=='1' and last['stopped']==('TRUE' if fault=='join' else 'FALSE'),last)
            low=1+window if src=='file' and fault=='serial' else 1
            require(low<=int(last['sent'])<=(1 if src=='pipe' else 1+window),last)
            history=[tuple(map(int,re.findall(r'\d+',s['wire']))) for s in trace]
            first=next(h for h in history if h)
            rest=history[-1][len(first):]
            require((first,rest)==(((103,100),(100,417)) if src=='pipe' else ((100,),(417,))),history)
            require(int(last['seen'])==len(first)+(len(rest) if fault=='join' else 0),last)
            require(all(s['taken']=='1' for s,h in zip(trace,history) if h==history[-1]),trace)
            print('Deadlock projection',src,fault,first,rest)
            return first,rest

def projection(s):
    wire=tuple(map(int,re.findall(r'\d+',s['wire'])))
    n=int(s['seen'])
    require(0<=n<=len(wire) and s['stopped'] in ('FALSE','TRUE'),s)
    return wire[:n],int(s['grants']),s['stopped']=='TRUE',n>0 and wire[n-1]==200

def check_lean(good,weak):
    def render(records):
        return ',\n  '.join(f'⟨{list(xs)}, {n}, {str(stop).lower()}, {str(ok).lower()}⟩'
                             for xs,n,stop,ok in sorted(records))
    print('Normal projections',sorted(good),'Changed projections',sorted(weak-good),flush=True)
    require(any(n==2 for _,n,_,_ in weak),'missing second authorization')
    source=f"""import UploadHistory
open UploadHistory
def regular : List Record := [
  {render(good)}]
def weakened : List Record := [
  {render(weak)}]
theorem allChecked : regular.all matchesRecord = true := by decide
theorem linked (r : Record) (h : r ∈ regular) :
    GrantBridge.Trace false 0 r.observed r.grants ∧
    BloodGrant.run false 0 r.observed = some r.grants ∧
    BudgetGateIL.run false 0 r.observed = some r.grants ∧ r.grants ≤ 1 := by
  obtain ⟨t,b,c,one,_⟩ := checked r ((List.all_eq_true.mp allChecked) r h)
  exact ⟨t,b,c,one⟩
theorem escaped : weakened.any (fun r => r.grants == 2 && !matchesRecord r) = true := by decide
#print axioms allChecked
#print axioms linked
#print axioms escaped
"""
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'RaceProjection.lean'
        path.write_text(source)
        proof=subprocess.run(['lean',str(path)],capture_output=True,text=True,timeout=60)
        print(proof.stdout,flush=True)
        require(proof.returncode==0 and 'sorryAx' not in proof.stdout,proof.stderr)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--replay',action='store_true')
    parser.add_argument('--lean',action='store_true',help='Require fresh extracted Lean modules on LEAN_PATH')
    args=parser.parse_args()
    good=set()
    require(hashlib.sha256(jar.read_bytes()).hexdigest()==digest,'Unexpected TLC jar')
    for src in ('pipe','file','finite'):
        for window in (1,2): good.update(run(src,window=window))
    schedules={}
    for src in ('pipe','file'):
        schedules[src]=run(src,'serial')
        require(schedules[src]==run(src,'join'),'Different wire schedules')
    for fault in ('hint','twice','publish','unfair'): run('pipe',fault)
    # TLC does not name a violated temporal property. Without Progress the
    # unfair schedule passes, so no other property rejected it.
    run('pipe','unfair',stuck=True)
    run('file','write')
    weak=run('pipe','twice',weak=True)
    if args.lean: check_lean(good,weak)
    if args.replay:
        for src,check in [('pipe',trial),('file',backpressure)]:
            packets=[b''.join({103:HINT,100:GO,417:REFUSE}[n] for n in block) for block in schedules[src]]
            for name,cmd in clients.items():
                for trace in (False,True):
                    print('Replayed',name,src,'trailers',trace,check(cmd,trace,False,*packets),flush=True)
if __name__=='__main__': main()
