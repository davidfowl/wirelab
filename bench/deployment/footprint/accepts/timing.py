"""Counter-free store, one fresh process per entry. No diagnostic tools."""
from itertools import permutations
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

from bench.deployment.smallest.client import source
from .. import run


CASES = {"four": (3, 4, 150_000, 40_000), "many": (3, 1000, 150_000, 40_000),
         "close": (3, 4, 10_000, 4_000)}


def build_close(work):
    # Only change the request. Require a new socket after every timed GET.
    original = source()
    marker = r'+ port + "\r\n\r\n")'
    if original.count(marker) != 1:
        raise ValueError("review request construction")
    folder = work / "close"
    folder.mkdir()
    path = folder / "main.go"
    path.write_text(original.replace(marker, r'+ port + "\r\nConnection: close\r\n\r\n")'))
    subprocess.run(["go", "build", "-o", folder / "load", path], check=True)


def order():
    cases = list(CASES)
    for batch, policies in enumerate(permutations(("base", "four", "repeat")), 1):
        for case in (cases if batch % 2 else reversed(cases)):
            for arm in policies:
                yield batch, case, arm


def measure(work, batch, case, arm):
    folder = work / ("base" if arm == "repeat" else arm)
    app = folder / "jit-stock/Store.dll"
    files = [app, app.with_name("Http11.dll"), app.with_suffix(".runtimeconfig.json")]
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in files)).hexdigest()
    driver = work / "close" if case == "close" else work
    peers = CASES[case][1]
    with run.port_lock(run.PORT), run.child(["dotnet", app, str(run.PORT), "1024"]) as proc:
        first = run.ready(proc)
        with patch.dict(run.CASES, {f"{peers} open": CASES[case]}), run.traffic(driver, proc, peers) as load:
            pss = run.memory(proc.pid, "smaps_rollup", "Pss")
            # The timed close workload redials at the end. A completed
            # handshake need not have reached AcceptAsync when we sample.
            start = time.monotonic_ns()
            initial = sockets = run.sample(proc.pid, run.PORT)
            if case == "close":
                expected = dict(listening=1, established=peers, other=0, duplicates=0)
                while sockets != expected and time.monotonic_ns() - start < 1_000_000_000:
                    time.sleep(.01)
                    sockets = run.sample(proc.pid, run.PORT)
            run.check(sockets, peers)
            observed = time.monotonic_ns() - start
    return dict(batch=batch, case=case, policy=arm, build=digest, slots=1024, first=first,
                initial=initial, sockets=sockets, observationNs=observed, pss=pss, load=load)


if __name__ == "__main__":
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("use assertions and four CPUs")
    if any(k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("unset collector overrides")
    root = Path(sys.argv[1]).resolve()
    build_close(root)
    with (root / "timing.jsonl").open("x") as out:
        for case in order():
            print(*case, flush=True)
            print(json.dumps(measure(root, *case), separators=(",", ":")), file=out, flush=True)
