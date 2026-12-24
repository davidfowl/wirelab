"""The request offers alternatives. The 101 selects one layer for this client."""
from http.client import parse_headers
from itertools import product
from socket import create_connection,create_server,SHUT_WR,TCP_NODELAY,IPPROTO_TCP
from tests.direct_checks import DIRECT,server
from tests.streaming.handoff_checks import GET,SWITCH,PREFIX,scripted,DIRECT_CLIENTS,ADDR

UP=b'Upgrade: '
CONN=b'Connection: '
END=b'\r\n'
NOM=CONN+b'keep-alive, UpGrAdE'+END
MATCH=b'fixture/1'
OTHER=b'fixture/10'
CASED=b'FiXTure/1'

def fields(*lines):
    return b''.join(UP+line+END for line in lines)

def cases():
    # Decouple the labels from each parser and vary physical field boundaries.
    members=[(b'',None),(MATCH,True),(CASED,True),(OTHER,False),(b'x/ABC',False)]
    for pairs in product(members,repeat=2):
        present=[hit for _,hit in pairs if hit is not None]
        a,b=(v for v,_ in pairs)
        for wire in (fields(a+b' ,\t'+b),fields(a,b)):
            yield NOM+wire,True in present,present==[True]
    for bad in (b'/1',b'a/',b'a/b/c',b'a b',b'a /b',b'"a"',b'\x80',b'\x7f',b'a=b'):
        yield NOM+fields(MATCH,bad),False,False
    for k in (15,16,17):
        # Two independent allowances, shared by repeated lines of each field.
        padding=b','*8+b'x'+END
        options=CONN+padding+CONN+b','*(k-8)+b'upgrade'+END
        yield options+fields(MATCH),k<=16,k<=16
        offers=fields(b','*7, b','*(k-8)+CASED)
        yield NOM+offers,k<=16,k<=16
        yield options+offers,k<=16,k<=16
    for opts in (b'',b'upgraded',b'upgrade,close',b'upgrade,@',b'up grade'):
        yield CONN+opts+END+fields(MATCH),False,False
    yield NOM+fields(MATCH,b'other',b'fixture/1'),True,False
    yield NOM+fields(b'fixture'),False,False

def probe(port,headers,ok,cut=0):
    head=GET+headers+END
    with create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
        if cut:
            s.setsockopt(IPPROTO_TCP,TCP_NODELAY,1)
            s.sendall(head[:cut])
        s.sendall(head[cut:]+PREFIX)
        if ok: s.shutdown(SHUT_WR)
        line=r.readline()
        h=parse_headers(r)
        if ok:
            assert line.startswith(b'HTTP/1.1 101 '),(port,headers,line,cut)
            assert h.get_all('Upgrade')==['fixture/1'] and h.get_all('Connection')==['Upgrade']
            assert 'Content-Length' not in h and 'Transfer-Encoding' not in h
            assert r.read()==PREFIX
        else:
            assert line.startswith(b'HTTP/1.1 400 '),(port,headers,line,cut)
            assert h['Connection'].lower()=='close' and h.get_all('Content-Length')==['0']
            try: assert r.read(1)==b''
            except ConnectionResetError: pass

def main():
    samples=list(cases())
    for cmd,port in DIRECT:
        with server(cmd,port):
            for head,ok,_ in samples: probe(port,head,ok)
            cuts=0
            for extra,ok in [(fields(b'other',b', '+CASED+b','),True),(fields(MATCH,b'a/'),False)]:
                for cut in range(1,len(GET+NOM+extra+END)):
                    probe(port,NOM+extra,ok,cut)
                    cuts+=1
        print(port,len(samples),'offer lists and',cuts,'splits with exact opaque bytes or closure')
    with create_server(ADDR) as listener:
        listener.settimeout(8)
        for cmd in DIRECT_CLIENTS:
            for head,_,ok in samples:
                scripted(listener,cmd,'upgrade',SWITCH+head,ok)
            scripted(listener,cmd,'upgrade',SWITCH+NOM+fields(b'',b' ,'+CASED+b','),True,1)
            print(cmd,len(samples),'selection lists plus a bytewise mixed-case switch after a hint')
    print(sum(a and not b for _,a,b in samples),'lists were valid offers but invalid single-layer selections')

if __name__=='__main__': main()
