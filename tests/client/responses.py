"""HTTP/1.1 origin fixtures with explicit connection and message boundaries."""
import http.client
import socket
import subprocess
from contextlib import contextmanager
from tests.interop import DLL, RATTLE

DIRECT_CLIENTS = [["dotnet","src/csharp/bin/Release/net11.0/Direct.dll"],["src/blood/wire"],[RATTLE]]
CLIENTS = [["dotnet", DLL], ["comparison/blood-http/wire"]] + DIRECT_CLIENTS
ADDR = ("127.0.0.1",18093)
BINARY = b"\x00\xff\r\n\x80"
OK = b"HTTP/1.1 200 OK\r\n"
FIXED = OK + b"Content-Length: 5\r\n\r\n" + BINARY
CHUNKS = OK + (b"Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n"
               b"2;id=1\r\n\x00\xff\r\n3\r\n\r\n\x80\r\n0\r\nX-End: yes\r\n\r\n")
# Each group requires a single connection. Each tuple names the request,
# exact response octets, final status and byte-for-byte application payload.
GROUPS = [
    [
        ("HEAD",OK+b"Content-Length: 5\r\n\r\n",200,b""),
        ("GET",b"HTTP/1.1 103 Early Hints\r\nLink: </x>\r\n\r\n"+FIXED,200,BINARY),
        ("GET",b"HTTP/1.1 204 No Content\r\n\r\n",204,b""),
        ("GET",b"HTTP/1.1 304 Not Modified\r\nContent-Length: 5\r\n\r\n",304,b""),
        ("GET",CHUNKS,200,BINARY),
        ("GET",OK+b"Content-Length: 0\r\nConnection: close\r\n\r\n",200,b""),
    ],
    [("GET",OK+b"\r\n"+BINARY,200,BINARY)],
    [("GET",FIXED,200,BINARY)],
]

@contextmanager
def launch(command, methods):
    proc = subprocess.Popen(command+["exchange"]+methods, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        yield proc
    except Exception:
        print("Client failed", command, "exit",proc.poll())
        raise
    finally:
        if proc.poll() is None:
            proc.kill()
        stdout,stderr = proc.communicate()
        if proc.returncode is not None and proc.returncode < 0:
            print(stderr.decode(errors="replace")[:400])

def request(reader, method, i):
    start = reader.readline(1024)
    assert start == f"{method} /{i} HTTP/1.1\r\n".encode(), (i,method,start)
    headers = http.client.parse_headers(reader)
    assert headers["Host"] == "127.0.0.1:18093", headers
    return headers

def exercise(origin, cmd, step):
    methods = [m for group in GROUPS for m,*_ in group]
    with launch(cmd,methods) as proc:
        wanted = bytearray()
        i = 0
        for group in GROUPS:
            sock,_ = origin.accept()
            with sock, sock.makefile("rb") as reader:
                sock.settimeout(5)
                sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                for method,wire,status,payload in group:
                    i += 1
                    request(reader,method,i)
                    for offset in range(0,len(wire),step):
                        sock.sendall(wire[offset:offset+step])
                    wanted.extend(f"{status} {len(payload)}\n".encode()+payload)
                sock.shutdown(socket.SHUT_WR)
        actual,err = proc.communicate(timeout=8)
        assert proc.returncode == 0 and actual == wanted,(cmd,actual,wanted,err)
    print(cmd, "passed 8 responses on 3 connections, write size",step)

def incomplete(origin,cmd):
    failures = [FIXED[:-1], CHUNKS[:-2], OK+b"Content-Length: 9", OK+b"Transfer-Encoding: chunked\r\n\r\n2\r\nx"]
    for wire in failures:
        with launch(cmd,["GET","GET"]) as proc:
            sock,_ = origin.accept()
            with sock, sock.makefile("rb") as reader:
                sock.settimeout(5)
                request(reader,"GET",1)
                sock.sendall(wire)
                sock.shutdown(socket.SHUT_WR)
                extra = reader.read(1)
                assert not extra, (cmd,extra)
            data,err = proc.communicate(timeout=8)
            assert proc.returncode == 1 and not data, (cmd,proc.returncode,data,err)
    print(cmd,"rejected",len(failures),"truncations without delivering a partial message")

if __name__ == "__main__":
    with socket.socket() as origin:
        origin.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        origin.bind(ADDR)
        origin.listen(2)
        origin.settimeout(6)
        for command in CLIENTS:
            for width in (4096,1,7):
                exercise(origin,command,width)
            incomplete(origin,command)
