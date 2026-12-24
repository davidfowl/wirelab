"""Run the bare-LF negative control only on the project's own isolated builds."""
from pathlib import Path
from tempfile import TemporaryDirectory
from socket import create_connection
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.direct_checks import POST,TE,server

def observe(path,ending,expected):
    dll=path/'bin/Release/net11.0/Direct.dll'
    with server(['dotnet',str(dll),'serve'],18094):
        with create_connection(('127.0.0.1',18094),timeout=6) as sock,sock.makefile('rb') as r:
            sock.sendall(POST+b'Connection: close\r\n'+TE+b'1\r\na'+ending+b'0\r\n\r\n')
            status=r.readline()
            assert status.startswith(b'HTTP/1.1 %d '%expected),(status,expected)
            print(path.name,repr(ending),'after one byte of data',expected)

with TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
    base=Path(tmp)
    shutil.copy(ROOT/'global.json',base)
    project=ROOT/'direct/csharp'
    for name in ['original','changed']:
        folder=base/name
        folder.mkdir()
        for f in [*project.glob('*.cs'),project/'Direct.csproj']:
            shutil.copy(f,folder)
        if name=='changed':
            file=folder/'LineTable.g.cs'
            text=file.read_text()
            old='1, 0, 0, 3, 0, 0, 0, 0, 2, 0'
            assert text.count(old)==1
            file.write_text(text.replace(old,'1, 0, 3, 3, 0, 0, 0, 0, 2, 0'))
        subprocess.run(['dotnet','build','-c','Release'],cwd=folder,check=True)
        observe(folder,b'\r\n',200)
        observe(folder,b'\n',400 if name=='original' else 200)
