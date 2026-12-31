"""The store resets a large reply that nobody takes, at the default write deadline (#436).

live_cut.py covers a stream. The store ships with every release and sends large
stored replies. The deadline is 30 s, so all stores wait at the same time. Run
`python tools/netns.py python -m tests.library.store_cut` after building them."""
from concurrent.futures import ThreadPoolExecutor
import sys
import time

from tests.interop import server
from tests.library.cut_replies import gone
from tests.library.duplex import kernel
from tests.library.slow_replies import LARGE, STORES, connect, exchange, request

WRITE_SECONDS = 30  # ServerOptions in all three
STORES = {"csharp": (["dotnet", "comparison/boundary/csharp/bin/Release/net11.0/Store.dll"], 18109), **STORES}


def abandoned(name):
    command, port = STORES[name]
    with server([*command, str(port)], port):
        with connect(port) as peer:
            exchange(peer, b"PUT", b"/large", LARGE, 201, b"")
        with connect(port, 4096) as peer:
            start = time.monotonic()
            peer.sendall(request(b"GET", b"/large"))
            time.sleep(1)
            mine = peer.getsockname()[1]
            assert (held := kernel(port, mine)) and held[1], f"nothing waited in the kernel: {held}"
            time.sleep(max(0, WRITE_SECONDS - (time.monotonic() - start)))
            return gone(port, peer, held[1])


def attempt(name):
    try:
        return f"{name}: {abandoned(name)}", True
    except AssertionError as error:
        return f"{name}: FAILED {error}", False


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    with ThreadPoolExecutor() as pool:
        results = list(pool.map(attempt, sys.argv[1:] or STORES))
    print("\n".join(line for line, _ in results))
    sys.exit(not all(passed for _, passed in results))
