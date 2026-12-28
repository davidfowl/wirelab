"""Rattle gives the memory of large messages back while others go on (#257, #4).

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

UPLOADS, FEW = 8, 4
BODY = b"x" * (4 << 20)
# The allocator keeps blocks of this size too, and cannot use those of BODY for it.
SMALLER = BODY[:300_000]
# Pages of the program itself and of its small blocks, touched by the traffic.
SPARE_KIB = 6 << 10
REST = 2


def resident(process):
    line = next(it for it in Path(f"/proc/{process.pid}/status").read_text().splitlines() if it.startswith("VmRSS"))
    return int(line.split()[1])


def upload(peer, body=BODY):
    peer.sendall(request(b"POST", b"/echo", b"Content-Length: %d\r\n" % len(body)) + body)
    answered(peer, 20, body)


def burst(peers):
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
        # The peers go quiet and another client goes on. Then they go on
        # themselves. Then new clients upload, so there is always a recent
        # large message.
        def newcomer():
            peer = connect(port)
            upload(peer, SMALLER)
            close([peer])
        steps = {"quiet": lambda: get(other), "small requests": lambda: [get(peer) for peer in peers],
                 "new uploads": newcomer}
        rests = {}
        for name, step in steps.items():
            limit = time.monotonic() + REST
            while time.monotonic() < limit:
                step()
                time.sleep(.05)
            rests[name] = resident(process)
            # The server still takes the same burst.
            burst(peers)
        close([*peers, other])
        # Few clients each keep a worker between their requests.
        time.sleep(REST)
        with ThreadPoolExecutor(FEW) as pool:
            few = [connect(port) for _ in range(FEW)]
            burst(few)
            end = time.monotonic() + REST
            def go_on(peer):
                while time.monotonic() < end:
                    get(peer)
                    time.sleep(.05)
            going = [pool.submit(go_on, peer) for peer in few]
            time.sleep(REST - .5)
            rests["few clients that stay"] = resident(process)
            for one in going:
                one.result()
        close(few)
        assert max(rests.values()) < start + SPARE_KIB, (
            f"KiB after {REST} s each: {rests}, {start} before the uploads, {most} after the last")
    print(f"rattle large_messages: {start} KiB before, {most} after a burst, then {rests}")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    check()
