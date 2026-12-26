"""Test the same body and endpoint with different Content-Length spellings."""
import argparse
from functools import partial
from pathlib import Path

from bench.representations.segments.run import CASES, allocation, fields, pinned, run


def configure():
    fields()
    run.PORT = 19686
    fixed = run.CASES["fixed"]
    assert fixed.count(b"Length: 3") == 1
    for name, padding in (("medium", 7), ("padded", 1024)):
        run.FIXED_PATHS[name] = b"/echo"
        run.CASES[name] = fixed.replace(b"Length: 3", b"Length: " + b"0" * padding + b"3")
    CASES["serial"] = ["fixed", "medium", "padded", "small", "echo"]


def tiered(server, *args, env, **kwargs):
    return server(*args, env=dict(env, DOTNET_TieredCompilation="1"), **kwargs)


def warm(drive, case, rounds):
    # once.run.measure calls drive(case, 16) once before taking the CPU sample.
    return drive(case, 256 if rounds == 16 else rounds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("mode", choices=["serial", "alloc", "tiered"])
    parser.add_argument("--server-cpu", type=int)
    parser.add_argument("--rounds", type=int, default=64)
    args = parser.parse_args()
    if not __debug__ or args.rounds < 1:
        parser.error("use assertions and positive counts")
    configure()
    if args.server_cpu is not None:
        run.server = partial(pinned, run.server, args.server_cpu)
    if args.mode == "alloc":
        allocation(args.output)
    else:
        cases = CASES["serial"]
        if args.mode == "tiered":
            if args.rounds == 16:
                parser.error("16 rounds is reserved for the warmup")
            run.server = partial(tiered, run.server)
            run.drive = partial(warm, run.drive)
            cases = ["fixed", "padded", "small"]
        run.compare(args.output / "before", args.output / "after", ["csharp"],
                    cases, 6, args.rounds)
