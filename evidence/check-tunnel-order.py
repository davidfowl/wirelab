"""Compare the earlier destination-first ordering with the corrected local readers."""
from pathlib import Path
import shutil,os
from socket import create_connection
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.interop import server
from tests.direct_checks import CS,BLOOD
from verification.tunnel import extract

def observe(cmd,port,early):
    with server(cmd,port):
        target=b'CONNECT other:80 HTTP/1.1\r\n'
        for fields in [b'',b'Host: other:80\r\n'*2,b'Host: [v1.]\r\n',b'Host: other:80\r\n']:
            expected=403 if early or fields==b'Host: other:80\r\n' else 400
            with create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
                s.sendall(target+fields+b'\r\n')
                status=r.readline()
                assert status.startswith(f'HTTP/1.1 {expected} '.encode()),(port,fields,status)
                lines=[]
                for _ in range(100):
                    line=r.readline()
                    if line==b'\r\n': break
                    assert line.endswith(b'\r\n')
                    lines.append(line.lower())
                assert line==b'\r\n' and b'connection: close\r\n' in lines and b'content-length: 0\r\n' in lines
                try: assert r.read(1)==b''
                except ConnectionResetError: pass
    print(port,'destination first' if early else 'Host first','missing, duplicate, malformed, valid Host',
          [403]*4 if early else [400,400,400,403])

def replace(path,before,after):
    src=path.read_text()
    assert src.count(before)==1
    path.write_text(src.replace(before,after))

def check_order(work,assembly,early):
    lean=work/'lean'
    env=dict(os.environ,LEAN_PATH=str(lean))
    if not early:
        lean.mkdir()
        for mod in ('TunnelIL','Authority'):
            shutil.copy(ROOT/'lean'/(mod+'.lean'),lean)
        subprocess.run(['lean','-o','Authority.olean','Authority.lean'],cwd=lean,env=env,check=True)
    extract(assembly,lean/'TunnelBytes.lean')
    subprocess.run(['lean','-o','TunnelBytes.olean','TunnelBytes.lean'],cwd=lean,env=env,check=True)
    if not early:
        subprocess.run(['lean','TunnelIL.lean'],cwd=lean,env=env,check=True)
        return
    bad=subprocess.run(['lean','TunnelIL.lean'],cwd=lean,env=env,text=True,capture_output=True)
    if bad.returncode!=1 or not all(any('TunnelIL.'+name in line and 'sorryAx' in line
        for line in bad.stdout.splitlines()) for name in ('cut','destinationDenial')):
        raise RuntimeError(bad.stdout[:1400])
    print('Lean rejected the path to the earlier 403 despite identical selector and literal snapshots')

def main():
    observe(CS,18094,False)
    observe(BLOOD,18095,False)
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as folder:
        work=Path(folder)
        check_order(work,CS[1],False)
        cs=ROOT/'src/csharp'
        for f in [ROOT/'global.json',cs/'Direct.csproj',*cs.glob('*.cs')]:
            shutil.copy(f,work)
        line='                if (connect && target != app.TunnelAuthority) throw new Rejection(403);\n'
        marker='                var app = createApplication();\n'
        replace(work/'Server.cs',line,'')
        replace(work/'Server.cs',marker,marker+line)
        subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
        dll=str(work/'bin/Release/net11.0/Direct.dll')
        for method in ('literal-cil','authority-cil'):
            assert subprocess.check_output(['dotnet',CS[1],method])==subprocess.check_output(['dotnet',dll,method])
        print('C# IPvFuture and selection snapshots are identical')
        observe(['dotnet',dll,'serve'],18094,True)
        check_order(work,dll,True)
        blood=work/'blood'
        blood.mkdir()
        for f in (ROOT/'src/blood').glob('[!.]*.blood'):
            shutil.copy(f,blood)
        marker='        fixture.tunnel_allowed = std.bytes.eq(raw, b"localhost:18095")\n'
        replace(blood/'fixture.blood',marker,marker+'        if !fixture.tunnel_allowed { return 403 }\n')
        subprocess.run(['blood','build','-o','changed'],cwd=blood,check=True)
        observe([str(blood/'changed'),'serve'],18095,True)

if __name__=='__main__': main()
