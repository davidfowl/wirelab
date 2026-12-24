"""Rebuild a changed IPvFuture recognizer and require both proof and wire evidence."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.interop import server
from tests.server.literal_checks import exchange

CS=ROOT/'direct/csharp'
DLL=Path('bin/Release/net11.0/Direct.dll')

def wire(project,changed):
    with server(['dotnet',str(project/DLL),'serve'],18094):
        for absolute in (True,False):
            exchange(18094,b'[v1.%41]',absolute,200 if changed else 400)
            exchange(18094,b'[v1.a%41]',absolute,400)
            exchange(18094,b'[v1.:]',absolute,200)
            exchange(18094,b'[v1.A]',absolute,200)

def proof(work,assembly,changed):
    subprocess.run(['python',str(ROOT/'tools/cil.py'),str(assembly)],cwd=work,check=True)
    cwd=work/'lean'
    env=dict(os.environ,LEAN_PATH=str(cwd))
    subprocess.run(['lean','-o','LiteralBytes.olean','LiteralBytes.lean'],cwd=cwd,env=env,check=True)
    if not changed:
        subprocess.run(['lean','LiteralIL.lean'],cwd=cwd,env=env,check=True)
        return
    failure=subprocess.run(['lean','LiteralIL.lean'],cwd=cwd,env=env,text=True,capture_output=True)
    missing=[name for name in ('observed','accepts')
             if not any('LiteralIL.'+name in line and 'sorryAx' in line
                        for line in failure.stdout.splitlines())]
    if failure.returncode!=1 or missing:
        raise RuntimeError(failure.stdout[:1200])

def main():
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as d:
        work=Path(d)
        lean=work/'lean'
        lean.mkdir()
        for name in ('Policy','Selector','Literal','EmitLiteral','LiteralIL'):
            shutil.copy(ROOT/'lean'/(name+'.lean'),lean)
            if name!='LiteralIL':
                subprocess.run(['lean','-o',name+'.olean',name+'.lean'],cwd=lean,
                               env=dict(os.environ,LEAN_PATH=str(lean)),check=True)
        proof(work,CS/DLL,False)
        wire(CS,False)
        for f in [ROOT/'global.json',CS/'Direct.csproj',*CS.glob('*.cs')]:
            shutil.copy(f,work)
        table=work/'LiteralTable.g.cs'
        source=table.read_text()
        start=source.index('Cells = {')+len('Cells = {')
        end=source.index('};',start)
        values=list(map(int,source[start:end].split(',')))
        # The first address character is in state 3. Allow '%' only in this row.
        slot=3*128+ord('%')
        assert len(values)==768 and values[slot]==5
        values[slot]=4
        table.write_text(source[:start]+','.join(map(str,values))+source[end:])
        subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
        proof(work,work/DLL,True)
        wire(work,True)
        print('Lean rejected the changed C# cell. Host and absolute-form accepted a leading percent only in the changed build.')

if __name__=='__main__': main()
