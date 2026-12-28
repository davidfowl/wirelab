"""Recheck the existing EOF cases on each ordinary Native AOT executable."""
from pathlib import Path
import sys

from ..first_fill.checked.native import check
from ..projected_store.control import check as store_check
from ..run import PORT, child, port_lock, ready, store


def main(root):
    if not __debug__ or PORT != check.baseline.PORT:
        raise ValueError("enable assertions and use the requested port")
    cases = list(check.cuts())
    for variant in ("stock", "projected", "combined"):
        binary = root / (variant + "-ordinary/app/Store")
        store_check(binary)
        with port_lock(PORT), child([binary, str(PORT), "1024"]) as proc:
            ready(proc)
            store(PORT, check.BODY)
            for case in cases:
                check.probe(PORT, *case)
            if proc.poll() is not None:
                raise ValueError("server exited")
        print(variant, len(cases), "EOF cases passed", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
