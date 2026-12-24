"""Compare orderly write shutdown on local stock HTTP parsers and our direct listeners."""
from pathlib import Path
import os, sys, socket, subprocess, tempfile, json
from collections import Counter
from http.client import parse_headers
project=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(project))
os.chdir(project)
from tests.interop import DLL,server
from tests.server.head_eof_checks import HEAD
from tests.direct_checks import DIRECT

def observe(port,schedule,cut):
    prior=schedule=="pipelined"
    with socket.create_connection(('127.0.0.1',port),timeout=6) as s:
        if schedule=="serial":
            with s.makefile("rb") as r:
                s.sendall(HEAD)
                assert r.readline().startswith(b'HTTP/1.1 200 ')
                fields=parse_headers(r)
                assert fields['Content-Length']=='3' and r.read(3)==b'ok\n'
        s.sendall((HEAD if prior else b'')+HEAD[:cut])
        s.shutdown(socket.SHUT_WR)
        raw=bytearray()
        while True:
            b=s.recv(4096)
            if not b: break
            raw+=b
            if len(raw)>65536: raise ValueError('oversize comparison response')
    if prior:
        if not raw: return "no first response"
        headers,sep,body=raw.partition(b'\r\n\r\n')
        if not (sep and headers.startswith(b'HTTP/1.1 200 ') and body.startswith(b'ok\n')):
            raise ValueError((port,prior,cut,raw[:300]))
        raw=body[3:]
    if not raw: return 'silent'
    if not raw.startswith(b'HTTP/1.1 '): raise ValueError(raw[:300])
    return raw[9:12].decode('ascii')

def compare(name,cmd,port):
    report={}
    with server(cmd,port):
        # Warm up the application before checking behavior at immediate FIN.
        if observe(port,'serial',0)!='silent': raise ValueError('unexpected idle reply')
        for schedule in ['fresh','pipelined','serial']:
            counts=[]
            for k in range(len(HEAD)+1):
                obs=Counter()
                for _ in range(3):
                    try: value=observe(port,schedule,k)
                    except ConnectionResetError: value='reset'
                    obs[value]+=1
                counts.append(dict(obs))
            report[schedule]=counts
    print(name,json.dumps(report),flush=True)

if __name__=='__main__':
    os.environ['Logging__LogLevel__Default']='Warning'
    subprocess.run(['go','version'],check=True)
    subprocess.run(['dotnet','--list-runtimes'],check=True)
    print('Head',repr(HEAD),flush=True)
    with tempfile.TemporaryDirectory(dir=project.parent/'scratch') as tmp:
        binary=str(Path(tmp)/'origin')
        subprocess.run(['go','build','-o',binary,'bench/eof/main.go'],check=True)
        compare('Go',[binary],18106)
        compare('Kestrel',['dotnet',DLL],18090)
        for cmd,port in DIRECT: compare({18094:'C#',18095:'Blood',18092:'Rattle'}[port],cmd,port)
