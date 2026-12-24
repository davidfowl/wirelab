"""Project Continue.tla histories into the client's observable byte stream."""
import socket, subprocess
from tla.histories import uploads
from http.client import parse_headers
from tests.client.grant_checks import payload
from tests.client.upload_checks import FIRST, GO, HINT, OK, REFUSE
from tests.client.responses import DIRECT_CLIENTS, ADDR

def replay(listener, cmd, history):
    with subprocess.Popen(cmd+['upload','18093'],stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
        try:
            p.stdin.write(FIRST)
            p.stdin.close()
            p.stdin=None
            with listener.accept()[0] as s, s.makefile('rb') as reader:
                s.settimeout(6)
                assert reader.readline()==b'POST /echo HTTP/1.1\r\n'
                headers=parse_headers(reader)
                assert headers.get_all('Expect')==['100-continue']
                assert headers.get_all('Transfer-Encoding')==['chunked']
                assert 'Content-Length' not in headers
                # Put a possible final refusal in the same write as the grant.
                s.sendall(b''.join({100:GO,103:HINT,417:REFUSE}[x]
                                   for x in history if x!=200))
                if 100 in history and history[-1]==417:
                    # Permission and completion are separate observations.
                    # FIRST is one atomic pipe write. A refusal may truncate
                    # this one allowed chunk stream at any wire byte.
                    allowed=f'{len(FIRST):x}\r\n'.encode()+FIRST+b'\r\n0\r\n\r\n'
                    prefix=reader.read(len(allowed)+1)
                    assert allowed.startswith(prefix),(cmd,history,prefix)
                elif 100 in history:
                    payload(reader,False)
                if history[-1]==200:
                    s.sendall(OK)
                assert reader.read(1)==b'',(cmd,history,'unexpected body or replay')
                out,err=p.communicate(timeout=6)
                assert (p.returncode,out)==((0,b'ok') if history[-1]==200 else (1,b'')),(cmd,history,err)
        finally:
            if p.poll() is None: p.kill()

if __name__=='__main__':
    with socket.create_server(ADDR) as listener:
        listener.settimeout(7)
        for cmd in DIRECT_CLIENTS:
            for history in sorted(uploads(False) | uploads(True)):
                replay(listener,cmd,history)
            print(cmd,'eight histories passed including 100 then 417 and duplicate 100')
