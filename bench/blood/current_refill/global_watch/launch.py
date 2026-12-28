"""Translate the public example CLI to the experiment's inherited listener."""
import os
import socket
import sys


def launch(binary, watches, port, per_address, capacity):
    if watches not in ("1", "2", "4") or per_address != "0" or capacity not in ("8", "24"):
        raise ValueError("unexpected listener options")
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", int(port)))
        listener.setblocking(False)
        listener.listen(128)
        copies = [listener] + [listener.dup() for _ in range(int(watches) - 1)]
        for fd in copies:
            fd.set_inheritable(True)
        os.execv(binary, [binary, capacity, *(str(fd.fileno()) for fd in copies)])


if __name__ == "__main__":
    launch(*sys.argv[1:])
