"""Two client threads sharing one server. Each connection carries 64 checked exchanges."""
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import hashlib
import sys

from .run import configure, run


def mixed(case, rounds, *, clients, drive, names):
    assert case == "mixed" and rounds % len(names) == 0
    times = []
    signatures = {}
    order = names * (rounds // len(names))
    for name, (samples, signature) in zip(order, clients.map(partial(drive, rounds=1), order), strict=True):
        assert signatures.setdefault(name, signature) == signature
        times.extend(samples)
    return times, hashlib.sha256(repr(signatures).encode()).hexdigest()[:16]


if __name__ == "__main__":
    configure()
    names = ["wide", "small", "one", "absent", "fixed", "echo", "large", "many"]
    assert set(names) == set(run.CASES)
    with ThreadPoolExecutor(max_workers=2) as clients:
        run.drive = partial(mixed, clients=clients, drive=run.drive, names=names)
        run.CASES["mixed"] = b""
        run.PORT = 19658
        if "--cases" not in sys.argv:
            sys.argv.extend(["--cases", "mixed"])
        run.main()
