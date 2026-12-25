"""Loopback integration checks. Start only the local test services."""
import contextlib
import fcntl
from pathlib import Path
from tests.framing.cycle import check_cycle
from tests.framing.length_checks import check_lengths
from tests.framing.coding_checks import check_codings
from tests.framing.pipeline import check_pipeline
from tests.framing.authority import check_authority
import os
import http.client
import socket
import subprocess
import time

RATTLE = os.environ.get("RATTLE_EXE", "src/rattle/compat")
DLL = "comparison/kestrel/bin/Release/net11.0/Wire.dll"

@contextlib.contextmanager
def port_lock(port):
    # A readiness probe must never attach to a different test's mutant.
    # The Linux test workspace shares a scratch directory across build copies.
    lock=Path(__file__).resolve().parents[2]/'scratch'/f'http11-{port}.lock'
    lock.parent.mkdir(exist_ok=True)
    with lock.open('a') as owner:
        fcntl.flock(owner,fcntl.LOCK_EX)
        with socket.socket() as check:
            check.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            check.bind(('127.0.0.1',port))
        yield

@contextlib.contextmanager
def server(cmd,port, *, env=None, stderr=None):
    with port_lock(port), _running(cmd,port, env=env, stderr=stderr) as proc:
        yield proc

@contextlib.contextmanager
def _running(cmd,port, *, env=None, stderr=None):
    proc = subprocess.Popen(cmd, env=env, stderr=stderr)
    try:
        for _ in range(150):
            if proc.poll() is not None:
                raise RuntimeError(f"{cmd} exited with {proc.returncode}")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    break
            except ConnectionRefusedError:
                time.sleep(.1)
        else:
            raise TimeoutError(cmd)
        yield proc
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

def handoff(port, connect):
    if connect:
        request = f"CONNECT localhost:{port} HTTP/1.1\r\nHost: localhost:{port}\r\n\r\n".encode("ascii")
        expected = b"HTTP/1.1 200 "
    else:
        request = (b"GET /handoff HTTP/1.1\r\nHost: localhost\r\n"
                   b"Connection: Upgrade\r\nUpgrade: fixture/1\r\n\r\n")
        expected = b"HTTP/1.1 101 "
    with socket.create_connection(("127.0.0.1",port), timeout=8) as sock:
        sock.sendall(request + b"\0\xffAB")
        with sock.makefile("rb") as stream:
            status = stream.readline()
            assert status.startswith(expected), status
            headers = http.client.parse_headers(stream)
            assert "Content-Length" not in headers and "Transfer-Encoding" not in headers
            assert stream.read(4) == b"\0\xffAB"
            opaque = b"GET /health HTTP/1.1\r\nHost: opaque\r\n\r\n"+bytes(range(256))*64
            sock.sendall(opaque)
            assert stream.read(len(opaque)) == opaque
    print(port,"CONNECT" if connect else "Upgrade","preserved buffered data")

def check(port, chunks):
    check_cycle(port)
    check_lengths(port)
    check_codings(port)
    check_pipeline(port)
    check_authority(port)
    handoff(port,False)
    if port in (18091,18092):
        handoff(port,True)
    expected = b"".join(bytes(i % 256 for i in range(n)) for n in [1,15,16,255,256,4095,4096])
    with socket.create_connection(("127.0.0.1",port), timeout=8) as sock:
        sock.sendall(b"POST /echo HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n\r\n")
        for i in range(0,len(chunks),113):
            sock.sendall(chunks[i:i+113])
        with http.client.HTTPResponse(sock) as reply:
            reply.begin()
            assert reply.status == 200 and reply.read() == expected
    print(port, "Lean chunk round trip", len(expected), "bytes")

    for client in ["comparison/blood-http/wire", RATTLE]:
        subprocess.run([client, "probe", str(port)], check=True, timeout=20)
        print(client, "passed POST to",port)
    subprocess.run(["dotnet", DLL, "probe", str(port)], check=True, timeout=30)
    host = b"Host: localhost\r\n"
    get = b"GET /health HTTP/1.1\r\n" + host + b"\r\n"
    with socket.create_connection(("127.0.0.1",port), timeout=8) as sock:
        sock.sendall(b"POST /echo HTTP/1.1\r\n" + host +
                     b"Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n"
                     b"3;part=a\r\na\x00b\r\n1\r\n\xff\r\n0\r\nX-End: yes\r\n\r\n" + get)
        with sock.makefile("rb") as stream:
            for body in [b"a\0b\xff", b"ok\n"]:
                status = stream.readline()
                assert status.startswith(b"HTTP/1.1 200 "), status
                headers = http.client.parse_headers(stream)
                assert int(headers["Content-Length"]) == len(body), headers
                assert stream.read(len(body)) == body
    with socket.create_connection(("127.0.0.1",port), timeout=8) as sock:
        sock.sendall(b"POST /echo HTTP/1.1\r\n"+host+b"Expect: 100-continue\r\nContent-Length: 4\r\n\r\n")
        with sock.makefile("rb") as stream:
            status = stream.readline()
            assert status.startswith(b"HTTP/1.1 100 "), status
            http.client.parse_headers(stream)
            sock.sendall(b"test")
            assert stream.readline().startswith(b"HTTP/1.1 200 ")
            http.client.parse_headers(stream)
            assert stream.read(4) == b"test"
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    try:
        for verb, body in [("HEAD",b""), ("GET",b"ok\n")]:
            conn.request(verb,"/health")
            r = conn.getresponse()
            assert r.version == 11 and r.status == 200 and r.read() == body
    finally:
        conn.close()
    print(port, "passed extensions, trailers, pipeline, 100 Continue, HEAD and GET")

if __name__ == "__main__":
    chunks = subprocess.check_output(["lean","--run","lean/EmitChunks.lean"],env=dict(os.environ,LEAN_PATH=str(Path("lean").resolve())))
    for cmd,port in [(["dotnet",DLL],18090),(["comparison/blood-http/wire"],18091),([RATTLE],18092)]:
        with server(cmd,port):
            check(port,chunks)
