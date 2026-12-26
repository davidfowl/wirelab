"""Bounded upload-limit model. Replay the observed terminal classes at the native cap."""
import argparse,hashlib,re,shutil,subprocess,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root.parent))
jar=root.parents[1]/'scratch/tla2tools.jar'

def verify(check,detail):
    if not check: raise RuntimeError(detail)

def state(text):
    return dict(re.findall(r'(\w+) = (.+)',text))

def run(fault,expected,limit=3):
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        model=Path(shutil.copy(root/'SourceEnd.tla',folder))
        cfg=(root/'SourceEnd.cfg').read_text().replace('"none"',f'"{fault}"').replace('Limit = 3',f'Limit = {limit}')
        (folder/'SourceEnd.cfg').write_text(cfg)
        print('SourceEnd',hashlib.sha256(model.read_bytes()).hexdigest(),cfg,flush=True)
        proc=subprocess.run(['java',f'-Djava.io.tmpdir={tmp}','-Xmx192m','-XX:+UseParallelGC','-cp',str(jar),'tlc2.TLC',
            '-workers','1','-seed','1','-dump','paths','SourceEnd'],cwd=tmp,
            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=90)
        out=proc.stdout
        print(out,flush=True)
        verify(expected in out and (proc.returncode==0)==(fault=='none'),expected)
        if fault in ('silent','half'):
            s=state(out.split('Deadlock reached')[-1].split('State ')[-1])
            verify(s['writer']=='"failed"' and s['result']=='"pending"' and int(s['sent'])==limit
                   and s['ending']==('"open"' if fault=='silent' else '"eof"') and int(s['received'])<2,s)
            print('Deadlock with',s['ending'],'on producer failure')
        if fault=='none':
            states=[state(s) for s in (folder/'paths.dump').read_text().strip().split('\n\n')]
            outcomes={(int(s['blocks'])-limit,int(s['offer']),s['result'],s['ending'])
                      for s in states if s['result']!='"pending"'}
            verify(outcomes=={(0,0,'"success"','"lastChunk"')} |
                   {(1,i,'"failed"','"eof"') for i in range(3)},outcomes)
            print('Terminal classes',sorted(outcomes))
            return outcomes

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--replay',action='store_true')
    args=parser.parse_args()
    verify(hashlib.sha256(jar.read_bytes()).hexdigest()=='936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88','unexpected TLC jar')
    outcomes=run('none','No error has been found')
    verify(outcomes==run('none','No error has been found',1),'limit changed outcomes')
    for fault in ('silent','half'): run(fault,'Deadlock reached')
    run('early','Invariant BothComplete is violated')
    run('zero','Invariant Terminator is violated')
    if args.replay:
        from tests.client.source_end_checks import test,OK,CLIENTS
        for cmd in CLIENTS:
            for trace in (False,True):
                for over,offer,_,_ in sorted(outcomes):
                    result=test(cmd,trace,bool(over),[b'',OK[:-1],OK][offer])
                    print('Replayed',cmd,'trailers',trace,'extra',over,'reply',offer,result,flush=True)
if __name__=='__main__': main()
