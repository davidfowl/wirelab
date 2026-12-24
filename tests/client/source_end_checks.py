"""Check the upload limit before publishing success, even with an early 200."""
import socket,subprocess,tempfile,argparse
from http.client import parse_headers
from tests.interop import port_lock
from tests.client.upload_checks import OK,GO,CLIENTS
LIMIT=16*1024*1024

def test(cmd,trace,over,reply=b"",baseline=False):
    with port_lock(18091),socket.create_server(('127.0.0.1',18091)) as listener,tempfile.TemporaryFile() as data:
        listener.settimeout(10)
        data.truncate(LIMIT+int(over))
        with subprocess.Popen(cmd+['trailers' if trace else 'upload','18091'],stdin=data,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE) as child:
            try:
                with listener.accept()[0] as peer,peer.makefile('rb') as reader:
                    peer.settimeout(5)
                    assert reader.readline()==(b'POST /trailers HTTP/1.1\r\n' if trace else b'POST /echo HTTP/1.1\r\n')
                    assert parse_headers(reader).get_all('Expect')==['100-continue']
                    peer.sendall(GO+reply)
                    total=0
                    while True:
                        try: line=reader.readline(64)
                        except TimeoutError:
                            if baseline and over and total==LIMIT:
                                return 'waiting for response after source failure'
                            raise
                        if line==b'':
                            assert over and total==LIMIT,(over,total)
                            break
                        assert line.endswith(b'\r\n')
                        size=int(line,16)
                        assert 0<=size<=LIMIT-total
                        if not size:
                            assert not over and total==LIMIT
                            assert parse_headers(reader).get_all('X-Trace')==(['client','done'] if trace else None)
                            peer.sendall(OK)
                            break
                        assert reader.read(size)==bytes(size) and reader.read(2)==b'\r\n'
                        total+=size
                    try: out,err=child.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        if baseline and over and total==LIMIT:
                            return 'EOF sent, still waiting after source failure'
                        raise
                    expected=b'' if over else (b'2\nok\r\n' if trace else b'ok')
                    assert (child.returncode,out)==(1 if over else 0,expected),(cmd,child.returncode,err[:150])
                    assert not baseline
                    return 'closed without terminator' if over else 'complete at limit'
            finally:
                if child.poll() is None: child.kill()

def exercise(cmd,baseline=False):
    for trace in (False,True):
        if not baseline:
            print(cmd,'trailers',trace,test(cmd,trace,False),flush=True)
        for phase,reply in [('waiting for head',b''),('partial response',OK[:-1]),('full response',OK)]:
            if baseline and reply: continue
            print(cmd,'trailers',trace,phase,test(cmd,trace,True,reply,baseline),flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--old',action='store_true',help='require stalls from the previous C# and Blood clients')
    args=parser.parse_args()
    for cmd in CLIENTS[:2] if args.old else CLIENTS:
        exercise(cmd,args.old)
