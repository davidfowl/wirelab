"""Loopback refusal after the first complete data chunk with stdin still open."""
import argparse,socket,subprocess,tempfile
from tests.interop import port_lock
from tests.client.request_checks import clients
from tests.client.upload_checks import FIRST,GO,HINT,REFUSE,take
from http.client import parse_headers

def trial(cmd,trace,old,initial=HINT+GO,refusal=GO+REFUSE):
    with port_lock(18095), socket.create_server(('127.0.0.1',18095)) as listener:
        listener.settimeout(8)
        args=cmd+['trailers' if trace else 'upload','18095']
        with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
            try:
                p.stdin.write(FIRST)
                p.stdin.flush()
                conn,_=listener.accept()
                with conn,conn.makefile('rb') as reader:
                    conn.settimeout(5)
                    assert reader.readline()==(b'POST /trailers HTTP/1.1\r\n' if trace else b'POST /echo HTTP/1.1\r\n')
                    headers=parse_headers(reader)
                    assert headers.get_all('Expect')==['100-continue']
                    conn.sendall(initial)
                    assert take(reader)==FIRST
                    conn.sendall(refusal)
                    # communicate() closes stdin and would hide the bug.
                    try: code=p.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        if old: return 'blocked on open stdin after rejection'
                        raise
                    assert not old and code==1 and p.stdout.read()==b'',(code,p.stderr.read(200))
                    assert reader.read(1)==b''
                    return 'refused with stdin open, no second release or last chunk'
            finally:
                if p.poll() is None: p.kill()
def backpressure(cmd,trace,old,initial=GO,refusal=REFUSE):
    with port_lock(18095), socket.socket() as listener, tempfile.TemporaryFile() as data:
        listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        listener.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,8192)
        listener.bind(('127.0.0.1',18095))
        listener.listen()
        listener.settimeout(8)
        data.write(bytes(range(256))*32768)
        data.seek(0)
        args=cmd+['trailers' if trace else 'upload','18095']
        with subprocess.Popen(args,stdin=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
            try:
                conn,_=listener.accept()
                with conn,conn.makefile('rb') as reader:
                    conn.settimeout(5)
                    assert reader.readline().startswith(b'POST /')
                    assert parse_headers(reader).get_all('Expect')==['100-continue']
                    conn.sendall(initial)
                    total=0
                    while total<65536:
                        block=take(reader)
                        assert block and block==bytes((total+i)%256 for i in range(len(block)))
                        total+=len(block)
                    conn.sendall(refusal)
                    try: out,err=p.communicate(timeout=4)
                    except subprocess.TimeoutExpired:
                        if old: return 'blocked on full socket after rejection'
                        raise
                    assert not old and p.returncode==1 and not out,(p.returncode,out[:20],err[:120])
                    return 'refused with full socket after at least 64 KiB'
            finally:
                if p.poll() is None: p.kill()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--old',action='store_true')
    parser.add_argument('names',nargs='*')
    args=parser.parse_args()
    for name in args.names or clients:
        for trace in (False,True):
            for case in (trial,backpressure):
                print(name,'trailers' if trace else 'upload',case(clients[name],trace,args.old),flush=True)
