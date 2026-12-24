"""Wait for the entire 200 head before sending any content, then interrupt or finish."""
from socket import create_connection, SHUT_WR
from http.client import parse_headers
from tests.direct_checks import DIRECT, NEXT, server
from tests.streaming.stream_checks import HEAD, response, block, receive

def check(port):
    completed=aborted=0
    for field,body,indices in [(b'Content-Length: 3',b'abc',(0,1,2)),
                       (b'Transfer-Encoding: chunked',b'1\r\na\r\n2\r\nbc\r\n0\r\nX-End: yes\r\n\r\n',(3,9,10))]:
        assert bytes(body[i] for i in indices)==b'abc'
        for expect in (False,True):
            head=HEAD+field+b'\r\n'+(b'Expect: 100-continue\r\n' if expect else b'')+b'\r\n'
            for cut in range(len(body)):
                for finish in (False,True):
                    with create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
                        s.sendall(head)
                        if expect: response(r,100)
                        h=response(r,200)
                        assert h.get('Connection','').lower()!='close'
                        s.sendall(body[:cut])
                        if finish:
                            s.sendall(body[cut:]+NEXT)
                            receive(r,b'abc')
                            assert block(r)==b''
                            assert r.readline().startswith(b'HTTP/1.1 200 ')
                            h=parse_headers(r)
                            assert h.get_all('Content-Length')==['3'] and r.read()==b'ok\n'
                            completed+=1
                        else:
                            s.shutdown(SHUT_WR)
                            available=bytes(body[i] for i in indices if i<cut)
                            data=b''
                            while True:
                                line=r.readline()
                                if not line: break
                                assert line.endswith(b'\r\n') and 0<int(line,16)<=3-len(data),(port,cut,line)
                                part=r.read(int(line,16))
                                assert len(part)==int(line,16) and r.read(2)==b'\r\n'
                                data+=part
                                assert available.startswith(data),(port,cut,data,available)
                            aborted+=1
    print(port,completed,'completed with exact successor,',aborted,'interrupted without final chunk')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port): check(port)
