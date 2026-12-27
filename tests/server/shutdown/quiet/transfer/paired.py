"""Compare real adapters under the same competing stop schedules (#339)."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path

from tests.library.outcomes import stopping_reply, stopping_upload

MODES = ("--outcomes-buffered", "--outcomes")
CASES = {"upload": stopping_upload, "reply": stopping_reply}


def check(job):
    label, binary, mode, case = job
    row = dict(build=label, mode=mode, case=case)
    try:
        count = CASES[case]([str(binary.resolve()), mode])
    except BrokenPipeError:
        return dict(row, status="broken pipe")
    except AssertionError as error:
        known = {"closed after b''": "early EOF", "the reply is not whole": "wrong body"}
        if str(error) not in known:
            raise
        return dict(row, status=known[str(error)])
    assert count == (1 if case == "upload" else 2)
    return dict(row, status="ok")


def run(before, after, rounds):
    builds = {"before": before, "after": after}
    hashes = {label: hashlib.sha256(path.read_bytes()).hexdigest() for label, path in builds.items()}
    if hashes["before"] == hashes["after"]:
        raise ValueError("expected distinct adapter builds")
    jobs = [(label, path, mode, case) for label, path in builds.items() for mode in MODES for case in CASES]
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        for index in range(rounds):
            for row in pool.map(check, reversed(jobs) if index % 2 else jobs):
                yield dict(round=index + 1, sha256=hashes[row["build"]], **row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--rounds", type=int, default=10)
    args = parser.parse_args()
    if not __debug__ or args.rounds < 1:
        parser.error("requires assertions and at least one round")
    failed = False
    for row in run(args.before, args.after, args.rounds):
        print(json.dumps(row), flush=True)
        failed |= row["status"] != "ok"
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
