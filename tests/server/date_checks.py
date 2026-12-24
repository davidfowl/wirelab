"""Check the raw Date line against the local UTC interval around head generation."""
from email.utils import formatdate
from socket import create_connection
from time import time, sleep
from tests.direct_checks import DIRECT, server

def check(r, status, before):
    line=r.readline()
    assert line.startswith(b'HTTP/1.1 %d '%status), (line,status)
    dates=[]
    while True:
        line=r.readline()
        if line==b'\r\n': break
        assert line.endswith(b'\r\n'),line
        if line.lower().startswith(b'date:'):
            dates.append(line[5:].strip(b' \t\r\n'))
    after=int(time())
    assert 0<=after-before<=10,(before,after)
    assert len(dates)==1 and dates[0] in [
        formatdate(t,usegmt=True).encode('ascii') for t in range(before,after+1)
    ],(status,dates,before,after)
    return dates[0]

def probe(port):
    addr=('127.0.0.1',port)
    host=b' HTTP/1.1\r\nHost: local.test\r\n'
    with create_connection(addr,timeout=6) as s,s.makefile('rb') as r:
        before=int(time())
        s.sendall(b'HEAD /health'+host+b'\r\n')
        initial=check(r,200,before)
        sleep(1.05)
        before=int(time())
        s.sendall(b'OPTIONS *'+host+b'\r\nGET /status/304'+host+b'If-None-Match: *\r\n\r\nGET /missing'+host+b'\r\n')
        assert check(r,204,before)!=initial
        check(r,304,before)
        check(r,404,before)
    target=b'localhost:%d'%port
    cases=[
        (b'GET /health HTTP/1.1\r\n\r\n',400),
        (b'POST /stream'+host+b'Content-Length: 0\r\n\r\n',200),
        (b'POST /trailers'+host+b'Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n',200),
        (b'CONNECT '+target+b' HTTP/1.1\r\nHost: '+target+b'\r\n\r\n',200),
    ]
    for wire,status in cases:
        with create_connection(addr,timeout=6) as s,s.makefile('rb') as r:
            before=int(time())
            s.sendall(wire)
            check(r,status,before)
    print(port,'fresh IMF-fixdate on eight responses including 204, 304, 400, 404 and CONNECT')

if __name__=='__main__':
    for launch,port in DIRECT:
        with server(launch,port): probe(port)
