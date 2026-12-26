"""Demonstrate how a correct Continue table can still release an unwanted body."""
from pathlib import Path
from socket import create_server
import os,shutil,subprocess,sys,tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from verification.close_path import extract
from tests.client.notice_checks import ADDR,upload

CS=ROOT/'src/csharp'
DLL=Path('bin/Release/net11.0/Direct.dll')

def change(file,original,replacement):
    s=file.read_text()
    assert s.count(original)==1
    file.write_text(s.replace(original,replacement))

def build(work,mode):
    for src in [ROOT/'global.json',CS/'Direct.csproj',*CS.glob('*.cs')]:
        shutil.copy(src,work)
    change(work/'Response.cs','status < 200 && negotiation.Closing','status < 200 && negotiation.Nominated')
    subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
    def gate(project):
        return subprocess.check_output(['dotnet',str(project/DLL),'gate-cil'])
    assert gate(CS)==gate(work)
    lean=work/'lean'
    lean.mkdir()
    env=dict(os.environ,LEAN_PATH=str(lean))
    for mod in ('LocalIL','CloseIL','CloseUpload','Expect','GateIL','Selector','Policy'):
        shutil.copy(ROOT/'lean'/(mod+'.lean'),lean)
    def compile_lean(mod):
        subprocess.run(['lean','-o',mod+'.olean',mod+'.lean'],cwd=lean,env=env,check=True)
    subprocess.run(['python',str(ROOT/'tools/cil.py'),str(CS/DLL)],cwd=work,check=True)
    for mod in ('LocalIL','Policy','Selector','Expect','GateBytes','GateIL'): compile_lean(mod)
    extract(CS/DLL,lean/'CloseBytes.lean')
    compile_lean('CloseBytes')
    compile_lean('CloseIL')
    compile_lean('CloseUpload')
    extract(work/DLL,lean/'CloseBytes.lean')
    compile_lean('CloseBytes')
    p=subprocess.run(['lean','CloseIL.lean'],cwd=lean,env=env,text=True,capture_output=True)
    for lemma in ('operand','exactRule','noGrant'):
        if p.returncode!=1 or not any('CloseIL.'+lemma in l and 'sorryAx' in l for l in p.stdout.splitlines()):
            raise ValueError(p.stdout[:1100]+p.stderr[:300])
    text=(lean/'CloseIL.lean').read_text().split('theorem shape')[0]
    text=text.replace('import CloseBytes','import CloseBytes\nimport GateIL')
    (lean/'WrongClose.lean').write_text(text+'''
theorem wrong : refuse 100 true false = some false ∧
    GateIL.execute false .grant = some 1 := by exact ⟨rfl,rfl⟩
#print axioms wrong
end CloseIL
''')
    compile_lean('WrongClose')
    print('Identical gate snapshots. Lean rejected reading Nominated in place of Closing.')
    blood=work/'blood'
    blood.mkdir()
    for f in (ROOT/'src/blood').glob('[!.]*.blood'): shutil.copy(f,blood)
    change(blood/'head.blood','if status < 200 && msg.close { return 0 }','')
    subprocess.run(['blood','build','-o','changed'],cwd=blood,check=True)
    if mode=='compat':
        shutil.copytree(ROOT/'src/rattle/src',work/'src')
        change(work/'src/message.rs','if response_to.is_some() && status < 200 && close { return None; }','')
        subprocess.run(['rustc','--edition=2024','-A','dead_code','src/main.rs','-o','changed'],cwd=work,check=True)

def exercise(work,mode):
    pairs=[('C#',['dotnet',str(CS/DLL)],['dotnet',str(work/DLL)]),
           ('Blood',[str(ROOT/'src/blood/wire')],[str(work/'blood/changed')])]
    if mode=='compat': pairs.append(('Rust compatibility',[str(ROOT/'src/rattle/compat')],[str(work/'changed')]))
    with create_server(ADDR) as listener:
        listener.settimeout(7)
        for label,original,changed in pairs:
            upload(listener,original,100)
            upload(listener,changed,100,True)
            print(label,'only the changed build sent six payload bytes after 100 with close')

if __name__=='__main__':
    mode=sys.argv[1] if len(sys.argv)>1 else 'native'
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
        build(Path(tmp),mode)
        exercise(Path(tmp),mode)
