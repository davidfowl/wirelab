"""Project Reuse.tla prefixes onto the direct streaming listeners."""
import socket
from tests.direct_checks import DIRECT
from tests.interop import server
from tests.streaming.stream_checks import HEAD,NEXT,response,receive,block
from tla.histories import reuse

def exercise(port,limit,closing,action,partial=None):
    parts=(b'3\r\na\x00z\r\n',b'0\r\n',b'X-Final: yes\r\n',b'\r\n')
    head=HEAD+b'Transfer-Encoding: chunked\r\n'+(b'Connection: close\r\n' if closing else b'')+b'\r\n'
    with socket.create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
        s.sendall(head)
        fields=response(r,200)
        assert (fields.get('Connection','').lower()=='close')==closing
        for i in range(limit):
            s.sendall(parts[i])
            if i==0: receive(r,b'a\x00z')
        if partial is not None:
            s.sendall(partial)
        if limit<4:
            s.shutdown(socket.SHUT_WR)
        else:
            assert block(r)==b''
        if action=='reuse':
            s.sendall(NEXT)
            assert response(r,200)['Connection'].lower()=='close'
            receive(r,b'end')
            assert block(r)==b''
        assert r.read(1)==b'',(port,limit,closing,'unexpected completion or surplus')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port):
            for item in sorted(reuse()): exercise(port,*item)
            section=b'X-Final: yes\r\nX-Final: other\r\n\r\n'
            for cut in range(len(section)):
                exercise(port,2,False,'drop',section[:cut])
            print(cmd,'10 model outcomes and',len(section),'proper trailer prefixes passed')

def client_cuts(listener,cmd):
    from tests.client.client_pipeline import peer,process,result,EMPTY
    from tests.client.responses import request,OK
    frame=OK+b'Transfer-Encoding: chunked\r\n\r\n3\r\nfoo\r\n3\r\nbar\r\n0\r\n'
    section=b'X-Final: yes\r\nX-Final: other\r\n\r\n'
    for cut in range(len(section)+1):
        with process(cmd,['GET']*3) as p,peer(listener) as (s,r):
            for i in range(1,4): request(r,'GET',i)
            complete=cut==len(section)
            s.sendall(EMPTY+frame+section[:cut]+(EMPTY if complete else b''))
            s.shutdown(socket.SHUT_WR)
            result(p,b'204 0\n'+(b'200 6\nfoobar204 0\n' if complete else b''),0 if complete else 1)
    print(cmd,'32 incomplete response trailers withheld, complete message and successor published')

if __name__=='__main__':
    from tests.client.responses import DIRECT_CLIENTS,ADDR
    with socket.create_server(ADDR) as listener:
        listener.settimeout(8)
        for cmd in DIRECT_CLIENTS: client_cuts(listener,cmd)
