"""Local Blood worker recovery. Partial progress must not renew a head deadline."""
from contextlib import ExitStack
from socket import create_connection
from time import monotonic, sleep
from tests.interop import server

def check_deadlines(port):
    addr = ("127.0.0.1",port)
    with ExitStack() as stack:
        start = monotonic()
        partial = []
        for _ in range(4):
            sock = stack.enter_context(create_connection(addr,timeout=16))
            sock.sendall(b"GET /health HTTP/1.1\r\nHost: lo")
            partial.append(sock)
        sleep(5)
        for sock in partial:
            sock.sendall(b"cal")
        for sock in partial:
            assert sock.recv(1)==b"", "unfinished head was dispatched"
        elapsed = monotonic()-start
        assert 9.5 <= elapsed < 14.5, ("deadline drift",elapsed)
        with create_connection(addr,timeout=4) as sock, sock.makefile("rb") as r:
            sock.sendall(b"GET /health HTTP/1.1\r\nHost: local.test\r\nConnection: close\r\n\r\n")
            assert r.readline().startswith(b"HTTP/1.1 200 ")
            assert r.read().endswith(b"\r\n\r\nok\n")
        print(f"{port} released four partial headers in {elapsed:.2f}s despite mid-interval input and served a fresh connection")

if __name__=="__main__":
    from tests.direct_checks import CS, BLOOD
    from concurrent.futures import ThreadPoolExecutor
    def exercise(cmd,port):
        with server(cmd,port):
            check_deadlines(port)
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs=[pool.submit(exercise,cmd,port) for cmd,port in [(["comparison/blood-http/wire"],18091),(CS,18094),(BLOOD,18095)]]
        for job in jobs:
            job.result()
