"""Exercise a single-request client with exact transport read widths."""
import json
from pathlib import Path
import subprocess
import sys

CASES = Path(__file__).with_name("cases.json")


def schedules():
    for case in json.loads(CASES.read_text())["cases"]:
        if not case["id"].startswith("eof.") or case["boundary"] == "eof":
            continue
        reply = (case["head"] + case["encoded"]).encode("latin1")
        body = case["decoded"].encode("latin1").hex() or "-"
        # One extra byte suffices. No complete second response is available
        # and there is no second outstanding request to receive it.
        for extra in (b"", b"H"):
            data = reply + extra
            for width in range(1, len(data) + 1):
                fetched = min(len(data), ((len(reply) + width - 1) // width) * width)
                ready = case["boundary"] == "persistent" and fetched == len(reply)
                label = f"{case['id']} extra={len(extra)} width={width}"
                row = f"{case['method']} {width} {data.hex()}\n"
                result = f"{case['status']} {body} {fetched} {'ready' if ready else 'refused'}"
                yield label, row, result


def check(command):
    cases = list(schedules())
    if not cases:
        raise ValueError("no self-delimited cases")
    data = "".join(row for _, row, _ in cases).encode("ascii")
    result = subprocess.run(command, input=data, stdout=subprocess.PIPE, check=True, timeout=60)
    lines = result.stdout.decode("ascii").splitlines()
    if len(lines) != len(cases):
        raise ValueError(f"expected {len(cases)} observations, got {len(lines)}")
    for (label, _, expected), actual in zip(cases, lines, strict=True):
        if actual != expected:
            raise ValueError(f"{label}: expected {expected!r}, got {actual!r}")
    print(f"Passed {len(cases)} controlled read schedules.")


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] != "--":
        sys.exit("usage: python conformance/window.py -- COMMAND [ARGS ...]")
    check(sys.argv[2:])
