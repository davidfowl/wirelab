"""Check the recorded --Os experiment or capture a new one beside its binaries."""
import argparse
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from bench.csharp.lazy_send import report as costs
from .. import check, report as prompt, run

HERE = Path(__file__).parent
DIGEST = "4d90d634a75181c19cbbba6db04db5dd2a968e3e316a981430765cca81113bf2"
LABELS = {"direct": "default", "shipping": "size", "copy": "default copy", "nginx": "nginx"}


def replay(folder=None):
    if folder:
        rows = check.verify(folder, same_library=True)
    else:
        path = HERE / "trials.jsonl"
        pins, rows = prompt.turnover.base.read(path)
        prompt.require(sha256(path.read_bytes()).hexdigest() == DIGEST, "recording changed")
        expected = dict(prompt.ARCHIVE)
        for line in (HERE / "builds.sha256").read_text().splitlines():
            digest, name = line.split()
            prompt.require(name.startswith(("direct/", "copy/", "shipping/")), "unexpected build")
            expected[name] = digest
        with patch.object(prompt, "ARCHIVE", expected):
            prompt.check(pins, rows, same_library=True)
    print("direct and copy = default, shipping = size")
    passed = prompt.evaluate(rows)
    with patch.dict(costs.ARMS, LABELS):
        timing = costs.summary(rows)
    for name, ok in timing.items():
        print("PASS" if ok else "MISS", name)
    return passed and all(timing.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--require-targets", action="store_true")
    args = parser.parse_args()
    if args.capture:
        if not args.folder:
            parser.error("--capture needs a build directory")
        run.capture(args.folder.resolve(), same_library=True)
    if not replay(args.folder.resolve() if args.folder else None) and args.require_targets:
        raise SystemExit(1)
