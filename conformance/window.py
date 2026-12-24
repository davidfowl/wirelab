"""Exercise a single-request client with exact transport read widths."""
import json
from pathlib import Path
import subprocess
import sys

CASES = Path(__file__).with_name("cases.json")


def vectors():
    return json.loads(CASES.read_text())["cases"]


def schedules(cases=None):
    for case in vectors() if cases is None else cases:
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


def endings(cases=None):
    """Offer the same prefix with two distinguishable results on the next read."""
    for case in vectors() if cases is None else cases:
        if not case["id"].startswith("eof."):
            continue
        head = case["head"].encode("latin1")
        reply = head + case["encoded"].encode("latin1")
        mode = case["boundary"]
        for cut in range(len(reply) + 1):
            data = reply[:cut].hex() or "-"
            for end in ("fin", "error"):
                explicit = mode != "eof" and cut == len(reply)
                by_close = mode == "eof" and end == "fin" and cut >= len(head)
                result = "failed -"
                if explicit or by_close:
                    body = (reply[len(head):cut] if by_close else case["decoded"].encode("latin1"))
                    result = f"{case['status']} {body.hex() or '-'}"
                state = "ready" if explicit and mode == "persistent" else "refused"
                observed = "unread" if explicit else end
                for width in ([1, cut] if cut > 1 else [1]):
                    label = f"{case['id']} cut={cut} end={end} width={width}"
                    row = f"{case['method']} {width} {data} {end}\n"
                    yield label, row, f"{result} {cut} {state} {observed}"


def check(command, *, terminal=False, source=None):
    cases = list(endings(source) if terminal else schedules(source))
    if not cases:
        raise ValueError("no controlled read cases")
    data = "".join(row for _, row, _ in cases).encode("ascii")
    result = subprocess.run(command, input=data, stdout=subprocess.PIPE, check=True, timeout=60)
    lines = result.stdout.decode("ascii").splitlines()
    if len(lines) != len(cases):
        raise ValueError(f"expected {len(cases)} observations, got {len(lines)}")
    for (label, _, expected), actual in zip(cases, lines, strict=True):
        if actual != expected:
            raise ValueError(f"{label}: expected {expected!r}, got {actual!r}")
    return len(cases)


if __name__ == "__main__":
    args = sys.argv[1:]
    terminal = args[:1] == ["--endings"]
    if terminal:
        args = args[1:]
    if len(args) < 2 or args[0] != "--":
        sys.exit("usage: python conformance/window.py [--endings] -- COMMAND [ARGS ...]")
    count = check(args[1:], terminal=terminal)
    print(f"Passed {count} controlled read schedules.")
