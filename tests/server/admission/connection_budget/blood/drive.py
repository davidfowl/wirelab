"""Drive the public Blood listeners and hosted connections through the five-slot trace."""
from contextlib import ExitStack
import signal
import socket
import subprocess
import sys


def request(peer, path, close=True):
    connection = b"Connection: close\r\n" if close else b""
    peer.sendall(b"GET " + path + b" HTTP/1.1\r\nHost: x\r\n" + connection + b"\r\n")


def reply(peer):
    head = bytearray()
    while not head.endswith(b"\r\n\r\n"):
        byte = peer.recv(1)
        if not byte or len(head) >= 4096:
            raise AssertionError(f"incomplete response {head!r}")
        head.extend(byte)
    if not head.startswith(b"HTTP/1.1 204 "):
        raise AssertionError(f"expected 204, got {head!r}")


def drive(binary):
    with ExitStack() as stack:
        def connect(port):
            return stack.enter_context(socket.create_connection(("127.0.0.1", port), timeout=10))

        spare = stack.enter_context(socket.create_server(("127.0.0.1", 18773)))
        active = connect(18773)
        hosted = stack.enter_context(spare.accept()[0])
        excess = connect(18773)
        refused = stack.enter_context(spare.accept()[0])
        queued = connect(18773)
        spare.setblocking(False)
        fds = [peer.fileno() for peer in (hosted, refused, spare)]
        child = stack.enter_context(subprocess.Popen([binary, *map(str, fds)], pass_fds=fds,
                                                     text=True, stdout=subprocess.PIPE))
        stack.callback(child.kill)
        hosted.close()
        refused.close()

        def mark(name, expected, tick):
            fields = child.stdout.readline().split()
            if len(fields) != 2 or fields[0] != name:
                raise AssertionError(f"expected {name}, got {fields}")
            free = int(fields[1])
            if free != expected:
                raise AssertionError(f"{name} expected {expected} free slots, got {free}")
            print(f"  {name}({free}) {tick}")

        print('trace "connection budget"\n  from scenario 1 seed 0\n'
              '  observes first, second, hosted, refused, draining, cancelled, shortfall, stopped, finished, failed_bind\n'
              '  expect holds')
        mark("first", 3, 1)
        first = connect(18771)
        request(first, b"/held")
        mark("second", 1, 2)
        second = connect(18772)
        request(second, b"/")
        reply(second)
        request(active, b"/hosted", close=False)
        reply(active)
        mark("hosted", 0, 3)
        mark("refused", 0, 4)
        if excess.recv(1):
            raise AssertionError("the refused hosted descriptor sent a reply")
        mark("draining", 0, 5)
        active.close()
        mark("cancelled", 1, 6)
        mark("shortfall", 1, 7)
        with spare.accept()[0] as peer:
            if peer.getpeername() != queued.getsockname():
                raise AssertionError("the inherited listener consumed the queued peer")
        mark("stopped", 3, 8)
        reply(first)
        mark("finished", 5, 9)
        mark("failed_bind", 5, 10)
        if child.wait(timeout=10) or child.stdout.read():
            raise AssertionError("unexpected end of probe")


if __name__ == "__main__":
    def timeout(*_):
        raise TimeoutError("Blood connection budget probe stalled")

    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(20)
    drive(sys.argv[1])
