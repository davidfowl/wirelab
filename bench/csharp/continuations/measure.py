"""Bytes allocated for each GET. Usage: python -m bench.csharp.continuations.measure Allocated.dll LOAD

LOAD is the client that bench.deployment.smallest.client builds. It checks every reply.
"""
import socket
import subprocess
import sys

from tests.interop import server

PORT, WARMUP, REQUESTS = 18301, 60_000, 300_000


def get(target):
    with socket.create_connection(("127.0.0.1", PORT)) as peer:
        peer.sendall(f"GET {target} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
        while peer.recv(4096):
            pass


def load(client, connections, requests):
    args = [client, PORT, "/x", 3, connections, 4, requests // 2, requests // 2]
    with subprocess.Popen([*map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        assert proc.stdout.readline() == "ready\n"
        proc.stdin.write("go\n")
        proc.stdin.flush()
        assert proc.stdout.readline()
        proc.stdin.write("x")
        proc.stdin.close()
        assert proc.wait(60) == 0


def main(dll, client):
    for handler, connections in (("full", 4), ("projected", 1000)):
        print(connections, "open", flush=True)
        with server(["dotnet", dll, handler, str(PORT)], PORT):
            load(client, connections, WARMUP)
            get("/mark")
            load(client, connections, REQUESTS)
            get(f"/end{REQUESTS}")


if __name__ == "__main__":
    main(*sys.argv[1:])
