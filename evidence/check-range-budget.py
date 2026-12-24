"""Check range resource decisions with isolated changes in our local .NET origin."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.interop import server
from tests.server.range_checks import observe, R, CR

CS=ROOT/'direct/csharp'
DLL=Path('bin/Release/net11.0/Direct.dll')

def wire(project,changed):
    with server(['dotnet',str(project/DLL),'serve'],18094):
        for n in (15,16,17,18):
            partial=n<=(17 if changed=='quota' else 16)
            observe(18094,R+b','.join([b'0-0']*n)+CR,206 if partial else 200,(0,0))
        for value in [b'3',b'9'*4000]:
            observe(18094,R+value+b'-'+CR,206 if changed=='clip' else 416,(2,2))
        observe(18094,R+b'2-'+CR,206,(2,2))

def run():
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
        work=Path(tmp)
        env=dict(os.environ,LEAN_PATH=str(work))
        for m in ('ByteRanges','RangeBudget'):
            shutil.copy(ROOT/'lean'/(m+'.lean'),work)
            subprocess.run(['lean','-o',m+'.olean',m+'.lean'],cwd=work,env=env,check=True)
        for f in [ROOT/'global.json',CS/'Direct.csproj',*CS.glob('*.cs')]:
            shutil.copy(f,work)
        wire(CS,None)
        for name,original,changed,premise,mutation,lemma in [
            ('quota','++count>16','++count>17','scan 16 16','scan 17 16','overLimit'),
            ('clip','Math.Min(n,10L','Math.Min(n-1,10L','min n (10 * min n acc','min (n-1) (10 * min n acc','intermediate')]:
            lean=(work/'RangeBudget.lean').read_text()
            assert lean.count(premise)==1
            (work/'Changed.lean').write_text(lean.replace(premise,mutation))
            bad=subprocess.run(['lean','Changed.lean'],cwd=work,env=env,text=True,capture_output=True)
            assert bad.returncode and any('RangeBudget.'+lemma in line and 'sorryAx' in line for line in bad.stdout.splitlines()),bad
            code=(CS/'Ranges.cs').read_text()
            assert code.count(original)==1
            (work/'Ranges.cs').write_text(code.replace(original,changed))
            subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
            wire(work,name)
            print('Lean rejected',name,'mutation and live .NET decision changed as expected')

if __name__=='__main__': run()
