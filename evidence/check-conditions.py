"""Does reversing the caller's comparison strength change either proven lookup?"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.server.condition_checks import exchange, lines, WEAK, TAG
from tests.interop import server

PROJECT=ROOT/'src/csharp'
DLL=Path('bin/Release/net11.0/Direct.dll')
BOTH=lines(b'If-Match',[WEAK])+lines(b'If-None-Match',[TAG])

def snapshot(dll):
    return [subprocess.check_output(['dotnet',str(dll),name]) for name in ('tag-cil','condition-cil')]

def exercise(dll,status):
    with server(['dotnet',str(dll),'serve'],18094):
        exchange(18094,BOTH,status)
    print('Both tag preconditions, first status',status)

with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as td:
    out=Path(td)
    for file in [ROOT/'global.json',PROJECT/'Direct.csproj',*PROJECT.glob('*.cs')]:
        shutil.copy(file,out)
    server_src=out/'FixtureApplication.cs'
    original=server_src.read_text()
    assert original.count('required.Push(value, true)')==1
    server_src.write_text(original.replace('required.Push(value, true)','required.Push(value, false)'))
    subprocess.run(['dotnet','build','-c','Release'],cwd=out,check=True)
    assert snapshot(PROJECT/DLL)==snapshot(out/DLL)
    exercise(PROJECT/DLL,412)
    exercise(out/DLL,304)
    print('Tag and condition CIL, tokens and arrays agree. The changed caller chose the wrong comparison.')
    from verification.tag_caller import extract
    import os
    env=dict(os.environ,LEAN_PATH=str(out))
    for module in ('Conditions','TagCaller'):
        shutil.copy(ROOT/'lean'/f'{module}.lean',out)
    def compile_module(module):
        subprocess.run(['lean','-o',module+'.olean',module+'.lean'],cwd=out,env=env,check=True)
    compile_module('Conditions')
    extract(PROJECT/DLL,out/'TagCallerBytes.lean')
    compile_module('TagCallerBytes')
    compile_module('TagCaller')
    extract(out/DLL,out/'TagCallerBytes.lean')
    compile_module('TagCallerBytes')
    failure=subprocess.run(['lean','TagCaller.lean'],cwd=out,env=env,text=True,capture_output=True)
    if failure.returncode==0 or not any('TagCaller.comparison' in line and 'sorryAx' in line
                                       for line in failure.stdout.splitlines()):
        raise AssertionError((failure.stdout,failure.stderr))
    print('Lean rejected the changed caller using weak comparison for If-Match')
