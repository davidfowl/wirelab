"""A correct gate can still get a stale count across the grant boundary."""
from pathlib import Path
import hashlib,shutil,socket,subprocess,sys,tempfile
from http.client import parse_headers
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tests.interop import port_lock
from tests.client.grant_checks import payload
from tests.client.upload_checks import FIRST,GO,HINT,OK,CLIENTS

def test(listener,cmd,trace,before,over,changed):
    args=cmd+['trailers' if trace else 'upload','18095']
    with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as child:
        try:
            child.stdin.write(FIRST)
            child.stdin.close()
            child.stdin=None
            with listener.accept()[0] as conn,conn.makefile('rb') as r:
                conn.settimeout(5)
                assert r.readline()==(b'POST /trailers HTTP/1.1\r\n' if trace else b'POST /echo HTTP/1.1\r\n')
                assert parse_headers(r).get_all('Expect')==['100-continue']
                conn.sendall(HINT*before+GO)
                payload(r,trace)
                conn.sendall(HINT*(15-before+int(over))+OK)
                out,err=child.communicate(timeout=6)
                ok=not over or changed
                expected=(b'2\nok\r\n' if trace else b'ok') if ok else b''
                assert (child.returncode,out)==(0 if ok else 1,expected),(cmd,trace,before,over,child.returncode,out,err[:150])
                try: assert r.read(1)==b''
                except ConnectionResetError:
                    if ok: raise
        finally:
            if child.poll() is None: child.kill()

def check(tmp):
    src=ROOT/'direct/blood'
    for f in src.glob('[!.]*.blood'): shutil.copy(f,tmp)
    file=tmp/'upload.blood'
    original=file.read_text()
    old='mut tails, start, until'
    assert original.count(old)==1
    file.write_text(original.replace(old,'mut tails, 0, until'))
    assert (tmp/'gate.blood').read_bytes()==(src/'gate.blood').read_bytes()
    print('Unchanged gate source',hashlib.sha256((src/'gate.blood').read_bytes()).hexdigest())
    subprocess.run(['blood','build','-o','changed'],cwd=tmp,check=True)
    with port_lock(18095),socket.create_server(('127.0.0.1',18095)) as listener:
        listener.settimeout(7)
        for cmd in CLIENTS+[[str(tmp/'changed')]]:
            changed=cmd[0]==str(tmp/'changed')
            for trace in (False,True):
                for before in (0,7,15):
                    for over in (False,True):
                        test(listener,cmd,trace,before,over,changed)
            print(cmd,'accepted 16 and', 'also accepted' if changed else 'refused',
                  '17 interim responses across both paths at grant positions 1, 8 and 16')

if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp: check(Path(tmp))
