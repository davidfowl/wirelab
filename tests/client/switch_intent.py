"""A response advertisement or an unsolicited 101 cannot grant a new owner."""
from socket import create_server
from tests.client.client_pipeline import HINT, EMPTY, peer, process, result
from tests.client.responses import DIRECT_CLIENTS, ADDR, OK, request
from tests.streaming.handoff_checks import SWITCH, UPGRADE, scripted

def ordinary(listener,cmd,skip=False):
    for method in ('HEAD','GET'):
        for hints in (b'',HINT):
            for status in (SWITCH,OK):
                with process(cmd,[method,'GET']) as p,peer(listener) as (s,r):
                    assert 'Upgrade' not in request(r,method,1)
                    assert 'Upgrade' not in request(r,'GET',2)
                    if status==SWITCH:
                        # A following HTTP message must not turn a refused
                        # switch into an ordinary informational response.
                        s.sendall(hints+SWITCH+UPGRADE+b'\r\n'+EMPTY*2)
                        result(p,b'204 0\n204 0\n' if skip else b'',0 if skip else 1)
                    else:
                        body=b'' if method=='HEAD' else b'abc'
                        s.sendall(hints+OK+UPGRADE+b'Content-Length: 3\r\n\r\n'+body+EMPTY)
                        result(p,(b'200 0\n' if not body else b'200 3\nabc')+b'204 0\n')

def handoff(listener,cmd,changed=False):
    for status in [OK,SWITCH]:
        scripted(listener,cmd,'upgrade',status+UPGRADE,changed or status==SWITCH)

if __name__=='__main__':
    with create_server(ADDR) as listener:
        listener.settimeout(8)
        for cmd in DIRECT_CLIENTS:
            ordinary(listener,cmd)
            handoff(listener,cmd)
            print(cmd,'8 ordinary HEAD/GET sequences and 2 Upgrade decisions with identical advertised fields')
