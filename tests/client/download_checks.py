"""The origin cannot send the suffix until the application observes the prefix."""
import os
import select
import socket
import subprocess
from tests.client.responses import ADDR, CLIENTS, OK, request

FIRST = b"\0\xff"
LAST = b"\r\n\x80"
FIXED = b"Content-Length: 5\r\n\r\n"
CHUNK = b"Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n5;id=1\r\n"
CASES = [
    (FIXED, LAST, True),
    (CHUNK, LAST+b"\r\n0\r\nX-End: yes\r\n\r\n", True),
    (b"Connection: close\r\n\r\n", LAST, True),
    (FIXED, b"", False),
    (CHUNK, b"", False),
    (CHUNK, LAST+b"\r\n0\r\nX-End: yes\r\n", False),
]

def run(origin, command, head, rest, valid):
    with subprocess.Popen(command+["download"],stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
        try:
            with origin.accept()[0] as conn, conn.makefile("rb") as reader:
                conn.settimeout(5)
                request(reader,"GET",1)
                conn.sendall(b"HTTP/1.1 103 Early Hints\r\n\r\n"+OK+head+FIRST)
                prefix = b""
                while len(prefix)<len(FIRST):
                    assert select.select([proc.stdout],[],[],4)[0], (command,head,"buffered")
                    part = os.read(proc.stdout.fileno(),len(FIRST)-len(prefix))
                    assert part, (command,head,proc.poll())
                    prefix += part
                assert prefix == FIRST and proc.poll() is None
                conn.sendall(rest)
                conn.shutdown(socket.SHUT_WR)
                out,err = proc.communicate(timeout=6)
                assert proc.returncode >= 0 and (proc.returncode==0)==valid, (command,head,rest,proc.returncode,err)
                if valid:
                    assert out == LAST, out
                else:
                    assert (LAST if rest else b"").startswith(out), out
        finally:
            if proc.poll() is None:
                proc.kill()

if __name__ == "__main__":
    with socket.create_server(ADDR) as origin:
        origin.settimeout(6)
        for cmd in CLIENTS:
            for case in CASES:
                run(origin,cmd,*case)
            print(cmd,"delivered all prefixes, completed 3, rejected 3 truncations")
