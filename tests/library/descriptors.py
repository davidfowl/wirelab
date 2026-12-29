"""What each server does when the process may open only a few files.

The C# server refuses to start if its connections could take the last descriptor, because
the .NET runtime ends the process when it cannot start a thread. Blood and Rattle must only
stay alive. Usage: python -m tests.library.descriptors [csharp|blood|rattle ...]"""
import os
import re
import resource
import socket
import subprocess
import sys
import tempfile
import time

SERVERS = {"csharp": ["dotnet", "examples/csharp/bin/Release/net11.0/Example.dll"],
           "blood": ["examples/blood/hello"],
           "rattle": [os.environ.get("RATTLE_EXAMPLE", "src/rattle/bazel-bin/hello")]}
CONNECTIONS = 128
GET = b"GET / HTTP/1.1\r\nHost: local\r\n%s\r\n"


class Server:
    def __init__(self, command, limit):
        with socket.create_server(("127.0.0.1", 0)) as probe:
            self.port = probe.getsockname()[1]
        self.errors = tempfile.TemporaryFile()
        self.process = subprocess.Popen(
            command + [str(self.port)], stdout=subprocess.DEVNULL, stderr=self.errors,
            preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (limit, limit)))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.process.kill()
        self.process.wait()
        self.errors.close()

    def said(self):
        self.errors.seek(0)
        return self.errors.read().decode(errors="replace")

    def begins(self):
        """Whether it came to serve. False if it ended first."""
        for _ in range(150):
            if self.process.poll() is not None:
                return False
            if self.answers():
                return True
            time.sleep(.1)
        raise AssertionError("the server neither serves nor ends")

    def answers(self):
        try:
            with socket.create_connection(("127.0.0.1", self.port), 2) as peer:
                peer.settimeout(3)
                peer.sendall(GET % b"Connection: close\r\n")
                return peer.recv(12) == b"HTTP/1.1 200"
        except OSError:
            return False

    def fill(self):
        """More clients than it serves at once, then all of them gone. It must serve again."""
        peers = []
        for _ in range(CONNECTIONS + 20):
            peer = socket.socket()
            peer.setblocking(False)
            peer.connect_ex(("127.0.0.1", self.port))
            peers.append(peer)
        for _ in range(20):
            for peer in peers:
                try:
                    peer.send(GET % b"")
                except OSError:
                    pass
            time.sleep(.05)
        for peer in peers:
            peer.close()
        for _ in range(30):
            assert self.process.poll() is None, f"the server ended: {self.said()[:300]}"
            if self.answers():
                return
            time.sleep(.2)
        raise AssertionError("the server does not serve again")


def check(name):
    command = SERVERS[name]
    if name != "csharp":
        with Server(command, CONNECTIONS) as server:
            assert server.begins()
            server.fill()
        return f"stays alive with {CONNECTIONS} descriptors"
    with Server(command, CONNECTIONS) as server:
        assert not server.begins(), "it began without enough descriptors"
        reason = re.search(r"may open 128 files, and this listener may need (\d+): \d+ are open", server.said())
        assert reason, server.said()[:300]
    needed = int(reason[1])
    # One too few is refused. At the smallest number it accepts, every connection fits.
    with Server(command, needed - 1) as server:
        assert not server.begins() and "Raise the limit" in server.said(), "one too few was enough"
    with Server(command, needed) as server:
        assert server.begins(), server.said()[:300]
        server.fill()
    return f"refuses to start below {needed} descriptors and serves {CONNECTIONS} connections with them"


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    for name in sys.argv[1:] or SERVERS:
        print(f"{name} {check(name)}", flush=True)
