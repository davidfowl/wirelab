"""Distinguish every pair of slots in two GET/HEAD pipeline windows."""
import socket
from tests.client.client_pipeline import HINT,EMPTY,process,peer,result
from tests.client.responses import ADDR,DIRECT_CLIENTS,OK,request

FIVE=OK+b'Content-Length: 5\r\n\r\n'
DATA=b'\x00\xffabc'

def distinction(listener,cmd,wrong=False):
    with process(cmd,['HEAD','GET']) as p,peer(listener) as (s,r):
        request(r,'HEAD',1)
        request(r,'GET',2)
        s.sendall(HINT+FIVE+EMPTY)
        s.shutdown(socket.SHUT_WR)
        result(p,b'200 5\nHTTP/' if wrong else b'200 0\n204 0\n',1 if wrong else 0)

def metadata(listener,cmd,wrong=False):
    with process(cmd,['GET','GET']) as p,peer(listener) as (s,r):
        request(r,'GET',1)
        request(r,'GET',2)
        s.sendall(HINT+FIVE.replace(b'200 OK',b'304 Not Modified')+EMPTY)
        s.shutdown(socket.SHUT_WR)
        result(p,b'304 5\nHTTP/' if wrong else b'304 0\n204 0\n',1 if wrong else 0)

def window(listener,cmd,methods,retry):
    expected=bytearray()
    with process(cmd,methods) as p:
        base=0
        serial=False
        while base<len(methods):
            with peer(listener) as (s,r):
                while base<len(methods):
                    stop=min(len(methods),base+(1 if serial else 16))
                    for i in range(base,stop):
                        headers=request(r,methods[i],i+1)
                        assert 'Upgrade' not in headers
                    send=bytearray()
                    closing=retry is not None and base<=retry<stop
                    for i in range(base,retry+1 if closing else stop):
                        data=b'' if methods[i]=='HEAD' else DATA
                        final=FIVE
                        if i==retry: final=FIVE[:-2]+b'Connection: close\r\n\r\n'
                        send.extend(HINT*(16 if i in (0,15,16,31) else i%3)+final+data)
                        expected.extend(b'200 '+str(len(data)).encode()+b'\n'+data)
                    if closing:
                        # A buffered response after close cannot satisfy the next request.
                        send.extend(EMPTY)
                    s.sendall(send)
                    if closing:
                        base=retry+1
                        serial=True
                        break
                    base=stop
        result(p,bytes(expected))

def main():
    # The method vectors across five runs encode 32 unique positions.
    vectors=[['HEAD' if i & (1<<bit) else 'GET' for i in range(32)] for bit in range(5)]
    assert len(set(zip(*vectors)))==32
    with socket.create_server(ADDR) as listener:
        listener.settimeout(8)
        for cmd in DIRECT_CLIENTS:
            distinction(listener,cmd)
            metadata(listener,cmd)
            for methods in vectors:
                window(listener,cmd,methods,None)
            for retry in (0,14,15,16,30):
                window(listener,cmd,vectors[0],retry)
            print(cmd,'HEAD and 304 metadata, 32 distinguished positions, two windows, 16 hints and five close/retry offsets')

if __name__=='__main__': main()
