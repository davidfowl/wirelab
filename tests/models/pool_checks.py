"""Two direct roles. An early final cannot release an upload or license another request."""
import socket,subprocess
from http.client import parse_headers
from tests.direct_checks import DIRECT,server,NEXT
from tests.client.upload_checks import CLIENTS,FIRST,HINT
from tests.interop import port_lock

def client(cmd):
    with port_lock(18091),socket.create_server(('127.0.0.1',18091)) as listener:
        listener.settimeout(6)
        for status in (200,417,500):
            for close in (False,True):
                for hints in (0,1,15,16):
                    with subprocess.Popen(cmd+['upload','18091'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as child:
                        try:
                            child.stdin.write(FIRST)
                            child.stdin.flush()
                            with listener.accept()[0] as conn,conn.makefile('rb') as r:
                                conn.settimeout(5)
                                assert r.readline()==b'POST /echo HTTP/1.1\r\n'
                                h=parse_headers(r)
                                assert h.get_all('Expect')==['100-continue'] and h['Connection'].lower()=='close'
                                reply=f'HTTP/1.1 {status} Final\r\nContent-Length: 0\r\n'.encode()
                                if close: reply+=b'Connection: close\r\n'
                                conn.sendall(HINT*hints+reply+b'\r\n')
                                assert r.read(1)==b'',(cmd,status,close,hints)
                                assert child.wait(timeout=4)==1 and child.stdout.read()==b''
                        finally:
                            if child.poll() is None: child.kill()
    print(cmd,'24 early finals closed without release or output',flush=True)

def origin(port):
    n=0
    for field,body in [(b'Content-Length: 3',b'abc'),(b'Transfer-Encoding: chunked',b'3\r\nabc\r\n0\r\n\r\n')]:
        for k in range(len(body)+1):
            with socket.create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
                head=b'POST /health HTTP/1.1\r\nHost: localhost\r\nExpect: 100-continue\r\n'+field+b'\r\n\r\n'
                s.sendall(head+body[:k]+(NEXT if k==len(body) else b''))
                s.shutdown(socket.SHUT_WR)
                status=r.readline()
                assert status.startswith(b'HTTP/1.1 405 '),(port,k,status)
                h=parse_headers(r)
                assert h['Connection'].lower()=='close' and h.get_all('Content-Length')==['0'],h
                assert r.read(1)==b''
            n+=1
    print(port,n,'early method refusals closed across fixed and chunked cuts',flush=True)

if __name__=='__main__':
    for cmd in CLIENTS: client(cmd)
    for cmd,port in DIRECT:
        with server(cmd,port): origin(port)
