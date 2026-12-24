"""A grant is itself an interim response. Charge it before sending data."""
import socket,subprocess,select
from http.client import parse_headers
from tests.client.upload_checks import FIRST,GO,HINT,OK,REFUSE
from tests.client.responses import DIRECT_CLIENTS,ADDR

def payload(r,trace):
    data=bytearray()
    while True:
        size=int(r.readline(32),16)
        assert 0<=size<=len(FIRST)
        if not size: break
        data+=r.read(size)
        assert r.read(2)==b'\r\n'
    trailers=parse_headers(r)
    assert data==FIRST and trailers.get_all('X-Trace')==(['client','done'] if trace else None)

def exchange(listener,cmd,before,*,trace=False,old=False,split=False,repeat=False,early=False):
    with subprocess.Popen(cmd+['trailers' if trace else 'upload','18093'],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
        try:
            p.stdin.write(FIRST)
            p.stdin.close()
            p.stdin=None
            with listener.accept()[0] as s,s.makefile('rb') as r:
                s.settimeout(6)
                assert r.readline()==(b'POST /trailers HTTP/1.1\r\n' if trace else b'POST /echo HTTP/1.1\r\n')
                h=parse_headers(r)
                assert h['Expect'].lower()=='100-continue' and h['Transfer-Encoding']=='chunked'
                grant=REFUSE if early else GO
                if split:
                    s.sendall(HINT*before+grant[:-1])
                    assert not select.select([s],[],[],.05)[0], 'decision before final LF'
                    s.sendall(grant[-1:])
                else:
                    s.sendall(HINT*before+grant)
                allowed=not early and before<16
                if allowed or old:
                    payload(r,trace)
                if old: s.sendall(REFUSE)
                if allowed:
                    s.sendall((GO if repeat else HINT)*(15-before)+OK)
                assert r.read(1)==b'',(cmd,before,'unexpected body or replay')
                out,err=p.communicate(timeout=6)
                expected=(b'2\nok\r\n' if trace else b'ok') if allowed else b''
                assert (p.returncode,out)==(0 if allowed else 1,expected),(cmd,before,p.returncode,out,err[:160])
        finally:
            if p.poll() is None: p.kill()

def exercise(listener,cmd):
    for trace in (False,True):
        for before in range(17):
            exchange(listener,cmd,before,trace=trace,split=before>=15)
        exchange(listener,cmd,0,trace=trace,repeat=True)
        exchange(listener,cmd,16,trace=trace,early=True)
    print(cmd,'both upload paths passed every grant position, repeated grants, refusal and split LF schedules')

if __name__=='__main__':
    with socket.create_server(ADDR) as listener:
        listener.settimeout(7)
        for cmd in DIRECT_CLIENTS: exercise(listener,cmd)
