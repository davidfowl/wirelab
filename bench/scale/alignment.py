"""Does the address of a reply's body change what it costs to send?

    python3 -B -m bench.scale.alignment > alignment.csv

Sends a head and 1 MiB from memory to a reader on loopback, as our servers do,
and prints the CPU time the sender used. The reader asks for each reply once it
has the last one. Without that pause the kernel puts every head somewhere else
in its own page, and the address of the body alone decides nothing. Only the place of the body in its page
and the length of the head change. A server would act on this by choosing where
large bodies start, so run it on every kind of processor it matters for (#417).
"""
import mmap
import os
import random
import resource
import socket
import statistics

SIZE, REPLIES, ROUNDS = 1 << 20, 400, 5
OFFSETS = [0, 16, 32, 48, 64, 72, 80, 81, 96, 128, 256, 1024, 2048, 4032]
HEADS = [81, 160]


def reader(peer, sizes):
    room = bytearray(1 << 18)
    for length in iter(lambda: int.from_bytes(sizes.recv(8), "big"), 0):
        for _ in range(REPLIES):
            peer.sendall(b"GET")
            left = length
            while left:
                left -= peer.recv_into(room, min(left, len(room)))
    os._exit(0)


def cost(peer, sizes, pages, offset, head):
    """CPU microseconds for each reply."""
    body = memoryview(pages)[offset:offset + SIZE]
    start = resource.getrusage(resource.RUSAGE_SELF)
    sizes.sendall((len(head) + SIZE).to_bytes(8, "big"))
    for _ in range(REPLIES):
        peer.recv(3)
        sent = peer.sendmsg([head, body])
        while sent < len(head) + SIZE:
            sent += peer.send(body[sent - len(head):])
    end = resource.getrusage(resource.RUSAGE_SELF)
    return (end.ru_utime + end.ru_stime - start.ru_utime - start.ru_stime) * 1e6 / REPLIES


def main():
    pages = mmap.mmap(-1, SIZE + 8192)
    pages.write(random.randbytes(len(pages)))
    with socket.create_server(("127.0.0.1", 0)) as listener:
        peer = socket.create_connection(listener.getsockname())
        other = listener.accept()[0]
    ours, theirs = socket.socketpair()
    if os.fork() == 0:
        peer.close()
        ours.close()
        reader(other, theirs)
    other.close()
    theirs.close()
    cases = [(offset, length) for offset in OFFSETS for length in HEADS]
    found = {case: [] for case in cases}
    for round in range(ROUNDS + 1):
        random.shuffle(cases)
        for offset, length in cases:
            spent = cost(peer, sizes, pages, offset, b"h" * length)
            if round:  # the first one warms up
                found[offset, length].append(spent)
    ours.close()
    os.wait()
    print("body_offset,head_bytes,cpu_us_median,cpu_us_lowest,cpu_us_highest")
    for (offset, length), spent in sorted(found.items()):
        print(f"{offset},{length},{statistics.median(spent):.1f},{min(spent):.1f},{max(spent):.1f}")


if __name__ == "__main__":
    main()
