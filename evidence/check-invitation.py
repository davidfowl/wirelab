"""Change only the final cell of the C# invitation table and observe the first status."""
from pathlib import Path
import shutil
import sys
from socket import create_connection
from subprocess import run
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.server.invitation_checks import head, ONE, UNKNOWN, WAIT, server

DLL=Path('bin/Release/net11.0/Direct.dll')
def first(project,expected):
    with server(['dotnet',str(project/DLL),'serve'],18094):
        with create_connection(('127.0.0.1',18094),timeout=6) as s,s.makefile('rb') as r:
            s.sendall(head([UNKNOWN,WAIT],ONE))
            status=r.readline()
            assert status.startswith(b'HTTP/1.1 %d '%expected),status
            print('unsupported then bare, first status',expected)

with TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
    path=Path(tmp)
    src=ROOT/'direct/csharp'
    shutil.copy(ROOT/'global.json',path)
    for pattern in ('*.cs','*.csproj'):
        for file in src.glob(pattern):
            shutil.copy(file,path)
    table=path/'InvitationTable.g.cs'
    old=table.read_text()
    new=old.replace('2, 1, 2, 1, 2, 2','2, 1, 2, 1, 2, 1')
    assert old!=new
    table.write_text(new)
    run(['dotnet','build','-c','Release'],cwd=path,check=True)
    first(src,417)
    first(path,100)
