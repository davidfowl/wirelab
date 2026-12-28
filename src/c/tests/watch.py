"""Exercise the last free worker without giving the acceptor a fresh connection."""
from contextlib import ExitStack
import socket
import subprocess
import sys
import time

from run import HOST, TIMEOUT, child, equal, fetch, reply
from shutdown import observe, signal


def check(binary):
    with socket.create_server((HOST, 0)) as reserve:
        address = reserve.getsockname()
    command = [binary, str(address[1]), "5000", "--watch"]
    with child(command, address[1], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
               bufsize=0) as proc, proc.stdin, ExitStack() as stack:
        observe(proc, "ready")
        peers = []
        for _ in range(8):
            peer = stack.enter_context(socket.create_connection(address, TIMEOUT))
            reader = stack.enter_context(peer.makefile("rb"))
            peer.sendall(fetch(b"/probe"))
            reply(reader, {"status": 200, "length": 2, "data": "ok"})
            peers.append((peer, reader))

        # Allow the guard to return to its quiet polling interval. Each
        # "entered" proves one more worker is blocked until we release it.
        time.sleep(.05)
        for peer, _ in peers[:-1]:
            peer.sendall(fetch(b"/held"))
            observe(proc, "entered")
        peer, reader = peers[-1]
        peer.sendall(fetch(b"/probe"))
        reply(reader, {"status": 200, "length": 2, "data": "ok"})

        signal(proc, "stop")
        observe(proc, "draining")
        signal(proc, "release")
        for _, reader in peers[:-1]:
            reply(reader, {"status": 200, "length": 4, "data": "done"})
        observe(proc, "stopped Drained 0")
        signal(proc, "restart")
        observe(proc, "ready")
        signal(proc, "stop")
        observe(proc, "stopped Drained 0")
        equal(proc.wait(timeout=TIMEOUT), 0, "adapter exit")
    print("C17 served a reused connection with seven handlers held and drained all seven")


if __name__ == "__main__":
    check(sys.argv[1])
