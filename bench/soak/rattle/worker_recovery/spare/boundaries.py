"""Exercise split writes and pipelined successors with both native collectors."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import socket
import subprocess

from bench.soak import run
from conformance.run import HOST, TIMEOUT, child, equal, reply
from ..room.eight.refund.parked import capture as credit

CUTS = (8192, 16384, 65536, 98304, 131072)


def check(binary):
    pin = credit.pins("Rattle", binary)
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    command = [str(binary.resolve()), str(port), "1", str(run.LARGEST)]
    checked = 0
    with child(command, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        with ExitStack() as stack:
            sock, reader = credit.connect(stack, port, proc)
            observer = credit.connect(stack, port, proc)
            for chunked in (False, True):
                for edge in CUTS:
                    for cut in (edge - 1, edge, edge + 1):
                        body = run.PATTERN[:cut + 65536]
                        size = len(body)
                        header = (b"Transfer-Encoding: chunked" if chunked
                                  else b"Content-Length: %d" % size)
                        sock.sendall(credit.POST % header)
                        reply(reader, {"status": 100})
                        prefix = b"%x\r\n" % size if chunked else b""
                        sock.sendall(prefix + body[:cut])
                        # A different connection must be served before the tail
                        # is available. TCP may split or coalesce the first write.
                        remaining = 0 if chunked else run.LARGEST - size
                        equal(credit.available(observer), remaining, "held credit")
                        end = b"\r\n0\r\n\r\n" if chunked else b""
                        sock.sendall(body[cut:] + end + credit.FREE)
                        result = b"%d %d" % (size, run.checksum(body))
                        reply(reader, {"status": 200, "length": len(result)}, result)
                        free = str(run.LARGEST).encode()
                        reply(reader, {"status": 200, "length": len(free)}, free)
                        checked += 1
            sock.shutdown(socket.SHUT_WR)
            equal(reader.read(1), b"", "successor EOF")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "exit")
        equal(proc.stdout.read(), b"stopped\n", "drain")
    equal(credit.pins("Rattle", binary), pin, "changed native binary")
    print(pin[0], checked, "split uploads and pipelined successors passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="+")
    for binary in parser.parse_args().binary:
        check(binary)
