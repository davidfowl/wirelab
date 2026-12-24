"""Check a counted echo after two pipelined requests and HTTP Upgrade."""
import argparse
import select
import socket
import subprocess

if __package__:
    from .source import receive
else:
    from source import receive

DATA = bytes((0, 255))
TRACES = {"early": b"", "short": DATA[:1], "repeat": DATA[:1] * 2}
REPLIES = b"HTTP/1.1 204 No Content\r\n\r\n" * 2
GRANT = b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: fixture/1\r\n\r\n"
TIMEOUT = 10


def verify(expected, received):
    if received != expected:
        offset = next((i for i, (a, b) in enumerate(zip(expected, received)) if a != b),
                      min(len(expected), len(received)))
        raise ValueError(f"echo differs at offset {offset}, received {len(received)} of {len(expected)}")


def exchange(command, counted, mode):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        port = listener.getsockname()[1]
        args = [*command, "batch-upgrade", str(port)]
        if counted:
            args.append(str(len(DATA)))
        host = f" HTTP/1.1\r\nHost: localhost:{port}\r\n".encode()
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as proc:
            try:
                proc.stdin.write(DATA)
                proc.stdin.close()
                proc.stdin = None
                with listener.accept()[0] as peer:
                    peer.settimeout(TIMEOUT)
                    receive(peer, b"HEAD /1" + host + b"\r\nGET /2" + host + b"\r\n")
                    peer.sendall(REPLIES)
                    receive(peer, b"GET /handoff" + host + b"Connection: Upgrade\r\nUpgrade: fixture/1\r\n\r\n")
                    peer.sendall(GRANT)
                    receive(peer, DATA)
                    if mode == "delayed":
                        peer.sendall(DATA[:1])
                        # A bounded observation of a live socket, not a timing proof.
                        if select.select([peer], [], [], 0.2)[0]:
                            raise ValueError("FIN or excess output before last echo byte")
                        peer.sendall(DATA[1:])
                    else:
                        peer.sendall(TRACES[mode])
                    if mode in ("early", "short"):
                        peer.shutdown(socket.SHUT_WR)
                    elif peer.recv(1):
                        raise ValueError("unexpected application bytes after echo")
                out, err = proc.communicate(timeout=TIMEOUT)
                if mode in ("early", "short"):
                    if proc.returncode != 1 or b'UnexpectedEof' not in err or not TRACES[mode].startswith(out):
                        raise ValueError(f"{mode} accepted or unexpected output {out!r}")
                else:
                    if proc.returncode:
                        raise ValueError(f"{mode} adapter failed {err[:240]!r}")
                    # The adapter copies bytes. The independent observer detects
                    # a same-length substitution that a byte counter accepts.
                    if mode == "repeat":
                        verify(TRACES[mode], out)
                        try:
                            verify(DATA, out)
                        except ValueError:
                            return
                        raise ValueError("observer missed repeated byte")
                    verify(DATA, out)
            finally:
                if proc.poll() is None:
                    proc.kill()


def check(command, counted=True):
    for mode in ("delayed", *TRACES):
        exchange(command, counted, mode)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--infer-count", action="store_true", help="adapter derives length from stdin")
    parser.add_argument("command", nargs="+")
    args = parser.parse_args()
    check(args.command, not args.infer_count)
    print("Passed delayed echo and three trace replays")
