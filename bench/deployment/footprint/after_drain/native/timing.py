"""Repeat the JIT accept schedule on Native AOT, retaining the server through drain."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

from ... import run
from ...accepts import timing
from ..capture import wait


def measure(root, batch, case, arm):
    app = root / {"base": "stock", "repeat": "stock", "four": "clear"}[arm] / "Store"
    digest = sha256(app.read_bytes()).hexdigest()
    driver = root / "close" if case == "close" else root
    peers = timing.CASES[case][1]
    with run.port_lock(run.PORT), run.child([app, str(run.PORT), "1024"]) as proc:
        first = run.ready(proc)
        with patch.dict(run.CASES, {f"{peers} open": timing.CASES[case]}), run.traffic(driver, proc, peers) as load:
            pss = run.memory(proc.pid, "smaps_rollup", "Pss")
            # Match the JIT allowance for the final redials reaching AcceptAsync.
            start = time.monotonic_ns()
            initial = sockets = run.sample(proc.pid, run.PORT)
            if case == "close":
                expected = dict(listening=1, established=peers, other=0, duplicates=0)
                while sockets != expected and time.monotonic_ns() - start < 1_000_000_000:
                    time.sleep(.01)
                    sockets = run.sample(proc.pid, run.PORT)
            run.check(sockets, peers)
            observed = time.monotonic_ns() - start

        # The traffic context has released the client's sockets and joined it.
        # Start the quiet interval only once the listener is alone again.
        wait(proc, 1)
        start = time.monotonic_ns()
        time.sleep(.25)
        quiet_ns = time.monotonic_ns() - start
        drained_pss = run.memory(proc.pid, "smaps_rollup", "Pss")
        drained = run.sample(proc.pid, run.PORT)
        run.check(drained, 0)
    return dict(batch=batch, case=case, policy=arm, build=digest, slots=1024, first=first,
                initial=initial, sockets=sockets, observationNs=observed, pss=pss, load=load,
                drained_pss=drained_pss, drained=drained, quiet_ns=quiet_ns)


if __name__ == "__main__":
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("use assertions and four CPUs")
    if any(k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("unset collector overrides")
    os.umask(0o077)
    root = Path(sys.argv[1]).resolve()
    timing.build_close(root)
    with (root / "timing.jsonl").open("x") as out:
        for case in timing.order():
            print(*case, flush=True)
            print(json.dumps(measure(root, *case), separators=(",", ":")), file=out, flush=True)
