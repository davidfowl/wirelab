"""Owned loopback fixtures only. Exercise both sides of a two-hop switch."""
import socket, subprocess, select
from http.client import parse_headers
from tests.streaming.handoff_checks import SWITCH,UPGRADE,scripted
from tests.client.responses import ADDR,DIRECT_CLIENTS
from tests.direct_checks import DIRECT
from tests.interop import server
from tla.histories import switches

RESPONSES={'advertised':b'HTTP/1.1 200 OK\r\n'+UPGRADE,'2xx':b'HTTP/1.1 201 Created\r\n',
           '403':b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n',
           'selected':SWITCH+UPGRADE,'other':SWITCH+UPGRADE.replace(b'fixture/1',b'fixture/2')}
MARKER=b'HTTP/1.1 204 No Content\r\n\r\n\xff\x00'
BODY=bytes(range(256))*33

def relay(listener,client,port,kind,n):
    # Each hop negotiates independently. The second hop is a fixed echo fixture.
    with subprocess.Popen(client+['handoff',kind,str(ADDR[1])],stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
        try:
            with listener.accept()[0] as down, socket.create_connection(('127.0.0.1',port),timeout=5) as up:
                down.settimeout(5)
                with down.makefile('rb',buffering=0) as dr, up.makefile('rb') as ur:
                    start=dr.readline()
                    fields=parse_headers(dr)
                    assert fields['Host']==f'localhost:{ADDR[1]}'
                    if kind=='connect':
                        assert start==f'CONNECT localhost:{ADDR[1]} HTTP/1.1\r\n'.encode()
                        request=f'CONNECT localhost:{port} HTTP/1.1\r\nHost: localhost:{port}\r\n\r\n'.encode()
                        response=b'HTTP/1.1 200 Connection Established\r\n\r\n'
                    else:
                        assert start==b'GET /handoff HTTP/1.1\r\n'
                        assert fields['Upgrade']=='fixture/1' and fields['Connection'].lower()=='upgrade'
                        request=f'GET /handoff HTTP/1.1\r\nHost: localhost:{port}\r\n'.encode()+UPGRADE+b'\r\n'
                        response=SWITCH+UPGRADE+b'\r\n'
                    up.sendall(request)
                    # Consume the upstream head, then deliberately read ahead before
                    # finishing the independent downstream handshake.
                    status=ur.readline()
                    headers=parse_headers(ur)
                    assert status.startswith(b'HTTP/1.1 200 ' if kind=='connect' else b'HTTP/1.1 101 ')
                    if kind=='upgrade':
                        assert headers['Upgrade']=='fixture/1' and headers['Connection'].lower()=='upgrade'
                    up.sendall(MARKER)
                    pending=ur.read(n)
                    assert pending==MARKER[:n]
                    proc.stdin.write(BODY[:64])
                    proc.stdin.flush()
                    down.sendall(response[:-1])
                    assert not select.select([down],[],[],.04)[0], 'opaque bytes before LF'
                    down.sendall(response[-1:]+pending)
                    down.sendall(ur.read(len(MARKER)-n))
                    first=dr.read(64)
                    while first and len(first)<64:
                        part=dr.read(64-len(first))
                        assert part
                        first+=part
                    assert first==BODY[:64]
                    up.sendall(first)
                    proc.stdin.write(BODY[64:])
                    proc.stdin.close()
                    proc.stdin=None
                    rest=dr.read()
                    assert rest==BODY[64:]
                    up.sendall(rest)
                    up.shutdown(socket.SHUT_WR)
                    echoed=ur.read()
                    assert echoed==BODY
                    down.sendall(echoed)
                    down.shutdown(socket.SHUT_WR)
                    out,err=proc.communicate(timeout=6)
                    assert proc.returncode==0 and out==MARKER+BODY,(client,kind,n,err[:120],len(out))
        finally:
            if proc.poll() is None: proc.kill()

if __name__=='__main__':
    with socket.create_server(ADDR) as listener:
        listener.settimeout(7)
        for client in DIRECT_CLIENTS:
            for kind,reply,accepted in sorted(switches()):
                if kind!='ordinary':
                    scripted(listener,client,kind,RESPONSES[reply],accepted)
                    continue
                from tests.client.client_pipeline import peer,process,result,EMPTY
                from tests.client.responses import request
                with process(client,['GET','GET']) as p,peer(listener) as (s,r):
                    for i in (1,2): assert 'Upgrade' not in request(r,'GET',i)
                    if reply in ('selected','other'):
                        s.sendall(RESPONSES[reply]+b'\r\n'+EMPTY)
                        result(p,b'',1)
                    else:
                        length=b'' if reply=='403' else b'Content-Length: 0\r\n'
                        s.sendall(RESPONSES[reply]+length+b'\r\n'+EMPTY)
                        result(p,RESPONSES[reply][9:12]+b' 0\n204 0\n')
            print(client,'15 classified responses passed')
        for cmd,port in DIRECT:
            with server(cmd,port):
                for client in DIRECT_CLIENTS:
                    for kind in ['connect','upgrade']:
                        for n in [0,1,len(MARKER)]:
                            relay(listener,client,port,kind,n)
                    print(client,port,'both handoffs with zero, one and all marker bytes buffered passed')
