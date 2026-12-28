"""Rattle gives the memory of large messages back once they stop (#257).

Its allocator keeps freed large blocks for the next request. The rule is in
vigil/models/large_blocks.vigil. This needs the native build: rustc's
allocator has nothing to give back."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import time

from tests.interop import server
from tests.library.consumers import EXAMPLES, request
from tests.library.quiet_connections import COMMANDS, answered, close, connect, get

UPLOADS = 8
BODY = b"x" * (4 << 20)
UPLOAD = request(b"POST", b"/echo", b"Content-Length: %d\r\n" % len(BODY)) + BODY
# Pages of the program itself and of its small blocks, touched by the traffic.
SPARE_KIB = 6 << 10
REST = 2


def resident(process):
    line = next(it for it in Path(f"/proc/{process.pid}/status").read_text().splitlines() if it.startswith("VmRSS"))
    return int(line.split()[1])


def burst(peers):
    def upload(peer):
        peer.sendall(UPLOAD)
        answered(peer, 20, BODY)
    with ThreadPoolExecutor(len(peers)) as pool:
        list(pool.map(upload, peers))


def check(command=COMMANDS["rattle"]):
    port = EXAMPLES["rattle"][1]
    with server(command(str(port)), port) as process:
        peers, other = [connect(port) for _ in range(UPLOADS)], connect(port)
        for peer in peers:
            get(peer)
        start, most = resident(process), 0
        for wave in range(5):
            burst(peers)
            most = max(most, resident(process))
        # The connections stay open and small requests go on.
        limit = time.monotonic() + REST
        while time.monotonic() < limit:
            get(other)
            time.sleep(.05)
        rest = resident(process)
        assert rest < start + SPARE_KIB, f"{rest} KiB at rest, {start} before the uploads, {most} after the last"
        # The server still takes the same burst.
        burst(peers)
        close([*peers, other])
    print(f"rattle large_messages: {start} KiB before, {most} after a burst, {rest} at rest")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    check()
