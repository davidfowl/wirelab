"""The store resets a large reply that nobody takes, at the default write deadline (#436).

live_cut.py covers a stream. The store ships with every release and sends large
replies from memory or from a file. The deadline is 30 s, so all stores wait at the same time. Run
`python tools/netns.py python -m tests.library.store_cut` after building them."""
from concurrent.futures import ThreadPoolExecutor
from itertools import product
import sys
import tempfile
import time

from tests.interop import server
from tests.library.cut_replies import gone
from tests.library.duplex import kernel
from tests.library.slow_replies import LARGE, STORES, connect, exchange, request

WRITE_SECONDS = 30  # ServerOptions in all three
STORES = {"csharp": (["dotnet", "comparison/boundary/csharp/bin/Release/net11.0/Store.dll"], 18109), **STORES}


def abandoned(name, content=None):
    command, port = STORES[name]
    # A port of its own, because both kinds of reply run at the same time.
    port += 10 if content else 0
    more = [*(["100"] if name == "csharp" else ["8", "100"]), content] if content else []
    with server([*command, str(port), *more], port):
        if not content:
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


def attempt(case):
    name, content = case
    label = f"{name} {'file' if content else 'memory'}"
    try:
        return f"{label}: {abandoned(name, content)}", True
    except AssertionError as error:
        return f"{label}: FAILED {error}", False


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    with tempfile.NamedTemporaryFile() as content, ThreadPoolExecutor(6) as pool:
        content.write(LARGE)
        content.flush()
        results = list(pool.map(attempt, product(sys.argv[1:] or STORES, (None, content.name))))
    print("\n".join(line for line, _ in results))
    sys.exit(not all(passed for _, passed in results))
