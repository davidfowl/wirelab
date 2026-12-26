"""Build two independent mutations, checking Lean rejection and changed wire behavior."""
from pathlib import Path
from socket import create_server
import os,sys,tempfile,shutil,subprocess
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from verification import ordinary_path,switch_path
from tests.client.switch_intent import ADDR,ordinary,handoff

CS=ROOT/'src/csharp'
DLL=Path('bin/Release/net11.0/Direct.dll')

def main():
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
        work=Path(tmp)
        lean=work/'lean'
        lean.mkdir()
        for f in [ROOT/'global.json',CS/'Direct.csproj',*CS.glob('*.cs')]:
            shutil.copy(f,work)
        env=dict(os.environ,LEAN_PATH=str(lean))
        def compile_lean(name):
            subprocess.run(['lean','-o',name+'.olean',name+'.lean'],cwd=lean,env=env,check=True)
        subprocess.run(['python',str(ROOT/'tools/cil.py'),str(CS/DLL)],cwd=work,check=True)
        for name in ('LocalIL','Policy','Selector','Upgrade','UpgradeBytes','UpgradeIL','SwitchIL','OrdinaryIL'):
            if name!='UpgradeBytes': shutil.copy(ROOT/'lean'/(name+'.lean'),lean)
            if name not in ('SwitchIL','OrdinaryIL'): compile_lean(name)

        def check(name,extract,lemma,project):
            extract(project/DLL,lean/(name+'Bytes.lean'))
            compile_lean(name+'Bytes')
            p=subprocess.run(['lean',name+'IL.lean'],cwd=lean,env=env,text=True,capture_output=True)
            if project==CS:
                p.check_returncode()
                print(p.stdout,end='')
            elif p.returncode!=1 or not any(name+'IL.'+lemma in line and 'sorryAx' in line for line in p.stdout.splitlines()):
                raise ValueError(p.stdout[:900]+p.stderr[:300])
            else: print('Lean rejected the changed build at',name+'IL.'+lemma)

        for name,extract,lemma,file,probe in [
            ('Switch',switch_path.extract,'shape','SwitchReader.cs',handoff),
            ('Ordinary',ordinary_path.extract,'refusal','Response.cs',ordinary)]:
            check(name,extract,lemma,CS)
            path=work/file
            original=path.read_text()
            if probe==handoff:
                changed=original.replace('&& status == 101','&& status >= 101')
                assert changed.count('&& status >= 101')==2
            else:
                changed=original.replace('if (status == 101)','if (status == 102)')
                assert changed.count('if (status == 102)')==1
            path.write_text(changed)
            subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
            check(name,extract,lemma,work)
            with create_server(ADDR) as listener:
                listener.settimeout(8)
                for project in (CS,work):
                    probe(listener,['dotnet',str(project/DLL)],project==work)
            path.write_text(original)
            if probe==handoff: print('Only the changed handoff accepted an advertisement on 200')
            else: print('Only the changed ordinary reader skipped an unsolicited 101 and published the two later replies')

if __name__=='__main__': main()
