"""Project model outcomes onto owned listeners. Do not assume a TCP write is a read."""
from pathlib import Path
import socket, subprocess, tempfile
from http.client import parse_headers
from tests.direct_checks import DIRECT, NEXT, server
from tests.streaming.stream_checks import HEAD, response, receive, block

def stream(port,closing,sent,taken,outcome):
    for expect in (False,True):
        for cut in range(sent+1):
            with socket.create_connection(('127.0.0.1',port),timeout=5) as sock, sock.makefile('rb') as r:
                sock.sendall(HEAD+b'Content-Length: 3\r\n'+
                             (b'Connection: close\r\n' if closing else b'')+
                             (b'Expect: 100-continue\r\n' if expect else b'')+b'\r\n')
                if expect: response(r,100)
                h=response(r,200)
                assert (h.get('Connection','').lower()=='close')==closing
                for b in b'abc'[:cut]:
                    sock.sendall(bytes([b]))
                    receive(r,bytes([b]))
                sock.sendall(b'abc'[cut:sent]+(NEXT if outcome=='parsed' else b''))
                receive(r,b'abc'[cut:taken])
                assert block(r)==b''
                if outcome=='parsed':
                    assert r.readline().startswith(b'HTTP/1.1 200 ')
                    h=parse_headers(r)
                    assert h.get_all('Content-Length')==['3'] and r.read(3)==b'ok\n'
                assert r.read(1)==b''

def empty(exe,closing,sent,taken,outcome,status):
    with socket.create_server(('127.0.0.1',0)) as listener:
        listener.settimeout(6)
        with subprocess.Popen([str(exe),str(listener.getsockname()[1])],stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
            try:
                with listener.accept()[0] as sock, sock.makefile('rb') as r:
                    sock.settimeout(6)
                    assert r.readline()==b'POST /first HTTP/1.1\r\n'
                    h=parse_headers(r)
                    assert h['Expect']=='100-continue' and h.get_all('Content-Length')==['3']
                    assert h.get('Connection','').lower()!='close'
                    sock.sendall(f'HTTP/1.1 {status} Final\r\nContent-Length: 0\r\n'.encode()+
                                 (b'Connection: close\r\n' if closing else b'')+b'\r\n')
                    assert sent==taken and r.read(taken)==b'abc'[:sent]
                    if outcome=='parsed':
                        assert r.readline()==b'GET /next HTTP/1.1\r\n'
                        parse_headers(r)
                        sock.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nend')
                    assert r.read(1)==b''
                    out,err=p.communicate(timeout=6)
                    expected=f'{status} {str(closing).lower()}\n'.encode()+(b'end\n' if outcome=='parsed' else b'')
                    assert p.returncode==0 and out==expected,(out,err)
            finally:
                if p.poll() is None: p.kill()

def replay(rows):
    for cmd,port in DIRECT:
        with server(cmd,port):
            for kind,*row in rows:
                if kind=='stream': stream(port,*row)
        print(cmd,'16 stream exchanges, four acknowledged prefixes, both close and reuse, with and without 100')
    with tempfile.TemporaryDirectory() as tmp:
        exe=Path(tmp)/'compare'
        subprocess.run(['go','version'],check=True)
        subprocess.run(['go','build','-o',str(exe),'comparison/after_final.go'],check=True,timeout=120)
        for kind,*row in rows:
            if kind=='empty':
                for status in (200,417,500): empty(exe,*row,status)
        print('Go comparison, six early empty responses, exact request content and same-connection successor or EOF')
