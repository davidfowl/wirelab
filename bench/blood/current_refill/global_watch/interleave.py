"""Park different partial requests and verify each exact reply in reverse order."""
from argparse import ArgumentParser
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from time import sleep

from ..queue_full import Client, batch, hosted, request, require, response


def exercise(binary, digest, watches):
    require(__debug__ and sha256(binary.read_bytes()).hexdigest() == digest, "binary")
    with hosted(binary, watches, 512) as (proc, port), ExitStack() as stack:
        peers = [stack.enter_context(Client(port)) for _ in range(32)]
        bodies = [bytes([n]) * size for n, size in enumerate([3, 512, 8192, 16385] * 8)]
        paths = [b"/object-%d" % i for i in range(len(peers))]
        reads = [request(b"GET", path) for path in paths]
        tails = []
        for i, (peer, path, data) in enumerate(zip(peers, paths, bodies, strict=True)):
            head = request(b"PUT", path, b"Content-Length: %d\r\n" % len(data))
            cut = (1, len(head) - 1, len(head) + 1, len(head) + 8192)[i % 4]
            peer.peer.sendall((head + data)[:cut])
            tails.append((head + data)[cut:])
        sleep(.03)
        for i in reversed(range(len(peers))):
            peer = peers[i]
            peer.peer.sendall(tails[i] + reads[i])
            batch.keep(response(peer.reader, 201, b""))
            batch.keep(response(peer.reader, 200, bodies[i]))
        for i, peer in enumerate(peers):
            peer.peer.sendall(reads[i][:1])
        sleep(.03)
        for i in reversed(range(len(peers))):
            peer = peers[i]
            peer.peer.sendall(reads[i][1:] + reads[(i + 1) % len(peers)])
            for index in (i, (i + 1) % len(peers)):
                batch.keep(response(peer.reader, 200, bodies[index]))
        require(proc.poll() is None, "process exit")
        print(watches, len(peers), "peers", 4 * len(peers), "checked replies")
    require(sha256(binary.read_bytes()).hexdigest() == digest, "binary changed")


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path)
    p.add_argument("--sha256", required=True)
    args = p.parse_args()
    for count in (1, 2, 4):
        exercise(args.binary.resolve(), args.sha256, count)
