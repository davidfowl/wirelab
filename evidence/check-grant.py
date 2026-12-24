"""Demonstrate how a correct Continue table can still release an unwanted body."""
from pathlib import Path
from socket import create_server
import os,shutil,subprocess,sys,tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from verification.budget_path import extract
from tests.client.grant_checks import ADDR,exchange

CS=ROOT/'src/csharp'
DLL=Path('bin/Release/net11.0/Direct.dll')

def change(file,original,replacement):
    s=file.read_text()
    assert s.count(original)==1
    file.write_text(s.replace(original,replacement))

def build(work,mode):
    for src in [ROOT/'global.json',CS/'Direct.csproj',*CS.glob('*.cs')]:
        shutil.copy(src,work)
    change(work/'Gate.g.cs','MaximumInterim = 16;','MaximumInterim = 17;')
    subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
    def gate(project):
        return subprocess.check_output(['dotnet',str(project/DLL),'gate-cil'])
    assert gate(CS)==gate(work)
    lean=work/'lean'
    lean.mkdir()
    env=dict(os.environ,LEAN_PATH=str(lean))
    for mod in ('BudgetGateIL','Expect','GateIL','Selector','Policy'):
        shutil.copy(ROOT/'lean'/(mod+'.lean'),lean)
    def compile_lean(mod):
        subprocess.run(['lean','-o',mod+'.olean',mod+'.lean'],cwd=lean,env=env,check=True)
    subprocess.run(['python',str(ROOT/'tools/cil.py'),str(CS/DLL)],cwd=work,check=True)
    for mod in ('Policy','Selector','Expect','GateBytes','GateIL'): compile_lean(mod)
    extract(CS/DLL,lean/'BudgetGateBytes.lean')
    compile_lean('BudgetGateBytes')
    compile_lean('BudgetGateIL')
    extract(work/DLL,lean/'BudgetGateBytes.lean')
    compile_lean('BudgetGateBytes')
    p=subprocess.run(['lean','BudgetGateIL.lean'],cwd=lean,env=env,text=True,capture_output=True)
    for lemma in ('quota','late'):
        if p.returncode!=1 or not any('BudgetGateIL.'+lemma in l and 'sorryAx' in l for l in p.stdout.splitlines()):
            raise ValueError(p.stdout[:1100]+p.stderr[:300])
    text=(lean/'BudgetGateIL.lean').read_text().split('theorem quota')[0]
    (lean/'WrongBound.lean').write_text(text+'''
theorem wrong : execute false 100 16 = some 1 := by rfl
#print axioms wrong
end BudgetGateIL
''')
    compile_lean('WrongBound')
    print('Identical lookup tables. Lean rejected a quota of 17 at the Step call.')
    blood=work/'blood'
    blood.mkdir()
    for f in (ROOT/'src/blood').glob('[!.]*.blood'): shutil.copy(f,blood)
    change(blood/'gate.blood','upload_limit() -> u64 { 16 }', 'upload_limit() -> u64 { 17 }')
    subprocess.run(['blood','build','-o','changed'],cwd=blood,check=True)
    if mode=='compat':
        shutil.copytree(ROOT/'src/rattle/src',work/'src')
        change(work/'src/gate.rs','MAX_INTERIM: usize = 16;','MAX_INTERIM: usize = 17;')
        subprocess.run(['rustc','--edition=2024','-A','dead_code','src/main.rs','-o','changed'],cwd=work,check=True)

def exercise(work,mode):
    pairs=[('C#',['dotnet',str(CS/DLL)],['dotnet',str(work/DLL)]),
           ('Blood',[str(ROOT/'src/blood/wire')],[str(work/'blood/changed')])]
    if mode=='compat': pairs.append(('Rust compatibility',[str(ROOT/'src/rattle/compat')],[str(work/'changed')]))
    with create_server(ADDR) as listener:
        listener.settimeout(7)
        for label,original,changed in pairs:
            for trace in (False,True):
                exchange(listener,original,16,trace=trace,split=True)
                exchange(listener,changed,16,trace=trace,old=True,split=True)
            print(label,'only the changed build sent six payload bytes on reply 17 on both upload paths')

if __name__=='__main__':
    mode=sys.argv[1] if len(sys.argv)>1 else 'native'
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
        build(Path(tmp),mode)
        exercise(Path(tmp),mode)
