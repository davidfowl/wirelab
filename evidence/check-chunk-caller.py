"""Change the end-of-line call without changing either generated table."""
from pathlib import Path
import os,shutil,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from verification.ext_path import extract

cs=root/'src/csharp'
dll=Path('bin/Release/net11.0/Direct.dll')
with tempfile.TemporaryDirectory(dir=root.parent/'scratch') as d:
    work=Path(d)
    for src in [root/'global.json',cs/'Direct.csproj',*cs.glob('*.cs')]: shutil.copy(src,work)
    server=work/'Server.cs'
    original=server.read_text()
    assert original.count('ExtensionTable.Step(state, 8)')==1
    server.write_text(original.replace('ExtensionTable.Step(state, 8)','ExtensionTable.Step(state, 1)'))
    subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
    lean=work/'lean'
    lean.mkdir()
    env=dict(os.environ,LEAN_PATH=str(lean))
    def build(m):
        subprocess.run(['lean','-o',m+'.olean',m+'.lean'],cwd=lean,env=env,check=True)
    for m in ['Policy','Selector','ChunkExt','ChunkPrefix','ChunkExtIL','ChunkCaller']:
        shutil.copy(root/'lean'/(m+'.lean'),lean)
    for cmd in ('extension-cil','extclass-cil'):
        def dump(p): return subprocess.check_output(['dotnet',str(p/dll),cmd])
        assert dump(cs)==dump(work)
    subprocess.run(['python',str(root/'tools/cil.py'),str(cs/dll)],cwd=work,check=True)
    extract(cs/dll,lean/'ChunkBytes.lean')
    for m in ['Policy','Selector','ChunkExt','ChunkPrefix','ExtClassBytes','ExtensionBytes','ChunkExtIL','ChunkBytes','ChunkCaller']:
        build(m)
    extract(work/dll,lean/'ChunkBytes.lean')
    build('ChunkBytes')
    p=subprocess.run(['lean','ChunkCaller.lean'],env=env,cwd=lean,text=True,capture_output=True)
    for clause in ['endSymbol','exactCaller']:
        assert p.returncode==1 and any('ChunkCaller.'+clause in l and 'sorryAx' in l for l in p.stdout.splitlines()),p.stdout+p.stderr
    src=(lean/'ChunkCaller.lean').read_text().split('theorem exactCaller')[0]
    src=src.replace('column = 8 := by rfl','column = 1 := by rfl')
    (lean/'Changed.lean').write_text(src+'''
theorem changed : accepts [] = false := by rfl
#print axioms changed
end ChunkCaller
''')
    build('Changed')
    print('Both lookup exports identical. Lean rejected the call and checked rejection of an empty extension suffix.')
