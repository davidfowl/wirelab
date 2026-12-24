"""Early final response vs an in-progress, fixed-length, one-shot upload."""
import argparse, socket, subprocess, time
from tests.client.request_checks import clients

payload=bytes(range(256))*32768
hint=b'HTTP/1.1 103 Early Hints\r\n\r\n'
reject=b'HTTP/1.1 413 Content Too Large\r\nConnection: close\r\nContent-Length: 4\r\n\r\n'
ok=b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok'

def trial(cmd,kind,old):
    with socket.socket() as peer:
        peer.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,8192)
        peer.bind(('127.0.0.1',0))
        peer.listen()
        peer.settimeout(10)
        port=str(peer.getsockname()[1])
        args=[*cmd,'request',port,'POST','/echo']
        with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
            try:
                p.stdin.write(payload)
                p.stdin.close()
                p.stdin=None
                conn,_=peer.accept()
                with conn:
                    conn.settimeout(8)
                    raw=b''
                    while b'\r\n\r\n' not in raw:
                        data=conn.recv(8192)
                        if not data or len(raw)>65536: raise ValueError('truncated head')
                        raw+=data
                    head,prefix=raw.split(b'\r\n\r\n',1)
                    assert b'Content-Length: 8388608' in head
                    count=len(prefix)
                    assert prefix==payload[:count]
                    # Exercise a real in-progress write, not just a race
                    # between the rejection and the first body byte.
                    while count<65536:
                        data=conn.recv(65536-count)
                        assert data and data==payload[count:count+len(data)]
                        count+=len(data)
                    def drain():
                        nonlocal count
                        while count<len(payload):
                            # Rate-limit the peer so a sender cannot finish in one scheduling slice.
                            if kind!="hint": time.sleep(0.001)
                            data=conn.recv(8192)
                            if not data: break
                            assert data==payload[count:count+len(data)]
                            count+=len(data)
                    if kind=='hint':
                        conn.sendall(hint)
                        drain()
                        assert count==len(payload)
                        conn.sendall(ok)
                        expected=b'200 2\nok'
                    elif kind=='stall':
                        conn.sendall(reject+b'full')
                        expected=b'413 4\nfull'
                        # Keep the socket open and the receive window closed.
                        # Do not let the upload finish before the result.
                        try: out,err=p.communicate(timeout=5)
                        except subprocess.TimeoutExpired:
                            if old: return 'still waiting after 5s with a complete 413 available'
                            raise
                        assert not old and p.returncode==0 and out==expected,(p.returncode,out,err)
                        return 'returned 413 without waiting for the peer to read the upload'
                    else:
                        conn.sendall(hint+reject)
                        # Withhold the error body until the sender stops.
                        drain()
                        if old: assert count==len(payload)
                        else: assert count<len(payload),count
                        conn.sendall(b'ful' if kind=='short' else b'full')
                        expected=None if kind=='short' else b'413 4\nfull'
                    conn.shutdown(socket.SHUT_WR)
                    out,err=p.communicate(timeout=7)
                    if expected is None: assert p.returncode>0 and not out,(p.returncode,out,err)
                    else: assert p.returncode==0 and out==expected,(p.returncode,out,err)
                    return f'{count} / {len(payload)} body bytes, output {out!r}'
            finally:
                if p.poll() is None: p.kill()

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--old',action='store_true')
    cli.add_argument('names',nargs='*')
    args=cli.parse_args()
    for name in args.names or clients:
        for case in ('hint','early','short','stall'):
            print(name,case,trial(clients[name],case,args.old),flush=True)
