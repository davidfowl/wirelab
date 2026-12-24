"""Count Linux socket calls separately from timed Rattle streaming trials."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys
import tempfile

from conformance.run import CASES, HOST, server as exchange
from tests.interop import server
from tests.library.handlers import APPS


def count(binary, case, pairs):
    image = binary.read_bytes()
    if binary.with_suffix(".verdict").read_bytes() != image:
        raise ValueError(f"{binary} differs from its native verdict")
    port = APPS["rattle"][1]
    with tempfile.TemporaryDirectory() as work:
        log = Path(work) / "calls"
        # -D leaves the server as the child whose lifetime the harness owns.
        # Only count calls from this test process and its threads.
        args = ["strace", "-D", "-f", "-qq", "-s", "0", "-o", str(log),
                "-e", "trace=sendto,sendmsg,setsockopt", str(binary.resolve()), str(port)]
        with server(args, port):
            for _ in range(pairs):
                if list(exchange(case, (HOST, port))) != ["split at body byte 0"]:
                    raise RuntimeError("unexpected stream schedule")
        text = log.read_text()
    scalar, vector = text.count("sendto("), text.count("sendmsg(")
    timeouts = text.count("SO_SNDTIMEO")
    if scalar + vector < pairs or timeouts < pairs:
        raise ValueError("missing socket calls in strace output")
    return dict(case=case["id"], sha256=hashlib.sha256(image).hexdigest(), pairs=pairs,
                sendto=scalar, sendmsg=vector, send_timeouts=timeouts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="earlier native handler_checks with adjacent verdict")
    parser.add_argument("--after", type=Path, default=Path(APPS["rattle"][0][0]))
    parser.add_argument("--pairs", type=int, default=10)
    args = parser.parse_args()
    if not __debug__ or args.pairs < 1:
        parser.error("use positive pair counts and enable assertions")
    cases = {case["id"]: case for case in json.loads(CASES.read_text())["cases"]}
    writer = None
    for key in ("stream.fixed", "stream.chunked", "stream.tail"):
        for label, path in (("before", args.before), ("after", args.after)):
            row = dict(server=label, **count(path, cases[key], args.pairs))
            if writer is None:
                writer = csv.DictWriter(sys.stdout, list(row), lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)


if __name__ == "__main__":
    main()
