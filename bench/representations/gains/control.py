"""Alternate short bursts across two warm processes. Compare A/A with A/B."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from functools import partial
from pathlib import Path
import sys

from .run import CASES, fields, listener, mixed, run, summarize, writer

CASES_TO_TIME = ("small", "one", "large", "mixed")
PORTS = (19659, 19660)


def compare(root, engine, identical):
    fields()
    out = writer()
    signatures = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        mix = partial(mixed, clients=pool, drive=run.drive, names=list(CASES))
        for pair in range(6):
            versions = ("before", "after")[::1 if pair % 2 == 0 else -1]
            order = CASES_TO_TIME[pair % 4:] + CASES_TO_TIME[:pair % 4]
            with ExitStack() as stack:
                servers = []
                for port, version in zip(PORTS, versions, strict=True):
                    build = root / ("before" if identical else version)
                    servers.append(stack.enter_context(listener(run.server, build, engine, port)))
                    run.PORT = port
                    for case in order:
                        drive = mix if case == "mixed" else run.drive
                        _, signature = drive(case, 16)
                        assert signatures.setdefault(case, signature) == signature
                clocks = [run.process_clock(s.pid) for s in servers]
                for case in order:
                    drive = mix if case == "mixed" else run.drive
                    warm = [run.memory(s.pid, "smaps_rollup", "Rss") for s in servers]
                    elapsed = [0, 0]
                    samples = [[], []]
                    # Wait for both client threads before switching the port.
                    for i in (0, 1, 1, 0) * 4:
                        run.PORT = PORTS[i]
                        start = clocks[i]()
                        times, signature = drive(case, 8)
                        elapsed[i] += clocks[i]() - start
                        assert signature == signatures[case]
                        samples[i].extend(times)
                    for i, version in enumerate(versions):
                        row = summarize(servers[i], warm[i], elapsed[i], samples[i], 64, signatures[case])
                        out.writerow([pair, engine, case, version, *row])
                    sys.stdout.flush()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("engine", choices=["csharp", "blood", "rust", "native"])
    cli.add_argument("--identical", action="store_true", help="run the before executable on both ports")
    args = cli.parse_args()
    if not __debug__:
        cli.error("enable assertions")
    compare(args.root, args.engine, args.identical)
