"""Negative controls for oldest-request selection and the HEAD comparison."""
from pathlib import Path
from socket import create_server
import os,select,shutil,subprocess,sys,tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from verification.dispatch_path import extract
from tests.client.dispatch_checks import ADDR,distinction,metadata,FIVE,HINT,EMPTY
from tests.client.client_pipeline import process,peer,result
from tests.client.responses import request
from verification import ordinary_path,reader_path
from verification.reset_extract import cil
from tests.reset_checks import once,ONE

CS=ROOT/'src/csharp'
DLL=Path('bin/Release/net11.0/Direct.dll')

def change(path,before,after):
    code=path.read_text()
    assert code.count(before)==1
    path.write_text(code.replace(before,after))

def certify(work):
    lean=work/'lean'
    lean.mkdir()
    env=dict(os.environ,LEAN_PATH=str(lean))
    def compile_lean(name):
        subprocess.run(['lean','-o',name+'.olean',name+'.lean'],cwd=lean,env=env,check=True)
    for name in ('LocalIL','DispatchIL','Outstanding','ReaderIL','Policy','Selector','OrdinaryIL'):
        shutil.copy(ROOT/'lean'/(name+'.lean'),lean)
    compile_lean('Outstanding')
    compile_lean('LocalIL')
    def proof(dll,changed=None):
        extract(dll,lean/'DispatchBytes.lean')
        compile_lean('DispatchBytes')
        p=subprocess.run(['lean','DispatchIL.lean'],cwd=lean,env=env,capture_output=True,text=True)
        if changed is None:
            print(p.stdout,end='')
            p.check_returncode()
            return
        for lemma in (changed,'association'):
            if p.returncode!=1 or not any('DispatchIL.'+lemma in l and 'sorryAx' in l for l in p.stdout.splitlines()):
                raise ValueError(p.stdout[:1000]+p.stderr[:250])
        # Ask Lean to compute the actual erroneous flag on this exact input.
        first=(lean/'DispatchIL.lean').read_text().split('theorem sender')[0]
        (lean/'Counterexample.lean').write_text(first+'''
theorem wrong : incoming [.headOnly,.get] 0 2 = some false := by rfl
#print axioms wrong
end DispatchIL
''')
        subprocess.run(['lean','Counterexample.lean'],cwd=lean,env=env,check=True)
        print('Lean rejected',changed,'and association, and computed GET framing for the first HEAD')

    def reader(dll,changed):
        extract(dll,lean/'DispatchBytes.lean')
        ordinary_path.extract(dll,lean/'OrdinaryBytes.lean')
        reader_path.extract(dll,lean/'ReaderBytes.lean')
        subprocess.run(['python',str(ROOT/'tools/cil.py'),str(dll)],cwd=work,check=True)
        for mod in ('Policy','Selector','Observed','DispatchBytes','DispatchIL',
                    'OrdinaryBytes','OrdinaryIL','ReaderBytes'): compile_lean(mod)
        p=subprocess.run(['lean','ReaderIL.lean'],cwd=lean,env=env,capture_output=True,text=True)
        if not changed:
            print(p.stdout,end='')
            p.check_returncode()
            return
        reset=changed=='reset'
        constant='noContentCode' if reset else 'comparison'
        for lemma in (constant,'correlated'):
            if p.returncode!=1 or not any('ReaderIL.'+lemma in l and 'sorryAx' in l for l in p.stdout.splitlines()):
                raise ValueError(p.stdout[:1000]+p.stderr[:250])
        # Check the semantics of the actual altered program without assuming
        # the very equality we expect Lean to reject.
        text=(lean/'ReaderIL.lean').read_text().split('theorem unsolicited')[0]
        text='\n'.join(line for line in text.splitlines() if not line.startswith('theorem '+constant+' :'))
        claims="""
theorem wrong : reader false 205 .absent true = some (Selector.mode .empty) := by rfl
theorem premature : reader false 205 .absent false = some (Selector.mode .empty) := by rfl
theorem skipped : reader false 205 .chunked false = some (Selector.mode .empty) := by rfl
#print axioms premature
#print axioms skipped
""" if reset else """
theorem wrong : reader false 304 .absent true = some (Selector.mode .fixed) := by rfl
"""
        (lean/'WrongReader.lean').write_text(text+claims+'#print axioms wrong\nend ReaderIL\n')
        subprocess.run(['lean','WrongReader.lean'],cwd=lean,env=env,check=True)
        print('Lean rejected',constant,'and computed', 'empty for GET with a 205 in three framing modes' if reset else 'fixed for GET with a 304')
    proof(CS/DLL)
    for label in ('oldest','method'):
        proof(work/label/DLL,label)
    reader(CS/DLL,False)
    reader(work/"status"/DLL,"status")
    reader(work/"reset"/DLL,"reset")
    if cil(CS)!=cil(work/"reset"): raise ValueError("publication gate changed")

def build(work,mode):
    for label,before,after in [('reset','or 204 or 304','or 205 or 304'),
                               ('status','status is < 200 or 204 or 304','status is < 200 or 204 or 305'),
                               ('oldest','wire.Receive(methods[index]','wire.Receive(methods[issued-1]'),
                               ('method','Head(method == "HEAD")','Head(method == "GET")')]:
        project=work/label
        project.mkdir()
        for source in [ROOT/'global.json',CS/'Direct.csproj',*CS.glob('*.cs')]: shutil.copy(source,project)
        file = 'FixtureExchange.cs' if label in ('oldest', 'method') else 'Response.cs'
        change(project/file,before,after)
        subprocess.run(['dotnet','build','-c','Release'],cwd=project,check=True)
    certify(work)
    blood=work/'blood'
    blood.mkdir()
    for f in (ROOT/'src/blood').glob('[!.]*.blood'): shutil.copy(f,blood)
    change(blood/'exchange.blood','mut msg, method == "HEAD", until','mut msg, !live && args[issued-1] == "HEAD", until')
    subprocess.run(['blood','build','-o','changed'],cwd=blood,check=True)
    if mode=='compat':
        shutil.copytree(ROOT/'src/rattle/src',work/'src')
        change(work/'src/client.rs','&start, Some(method.as_str())','&start, Some(methods[issued-1].as_str())')
        subprocess.run(['rustc','--edition=2024','-A','dead_code','src/main.rs','-o','changed'],cwd=work,check=True)

def pause(listener,cmd,verb,status,wrong):
    # Hold back all but the first five bytes of the successor. Require
    # exact output while the client is still waiting for the rest.
    with process(cmd,[verb,'GET']) as p,peer(listener) as (s,r):
        request(r,verb,1)
        request(r,'GET',2)
        header=FIVE if status==200 else FIVE.replace(b'200 OK',b'304 Not Modified')
        s.sendall(HINT+header+EMPTY[:5])
        expected=str(status).encode()+(b' 5\nHTTP/' if wrong else b' 0\n')
        out=b''
        while len(out)<len(expected):
            assert select.select([p.stdout],[],[],5)[0],(cmd,out)
            part=os.read(p.stdout.fileno(),len(expected)-len(out))
            assert part,(cmd,out)
            out+=part
        assert out==expected and p.poll() is None,(cmd,out)
        s.sendall(EMPTY[5:])
        result(p,b'' if wrong else b'204 0\n',1 if wrong else 0)
        return out

def exercise(work,mode):
    with create_server(('127.0.0.1',0)) as listener:
        listener.settimeout(8)
        for body in (ONE,b'\r\nH'):
            once(listener,['dotnet',str(CS/DLL)],body,False)
            once(listener,['dotnet',str(work/'reset'/DLL)],body,True)
        print('Identical publication CIL. Only the changed reader reported 205 0 for two nonempty bodies.')

    pairs=[('C# '+kind,['dotnet',str(CS/DLL)],['dotnet',str(work/kind/DLL)]) for kind in ('oldest','method')]
    pairs.append(('Blood',[str(ROOT/'src/blood/wire')],[str(work/'blood/changed')]))
    if mode=='compat':
        pairs.append(('Rust compatibility',[str(ROOT/'src/rattle/compat')],[str(work/'changed')]))
    with create_server(ADDR) as listener:
        listener.settimeout(8)
        metadata(listener,['dotnet',str(CS/DLL)])
        metadata(listener,['dotnet',str(work/'status'/DLL)],True)
        print('C# 305 comparison published HTTP/ after a 304 before failing')
        for kind in ('oldest','method','status'):
            verb,status=('GET',304) if kind=='status' else ('HEAD',200)
            original=pause(listener,['dotnet',str(CS/DLL)],verb,status,False)
            mutated=pause(listener,['dotnet',str(work/kind/DLL)],verb,status,True)
            print(kind,'output before finishing the successor',original,mutated)
        for label,normal,changed in pairs:
            distinction(listener,normal)
            distinction(listener,changed,True)
            print(label,'only the changed client published HTTP/ as a five-byte body before failing')

if __name__=='__main__':
    mode=sys.argv[1] if len(sys.argv)>1 else 'native'
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
        build(Path(tmp),mode)
        exercise(Path(tmp),mode)
