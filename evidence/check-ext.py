"""Rebuild with a dangling quote permitted at the end of a chunk-size line."""
from pathlib import Path
import os,shutil,subprocess,sys,tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.framing.extension_checks import check,GRAMMAR
from tests.direct_checks import server,CS,BLOOD
from tests.interop import RATTLE

def change(file,packed=False):
    src=file.read_text()
    old='9, 7, 7, 7, 7, 0, 8, 7, 9, 9'
    new='9, 7, 7, 7, 7, 0, 8, 7, 0, 9'
    if packed: old,new=(s.replace(', ','') for s in (old,new))
    assert src.count(old)==1
    file.write_text(src.replace(old,new))

def verify(work,compat):
    cs=ROOT/'direct/csharp'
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
    for src in (ROOT/'direct/blood').glob('[!.]*.blood'): shutil.copy(src,blood)
    change(blood/'extension_table.blood',True)
    subprocess.run(['blood','build','-o','changed'],cwd=blood,check=True)
    pairs=[(18094,CS,['dotnet',str(work/dll),'serve']),(18095,BLOOD,[str(blood/'changed'),'serve'])]
    if compat:
        shutil.copytree(ROOT/'rattle/src',work/'src')
        change(work/'src/extension_table.rs')
        subprocess.run(['rustc','--edition=2024','-A','dead_code','src/main.rs','-o','changed'],cwd=work,check=True)
        pairs.append((18092,[RATTLE],[str(work/'changed')]))
    ext=b';x="open'
    assert not GRAMMAR.fullmatch(ext)
    for port,original,changed in pairs:
        for cmd in [original,changed]:
            with server(cmd,port):
                for last in (False,True):
                    check(port,ext,last,cmd==changed)
                    check(port,ext+b'"',last,True)
        print(port,'only the changed reader accepted the unfinished quote on data and zero chunks')

with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
    verify(Path(tmp),sys.argv[1:]==['compat'])
