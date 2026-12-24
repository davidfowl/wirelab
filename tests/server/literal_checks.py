"""Independent URI grammar probes against the direct loopback listeners."""
from http.client import parse_headers
from io import BytesIO
from socket import create_connection, IPPROTO_TCP, TCP_NODELAY
from string import ascii_letters, digits, hexdigits
from tests.direct_checks import DIRECT, NEXT, server
from tests.server.condition_checks import response

ADDRESS=ascii_letters+digits+"-._~!$&'()*+,;=:"

def exchange(port,value,absolute,status,cut=0):
    target=b'http://'+value+b'/authority' if absolute else b'/authority'
    host=b'unused.test' if absolute else value
    head=b'GET '+target+b' HTTP/1.1\r\nHost: '+host+b'\r\n\r\n'
    with create_connection(('127.0.0.1',port),timeout=8) as s, s.makefile('rb') as reader:
        if cut:
            s.setsockopt(IPPROTO_TCP,TCP_NODELAY,1)
            s.sendall(head[:cut])
        s.sendall(head[cut:]+NEXT)
        start=reader.readline()
        assert start.startswith(f'HTTP/1.1 {status} '.encode()),(port,target,host,start,cut)
        lines=[]
        for _ in range(101):
            line=reader.readline(8193)
            assert len(line)<=8192 and line.endswith(b'\r\n'),(port,line)
            lines.append(line)
            if line==b'\r\n': break
        assert lines[-1]==b'\r\n'
        h=parse_headers(BytesIO(b''.join(lines)))
        size=len(value) if status==200 else 0
        assert h.get_all('Content-Length')==[str(size)] and 'Transfer-Encoding' not in h,h.items()
        if status==200:
            assert h.get('Connection','').lower()!='close'
            assert reader.read(size)==value
            response(reader,200,True,True,3,b'ok\n')
        else:
            assert h.get('Connection','').lower()=='close',h.items()
        # Unread pipelined bytes can cause a reset after a complete error.
        try: assert reader.read(1)==b''
        except ConnectionResetError:
            if status!=400: raise
    return len(head)

def exercise(port):
    count=cuts=0
    for absolute in (False,True):
        for i in range(33,127):
            c=chr(i)
            for literal,ok in [(f'[v{c}.a]',c in hexdigits),(f'[V0.{c}]',c in ADDRESS),
                               (f'[vF.a{c}z]:',c in ADDRESS)]:
                exchange(port,literal.encode(),absolute,200 if ok else 400)
                count+=1
        for value in [b'[V01.x:y,z]:',b'[vA.!]:00080',b'[::1]:',b'[v1.%41]']:
            code=400 if b'%' in value else 200
            n=exchange(port,value,absolute,code)
            for cut in range(1,n):
                exchange(port,value,absolute,code,cut)
                cuts+=1
    print(port,count,'visible ASCII probes and',cuts,'two-write schedules preserved the response boundary or closed on error')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port): exercise(port)
