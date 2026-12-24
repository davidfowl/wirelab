"""Owned loopback peers only. No HTTP package in the upload clients."""
import http.client
import select
import sys
import socket
import subprocess
from tests.interop import DLL, RATTLE, server
from tests.client.responses import ADDR
from tests.direct_checks import DIRECT

CLIENTS = [["dotnet","src/csharp/bin/Release/net11.0/Direct.dll"],["src/blood/wire"],[RATTLE]]
SERVERS = [(["dotnet",DLL],18090),(["comparison/blood-http/wire"],18091)]+DIRECT
FIRST = b"\0\xffhi\r\n"
REST = bytes(range(256))*9
GO = b"HTTP/1.1 100 Continue\r\n\r\n"
HINT = b"HTTP/1.1 103 Early Hints\r\nLink: </x>\r\n\r\n"
OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
REFUSE = b"HTTP/1.1 417 Expectation Failed\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"

def take(reader):
    size=reader.readline(32)
    assert size.endswith(b"\r\n"), size
    n=int(size,16)
    assert 0<=n<=16777216
    part=reader.read(n)
    assert len(part)==n and reader.read(2)==b"\r\n"
    return part

def empty(listener, cmd):
    with subprocess.Popen(cmd+["upload","18093"],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
        try:
            with listener.accept()[0] as conn, conn.makefile("rb") as reader:
                conn.settimeout(5)
                assert reader.readline(256)==b"POST /echo HTTP/1.1\r\n"
                fields=http.client.parse_headers(reader)
                assert fields.get_all("Content-Length")==["0"]
                assert "Expect" not in fields and "Transfer-Encoding" not in fields
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
                assert reader.read(1)==b""
                out,err=proc.communicate(timeout=5)
                assert proc.returncode==0 and out==b"",err
        finally:
            if proc.poll() is None: proc.kill()

def scripted(listener, cmd, case):
    with subprocess.Popen(cmd+["upload","18093"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
        try:
            proc.stdin.write(FIRST)
            proc.stdin.flush()
            with listener.accept()[0] as conn, conn.makefile("rb",buffering=0) as raw:
                conn.settimeout(5)
                assert raw.readline(256)==b"POST /echo HTTP/1.1\r\n"
                headers=http.client.parse_headers(raw)
                assert headers.get_all("Transfer-Encoding")==["chunked"]
                assert "Content-Length" not in headers
                assert headers["Expect"].lower()=="100-continue"
                assert headers["Host"]=="127.0.0.1:18093"
                conn.sendall(HINT)
                assert not select.select([conn],[],[],.12)[0], (cmd,"sent after hints")
                if case in ("refuse","switch"):
                    conn.sendall(REFUSE if case=="refuse" else b"HTTP/1.1 101 Switching Protocols\r\n\r\n")
                    assert conn.recv(1)==b"", (cmd,"sent despite refusal")
                else:
                    for b in GO:
                        conn.sendall(bytes([b]))
                    with conn.makefile("rb") as reader:
                        prefix=b""
                        while len(prefix)<len(FIRST):
                            piece=take(reader)
                            assert piece
                            prefix+=piece
                        assert prefix==FIRST
                        conn.sendall(GO)
                        proc.stdin.write(REST)
                        proc.stdin.close()
                        proc.stdin=None
                        payload=b""
                        while part:=take(reader): payload+=part
                        assert payload==REST
                        conn.sendall(OK if case=="ok" else OK[:-1])
                        conn.shutdown(socket.SHUT_WR)
                        assert reader.read(1)==b""
                output,err=proc.communicate(timeout=4)
                assert proc.returncode==(0 if case=="ok" else 1), (cmd,case,err)
                assert output==(b"ok" if case=="ok" else b""), (case,output)
        finally:
            if proc.poll() is None: proc.kill()

if __name__=="__main__":
    with socket.create_server(ADDR) as listener:
        listener.settimeout(6)
        for cmd in CLIENTS:
            empty(listener,cmd)
            for case in ("ok","refuse","switch","short"):
                scripted(listener,cmd,case)
            print(cmd,"passed gated streaming, repeated 100, refusal, switch and short final")
    for service,port in (DIRECT if "--direct" in sys.argv else SERVERS):
        with server(service,port):
            for cmd in CLIENTS:
                for data in (b"",FIRST+REST*47):
                    p=subprocess.run(cmd+["upload",str(port)],input=data,capture_output=True,timeout=12)
                    assert p.returncode==0 and p.stdout==data,(cmd,port,len(data),p.returncode,len(p.stdout),p.stderr[:250])
                print(cmd,"passed fixed empty and chunked binary uploads to",port)
