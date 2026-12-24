"""Run temporary builds with the RFC 850 reference clock fixed at 2026-03-01 12:34:56 UTC."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.interop import server
from tests.server.validator_checks import exchange, lines, IUS, IMS

def change(p,before,after):
    src=p.read_text()
    assert src.count(before)==1,(p,before)
    p.write_text(src.replace(before,after))

def check(cmd,port,mutant=False):
    with server(cmd,port):
        # The weekday is different in the two candidate centuries.
        for sec in (55,56,57):
            future=f'Sunday, 01-Mar-76 12:34:{sec} GMT'.encode()
            past=f'Monday, 01-Mar-76 12:34:{sec} GMT'.encode()
            is_future=sec<56 if mutant else sec<=56
            exchange(port,lines(IMS,[future]),304 if is_future else 200)
            exchange(port,lines(IUS,[past]),200 if is_future else 412)
    print(port,'strict comparison mutant failed at equality' if mutant else 'selected 2076 at -1 and 0, then 1976 at +1 second')

def run(mode):
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as temp:
        out=Path(temp)
        cs=out/'csharp'
        cs.mkdir()
        shutil.copy(ROOT/'global.json',out)
        for src in [*(ROOT/'direct/csharp').glob('*.cs'),ROOT/'direct/csharp/Direct.csproj']:
            shutil.copy(src,cs)
        change(cs/'HttpDates.cs','DateTime.UtcNow','new DateTime(2026,3,1,12,34,56,DateTimeKind.Utc)')
        dll=cs/'bin/Release/net11.0/Direct.dll'
        cmd=['dotnet',str(dll),'serve']
        def build():
            subprocess.run(['dotnet','build','-c','Release'],cwd=cs,check=True)
            return [subprocess.check_output(['dotnet',str(dll),name]) for name in ('dategate-cil','condition-cil')]
        def read_code(path):
            return bytes.fromhex(subprocess.check_output(['dotnet',str(path),'century-cil'],text=True))
        env=dict(os.environ,LEAN_PATH=str(out))
        def compile_module(name):
            subprocess.run(['lean','-o',name+'.olean',name+'.lean'],cwd=out,env=env,check=True)
        def prove(mutant=False):
            code=read_code(dll)
            live=read_code(ROOT/'direct/csharp/bin/Release/net11.0/Direct.dll')
            if not mutant:
                assert code==live
            else:
                assert live[3]==49 and code==live[:3]+bytes([50])+live[4:]
            (out/'CenturyBytes.lean').write_text(f'def CenturyBytes.code : List Nat := {list(code)}\n')
            compile_module('CenturyBytes')
            r=subprocess.run(['lean','CenturyIL.lean'],cwd=out,env=env,text=True,capture_output=True)
            if mutant:
                assert r.returncode and 'unsolved goals' in r.stdout and 'sorryAx' in r.stdout, r
                print('Lean rejected blt.s replacing ble.s at the 50-year anniversary')
            else:
                assert r.returncode==0 and 'CenturyIL.exact' in r.stdout and 'sorryAx' not in r.stdout, r
                print(r.stdout.strip())
        for name in ('Conditions','DateGate','CenturyIL'):
            shutil.copy(ROOT/'lean'/(name+'.lean'),out)
        compile_module('Conditions')
        compile_module('DateGate')
        good=build()
        prove()
        check(cmd,18094)
        change(cs/'HttpDates.cs','suffix<=today?50:49','suffix<today?50:49')
        assert build()==good
        prove(True)
        check(cmd,18094,True)
        blood=out/'blood'
        blood.mkdir()
        for src in (ROOT/'direct/blood').glob('[!.]*.blood'):
            shutil.copy(src,blood)
        path=blood/'http_date.blood'
        src=path.read_text()
        a=src.index('        let dt = std.time.utc')
        b=src.index('        let limit =',a)
        path.write_text(src[:a]+'        let today = date_suffix(3, 1, 12, 34, 56)\n'+src[b:])
        change(path,'dt.date.year.to_u64()', '2026')
        subprocess.run(['blood','build','-o','wire'],cwd=blood,check=True)
        check([str(blood/'wire'),'serve'],18095)
        if mode=='compat':
            shutil.copytree(ROOT/'rattle/src',out/'src')
            change(out/'src/http_date.rs','SystemTime::now().duration_since(UNIX_EPOCH).ok()?.as_secs()','1772368496')
            subprocess.run(['rustc','--edition=2024','-A','unused_imports','-A','dead_code','src/main.rs','-o','compat'],cwd=out,check=True)
            check([str(out/'compat')],18092)
        else:
            print('Frozen-clock Rattle build is a separate compatibility experiment')

if __name__=='__main__':
    run(sys.argv[1] if len(sys.argv)>1 else 'native')
