"""Rebuild a changed Upgrade selector and require both proof and wire evidence."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from socket import create_server
from tests.interop import port_lock
from verification.switch_path import INSPECT, extract
from tests.streaming.upgrade_checks import ADDR, scripted, SWITCH, NOM, fields, MATCH, OTHER

CS=ROOT/'src/csharp'
DLL=Path('bin/Release/net11.0/Direct.dll')

def proof(work,assembly,changed):
    subprocess.run(['python',str(ROOT/'tools/cil.py'),str(assembly)],cwd=work,check=True)
    cwd=work/'lean'
    env=dict(os.environ,LEAN_PATH=str(cwd))
    subprocess.run(['lean','-o','UpgradeBytes.olean','UpgradeBytes.lean'],cwd=cwd,env=env,check=True)
    if not changed:
        subprocess.run(['lean','-o','UpgradeIL.olean','UpgradeIL.lean'],cwd=cwd,env=env,check=True)
        return
    failure=subprocess.run(['lean','-o','UpgradeIL.olean','UpgradeIL.lean'],cwd=cwd,env=env,text=True,capture_output=True)
    missing=[name for name in ('transition','singleIff')
             if not any('UpgradeIL.'+name in line and 'sorryAx' in line
                        for line in failure.stdout.splitlines())]
    if failure.returncode!=1 or missing:
        raise RuntimeError(failure.stdout[:1200])

def public_client(work):
    # Read both the table and caller from the library copied next to the
    # consumer. The standalone executable has distinct metadata tokens.
    assembly = ROOT / "tests/library/csharp/bin/Release/net11.0/Http11.dll"
    table = json.loads(subprocess.check_output(["dotnet", INSPECT, "upgrade-table", assembly]))
    path = work / "lean"
    with (path / "UpgradeBytes.lean").open("w") as out:
        print("namespace UpgradeBytes", file=out)
        for field in ("code", "token"):
            print(f"def {field} : List Nat := {list(bytes.fromhex(table[field]))}", file=out)
        print(f"def cells : List Nat := {table['cells']}\nend UpgradeBytes", file=out)
    extract(assembly, path / "SwitchBytes.lean")
    for name in ("UpgradeBytes", "UpgradeIL", "SwitchBytes", "SwitchIL", "Handoff", "SwitchBoundary"):
        if name in ("Handoff", "SwitchBoundary"):
            shutil.copy(ROOT / "lean" / (name + ".lean"), path)
        output = subprocess.check_output(["lean", "-o", name + ".olean", name + ".lean"],
                                         cwd=path, env=dict(os.environ, LEAN_PATH=str(path)), text=True)
        if "sorryAx" in output:
            raise RuntimeError(output)
        print(output, end="")
    print("Checked the public Http11.dll selector and Upgrade branch.")


def main():
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as d:
        work=Path(d)
        lean=work/'lean'
        lean.mkdir()
        for name in ('Policy','Selector','Upgrade','UpgradeIL'):
            shutil.copy(ROOT/'lean'/(name+'.lean'),lean)
            if name!='UpgradeIL':
                subprocess.run(['lean','-o',name+'.olean',name+'.lean'],cwd=lean,
                               env=dict(os.environ,LEAN_PATH=str(lean)),check=True)
        proof(work,CS/DLL,False)
        shutil.copy(ROOT/'lean/SwitchIL.lean',lean)
        def branch(project,changed):
            extract(project/DLL,lean/'SwitchBytes.lean')
            env=dict(os.environ,LEAN_PATH=str(lean))
            subprocess.run(['lean','-o','SwitchBytes.olean','SwitchBytes.lean'],cwd=lean,env=env,check=True)
            run=subprocess.run(['lean','SwitchIL.lean'],cwd=lean,env=env,capture_output=True,text=True)
            if changed:
                if run.returncode!=1 or not any('SwitchIL.shape' in line and 'sorryAx' in line
                                                for line in run.stdout.splitlines()):
                    raise RuntimeError(run.stdout[:1200]+run.stderr[:240])
                print('Lean rejected the substituted call in AcceptSwitch.MoveNext')
            else:
                print(run.stdout,end='')
                run.check_returncode()
        branch(CS,False)
        for f in [ROOT/'global.json',CS/'Direct.csproj',*CS.glob('*.cs')]:
            shutil.copy(f,work)
        table=work/'UpgradeTable.g.cs'
        source=table.read_text()
        assert source.count('2, 1, 3, 3,')==1
        table.write_text(source.replace('2, 1, 3, 3,','2, 1, 3, 1,'))
        def build():
            subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
        def wire(project,duplicate,mixed):
            with port_lock(18094),create_server((ADDR[0],18094)) as listener:
                listener.settimeout(8)
                for tail,ok in [(b'',True),(MATCH,duplicate),(OTHER,mixed)]:
                    scripted(listener,['dotnet',str(project/DLL)],'upgrade',
                             SWITCH+NOM+fields(MATCH,tail),ok)
        build()
        proof(work,work/DLL,True)
        wire(CS,False,False)
        wire(work,True,False)
        print('Lean rejected the duplicate-selection cell. The changed client accepted a second matching layer.')
        table.write_text(source)
        caller=work/'SwitchReader.cs'
        code=caller.read_text()
        assert code.count('negotiation.Selected')==1
        caller.write_text(code.replace('negotiation.Selected','negotiation.Offered'))
        build()
        def snapshot(project):
            return subprocess.check_output(['dotnet',str(project/DLL),'upgrade-cil'])
        assert snapshot(work)==snapshot(CS)
        branch(work,True)
        wire(work,True,True)
        print('Identical lookup snapshots. The changed caller accepted duplicate and unoffered layers.')

        public_client(work)

if __name__=='__main__': main()
