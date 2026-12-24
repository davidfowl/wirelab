"""Show why the method lookup alone cannot establish serialized Allow."""
import errno
import os
import re
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.direct_checks import server
from tests.server.method_checks import HOST,exchange,READ

PROJECT=ROOT/'src/csharp'
DLL=Path('bin/Release/net11.0/Direct.dll')
WIRE=b'POST /health HTTP/1.1\r\n'+HOST+b'Content-Length: 0\r\n\r\n'

def snapshot(dll):
    return subprocess.check_output(['dotnet',str(dll),'method-cil'])

def check(dll,expected):
    with server(['dotnet',str(dll),'serve'],18094):
        exchange(18094,WIRE,405,expected)

INSPECT=ROOT/'verification/inspect/bin/Release/net11.0/Inspect.dll'

def export(dll,work):
    info=json.loads(subprocess.check_output(['dotnet',str(INSPECT),'allow',str(dll)]))
    if not all(re.fullmatch('[A-Z, ]*',s) for s in info['values']):
        raise ValueError('Unexpected method names')
    (work/'AllowBytes.lean').write_text(
        f"def AllowBytes.code : List Nat := {list(bytes.fromhex(info['code']))}\n"
        f"def AllowBytes.token : List Nat := {list(bytes.fromhex(info['token']))}\n"
        f"def AllowBytes.values : List String := {json.dumps(info['values'])}\n")

def verify(out):
    work=out/'lean'
    work.mkdir()
    for mod in ['Policy','Selector','Methods','MethodsIL','AllowIL']:
        shutil.copy(ROOT/'lean'/f'{mod}.lean',work)
    subprocess.run(['python',str(ROOT/'tools/cil.py'),str(PROJECT/DLL)],cwd=out,check=True)
    env=dict(os.environ,LEAN_PATH=str(work))
    def compile_mod(mod):
        subprocess.run(['lean','-o',mod+'.olean',mod+'.lean'],cwd=work,env=env,check=True)
    export(PROJECT/DLL,work)
    for mod in ['Policy','Selector','Methods','MethodBytes','MethodsIL','AllowBytes','AllowIL']:
        compile_mod(mod)
    export(out/DLL,work)
    compile_mod('AllowBytes')
    bad=subprocess.run(['lean','AllowIL.lean'],cwd=work,env=env,capture_output=True,text=True)
    if bad.returncode==0 or not re.search('AllowIL.refused.*sorryAx',bad.stdout):
        raise AssertionError((bad.stdout,bad.stderr))
    print('Lean refused the altered Allow array even though method decisions were unchanged')

# A live foreign listener must fail setup before a probe or process launch.
with socket.create_server(('127.0.0.1',0)) as busy:
    try:
        with server(['must-never-launch'],busy.getsockname()[1]):
            raise AssertionError('foreign listener accepted')
    except OSError as exc:
        if exc.errno!=errno.EADDRINUSE: raise
print('Fixture refused a port already owned by another listener')
with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as td:
    out=Path(td)
    for file in [ROOT/'global.json',PROJECT/'Direct.csproj',*PROJECT.glob('*.cs')]:
        shutil.copy(file,out)
    table=out/'MethodTable.g.cs'
    src=table.read_text()
    assert src.count('"GET, HEAD, OPTIONS"')==1
    table.write_text(src.replace('"GET, HEAD, OPTIONS"','"GET, HEAD, POST, OPTIONS"'))
    subprocess.run(['dotnet','build','-c','Release'],cwd=out,check=True)
    assert snapshot(PROJECT/DLL)==snapshot(out/DLL)
    check(PROJECT/DLL,READ)
    # Check the precise altered wire observation, including the next response.
    check(out/DLL,('GET','HEAD','POST','OPTIONS'))
    print('Identical method CIL and cells. Only the changed 405 advertised the POST it refused.')
    verify(out)
