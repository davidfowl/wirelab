"""Check the Lean byte trace before each EOF and exact suffix dispatch at completion."""
import ast,json,os,subprocess,socket
from pathlib import Path
from http.client import parse_headers
from collections import Counter
from tests.direct_checks import DIRECT,POST,NEXT,TE
from tests.interop import server
from tests.streaming.stream_checks import HEAD,response,receive,block

def fixture():
    env=dict(os.environ,LEAN_PATH=str(Path("lean").resolve()))
    raw=subprocess.check_output(["lean","EmitChunkStream.lean"],cwd="lean",env=env,text=True)
    wire,rows=ast.literal_eval(raw.replace("true","True").replace("false","False"))
    # Independently construct lengths, octet positions and all pre-EOF deliveries.
    data=[b'\0\xff\r\n',b'0\r\n\r\nGET / HTTP/1.1\r\n',b'\n']
    ref=bytearray()
    expected=[b'']
    def append(part,payload=False):
        for b in part:
            ref.append(b)
            expected.append(expected[-1]+(bytes([b]) if payload else b''))
    for part in data:
        append(b'%x\r\n'%len(part))
        append(part,True)
        append(b'\r\n')
    append(b'0\r\n\r\n')
    assert bytes(wire)==ref and len(rows)==len(expected)
    assert [(bytes(p),ok) for p,ok in rows]==[(p,i==len(wire)) for i,p in enumerate(expected)]
    page=Path("walkthrough.html").read_text()
    for label,values in [("cutTrace",[[len(p),ok] for p,ok in rows]),("cutBytes",wire)]:
        [line]=[line for line in page.splitlines() if line.startswith("const "+label+"=")]
        assert json.loads(line.split("=",1)[1].removesuffix(";"))==values,label
    return bytes(wire),rows

def echo(r,body):
    assert r.readline().startswith(b'HTTP/1.1 200 ')
    h=parse_headers(r)
    assert h.get_all('Content-Length')==[str(len(body))] and 'Transfer-Encoding' not in h
    assert r.read(len(body))==body

def exchange(port,wire,i,expected,complete,live):
    with socket.create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
        s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        s.sendall((HEAD if live else POST)+TE+wire[:i]+(NEXT if complete else b''))
        if live:
            response(r,200)
            # Require exactly the payload prefix even inside a partial chunk,
            # before the server has seen EOF or the rest of the advertised data.
            receive(r,expected)
        if complete:
            if live: assert block(r)==b''
            else: echo(r,expected)
            echo(r,b'ok\n')
            assert r.read(1)==b''
            return 'complete and reused'
        s.shutdown(socket.SHUT_WR)
        first=r.readline()
        if live:
            assert first==b'',(port,i,first)
            return 'incomplete close'
        assert not live and first.startswith(b'HTTP/1.1 400 '),(i,first)
        h=parse_headers(r)
        assert h.get_all('Content-Length')==['0'] and h['Connection'].lower()=='close'
        assert r.read(1)==b''
        return '400 and close'

def lifecycle(port):
    # Idle EOF after a successful exchange cannot create another response.
    with socket.create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
        s.sendall(POST+b"Content-Length: 1\r\n\r\nx")
        echo(r,b'x')
        s.shutdown(socket.SHUT_WR)
        assert r.read(1)==b''
    for live in (True,False):
        for framing in (TE+b'2\r\nx',b'Content-Length: 2\r\n\r\nx'):
            with socket.create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
                head,body=framing.split(b'\r\n\r\n')
                s.sendall((HEAD if live else POST)+b'Expect: 100-continue\r\n'+head+b'\r\n\r\n')
                response(r,100)
                s.sendall(body)
                if live:
                    response(r,200)
                    receive(r,b'x')
                s.shutdown(socket.SHUT_WR)
                if not live:
                    h=response(r,400)
                    assert h.get_all('Content-Length')==['0'] and h['Connection'].lower()=='close'
                assert r.read(1)==b''
    print(port,'idle EOF plus fixed and chunked truncation after 100 and after 100 then 200 passed')

if __name__=='__main__':
    wire,rows=fixture()
    print('Lean and independent wire traces agree on',len(rows),'prefixes including completion')
    for cmd,port in DIRECT:
        with server(cmd,port):
            lifecycle(port)
            for live in (True,False):
                counts=Counter()
                for i,(payload,ok) in enumerate(rows):
                    try: counts[exchange(port,wire,i,bytes(payload),ok,live)]+=1
                    except Exception as e: raise RuntimeError((port,live,i)) from e
                print(port,'stream' if live else 'echo',dict(counts))
