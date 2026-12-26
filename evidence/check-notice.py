"""Change the last informational status into a final callback, then check the trace."""
from pathlib import Path
from socket import create_server
import os,shutil,subprocess,sys,tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from verification import dispatch_path,notice_path,ordinary_path,close_path
from tests.client.notice_checks import ADDR,threshold

CS=ROOT/'src/csharp'
DLL=Path('bin/Release/net11.0/Direct.dll')

def build(work):
    lean=work/'lean'
    lean.mkdir()
    for source in [ROOT/'global.json',CS/'Direct.csproj',*CS.glob('*.cs')]: shutil.copy(source,work)
    path=work/'FixtureExchange.cs'
    source=path.read_text()
    assert source.count('if (status < 200) continue;')==1
    path.write_text(source.replace('if (status < 200) continue;','if (status < 199) continue;'))
    subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
    env=dict(os.environ,LEAN_PATH=str(lean))
    for name in ('LocalIL','Outstanding','DispatchIL','OrdinaryIL','CloseIL','NoticeIL'):
        shutil.copy(ROOT/'lean'/(name+'.lean'),lean)
    for project in [CS,work]:
        for module,name in [(dispatch_path,'DispatchBytes'),(ordinary_path,'OrdinaryBytes'),(notice_path,'NoticeBytes'),(close_path,'CloseBytes')]:
            module.extract(project/DLL,lean/(name+'.lean'))
        for mod in ('LocalIL','Outstanding','DispatchBytes','DispatchIL','OrdinaryBytes','OrdinaryIL','CloseBytes','CloseIL','NoticeBytes'):
            subprocess.run(['lean','-o',mod+'.olean',mod+'.lean'],cwd=lean,env=env,check=True)
        run=subprocess.run(['lean','NoticeIL.lean'],cwd=lean,env=env,capture_output=True,text=True)
        if project==CS:
            print(run.stdout,end='')
            run.check_returncode()
            continue
        for lemma in ('limit','prefixRule'):
            if run.returncode!=1 or not any('NoticeIL.'+lemma in l and 'sorryAx' in l for l in run.stdout.splitlines()):
                raise ValueError(run.stdout[:950]+run.stderr[:300])
        text=(lean/'NoticeIL.lean').read_text().split('theorem prefixRule')[0]
        text=text.replace('theorem limit : threshold = 200 := by rfl','')
        (lean/'Changed.lean').write_text(text+'''
theorem early : follow .headOnly 0 false [(199,false),(200,false)] =
    some (199,true,false) := by rfl
#print axioms early
end NoticeIL
''')
        subprocess.run(['lean','Changed.lean'],cwd=lean,env=env,check=True)
        print('Lean rejected the changed threshold and proved early final selection at 199')

def exercise(work):
    with create_server(ADDR) as listener:
        listener.settimeout(8)
        for project in (CS,work): threshold(listener,['dotnet',str(project/DLL)],project==work)
    print('The changed client reported success with 199 and a five-byte HTTP/ payload. The original returned 200 and 204.')

if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
        build(Path(tmp))
        exercise(Path(tmp))
