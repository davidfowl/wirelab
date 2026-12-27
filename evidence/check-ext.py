"""Rebuild with a dangling quote permitted at the end of a chunk-size line.

Lean must reject the changed C# table, and only the changed clients may
accept the unfinished quote. The servers refuse every extension, so they
cannot show the difference. Both Rattle builds use rustc, not the native
toolchain, so that one table cell is all that differs."""
from pathlib import Path
import os,shutil,socket,subprocess,sys,tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.framing.extension_checks import client,GRAMMAR
from tests.client.responses import ADDR

def change(file,packed=False):
    src=file.read_text()
    old='9, 7, 7, 7, 7, 0, 8, 7, 9, 9'
    new='9, 7, 7, 7, 7, 0, 8, 7, 0, 9'
    if packed: old,new=(s.replace(', ','') for s in (old,new))
    assert src.count(old)==1
    file.write_text(src.replace(old,new))

def verify(work):
    cs=ROOT/'src/csharp'
    dll=Path('bin/Release/net11.0/Direct.dll')
    for src in [ROOT/'global.json',cs/'Direct.csproj',*cs.glob('*.cs')]: shutil.copy(src,work)
    change(work/'ExtensionTable.g.cs')
    subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
    lean=work/'lean'
    lean.mkdir()
    env=dict(os.environ,LEAN_PATH=str(lean))
    for m in ['Policy','Selector','ChunkExt','ChunkExtIL']: shutil.copy(ROOT/'lean'/(m+'.lean'),lean)
    def build(name):
        subprocess.run(['lean','-o',name+'.olean',name+'.lean'],cwd=lean,env=env,check=True)
    for m in ['Policy','Selector','ChunkExt']: build(m)
    for project in [cs,work]:
        subprocess.run(['python',str(ROOT/'tools/cil.py'),str(project/dll)],cwd=work,check=True)
        for m in ['ExtClassBytes','ExtensionBytes']: build(m)
        if project==cs: build('ChunkExtIL')
        else:
            p=subprocess.run(['lean','ChunkExtIL.lean'],env=env,cwd=lean,text=True,capture_output=True)
            for name in ['observedStates','grammarIff']:
                assert p.returncode==1 and any('ChunkExtIL.'+name in l and 'sorryAx' in l for l in p.stdout.splitlines()),p.stdout+p.stderr
            src=(lean/'ChunkExtIL.lean').read_text()
            (lean/'Wrong.lean').write_text(src.split('theorem observedClasses')[0]+src[src.index('def symbol'):src.index('theorem byte')]+'''
theorem wrong : move 7 8 = some 0 := by rfl
#print axioms wrong
end ChunkExtIL
''')
            build('Wrong')
            print('Lean rejected end of line in state 7 and checked the changed compiled decision.')
    blood=work/'blood'
    blood.mkdir()
    for src in (ROOT/'src/blood').glob('[!.]*.blood'): shutil.copy(src,blood)
    change(blood/'extension_table.blood',True)
    subprocess.run(['blood','build','-o','changed'],cwd=blood,check=True)
    shutil.copytree(ROOT/'src/rattle/src',work/'src')
    rust=lambda out: subprocess.run(['rustc','--edition=2024','-A','dead_code','src/main.rs','-o',out],cwd=work,check=True)
    rust('ordinary')
    change(work/'src/extension_table.rs')
    rust('changed')
    pairs=[('C#',['dotnet',str(cs/dll)],['dotnet',str(work/dll)]),
           ('Blood',[str(ROOT/'src/blood/wire')],[str(blood/'changed')]),
           ('Rattle',[str(work/'ordinary')],[str(work/'changed')])]
    ext=b';x="open'
    assert not GRAMMAR.fullmatch(ext) and GRAMMAR.fullmatch(ext+b'"')
    with socket.create_server(ADDR) as listener:
        listener.settimeout(6)
        for name,original,changed in pairs:
            for cmd in [original,changed]:
                for last in (False,True):
                    client(listener,cmd,ext,last,cmd==changed)
                    client(listener,cmd,ext+b'"',last,True)
            print(name,'only the changed client accepted the unfinished quote on data and zero chunks')

with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
    verify(Path(tmp))
