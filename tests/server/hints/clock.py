"""Replay Blood hint failures and a changed final deadline on a virtual clock."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[3]
HINT_A = b"HTTP/1.1 103 Early Hints\r\nLink: </a>; rel=preload\r\n\r\n"
HINTS = HINT_A + HINT_A.replace(b"</a>", b"</b>")
DATE = b"Date: Thu, 01 Jan 1970 00:00:00 GMT\r\n"
FIRST = HINTS + b"HTTP/1.1 200 OK\r\n" + DATE + b"Content-Length: 3\r\n\r\nabc"
LEGACY = b"HTTP/1.1 200 OK\r\n" + DATE + b"Connection: close\r\nContent-Length: 3\r\n\r\nabc"
LEGACY_END = len(LEGACY) + 2
LEGACY_ROOM = f"{len(HINTS) + LEGACY_END + 1} - 0 legacy"
REFUSAL = HINTS + b"HTTP/1.1 500 \r\n" + DATE + b"Connection: close\r\nContent-Length: 0\r\n\r\n"
REFUSED_AT = len(REFUSAL) + 2
RESTART = HINT_A.replace(b"</a>", b"</c>")
NEXT = b"HTTP/1.1 204 \r\n" + DATE + b"Connection: close\r\n\r\n"
# One millisecond per accepted byte, plus one for each of the two continuations.
END = len(FIRST) + 2
SUCCESS = f"true {(FIRST + NEXT).hex()} 2 2 4 Completed Completed"


def failure(prefix, callbacks, flushes, cause="TransportFailed"):
    return f"false {prefix.hex() or '-'} 1 {callbacks} {flushes} {cause}"


def schedules():
    # Two suppressed proposals spend two ticks, with no wire bytes or
    # flushes. At equality the last continuation cannot start output.
    yield "1 - 0 legacy", failure(b"", 1, 0, "ResponseTimeout")
    yield "2 - 0 legacy", failure(b"", 2, 0, "ResponseTimeout")
    yield f"{LEGACY_END} - 0 legacy", failure(LEGACY, 2, 0, "ResponseTimeout")
    for row in (f"{LEGACY_END + 1} - 0 legacy", LEGACY_ROOM):
        yield row, f"true {LEGACY.hex()} 1 2 1 Completed"
    yield f"{END + 1} - 0", SUCCESS
    yield f"{END + 1} - 0 restart", f"true {(FIRST + RESTART + NEXT).hex()} 2 3 5 Completed Completed"
    # The failed callback already recorded ApplicationFailed. An expired
    # closing write never flushes and must not record a second outcome.
    yield f"{REFUSED_AT} - 0 refuse", failure(REFUSAL, 2, 2, "ApplicationFailed")
    yield f"{REFUSED_AT + 1} - 0 refuse", f"true {REFUSAL.hex()} 1 2 3 ApplicationFailed"
    for cut in range(len(FIRST)):
        flushed = int(cut >= len(HINT_A)) + int(cut >= len(HINTS))
        yield f"{END + 1} {cut} 0", failure(FIRST[:cut], flushed, flushed)
    for index, prefix in enumerate((HINT_A, HINTS, FIRST), start=1):
        yield f"{END + 1} - {index}", failure(prefix, min(index - 1, 2), index)
    # A write that finishes at equality may have delivered all its bytes.
    # No new flush, callback or successor is then allowed.
    for index, prefix in enumerate((HINT_A, HINTS)):
        yield f"{len(prefix) + index} - 0", failure(prefix, index, index, "ResponseTimeout")
        yield f"{len(prefix) + index + 1} - 0", failure(prefix, index + 1, index + 1, "ResponseTimeout")
    yield f"{END - 1} - 0", failure(FIRST[:-1], 2, 2, "ResponseTimeout")
    yield f"{END} - 0", failure(FIRST, 2, 2, "ResponseTimeout")


def run(app, cases):
    subprocess.run(["blood", "build", "-o", "checks"], cwd=app, timeout=300, check=True)
    result = subprocess.run([app / "checks", "--hint-clock"], cwd=app, text=True,
                            input="".join(row + "\n" for row, _ in cases),
                            stdout=subprocess.PIPE, timeout=60, check=True)
    for (row, expected), observed in zip(cases, result.stdout.splitlines(), strict=True):
        if expected != observed:
            raise ValueError(f"deadline, cut, flush = {row}\nexpected {expected}\nobserved {observed}")


def change(path, old, new):
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError(f"Expected one {old} in {path}")
    path.write_text(source.replace(old, new))


def check(work):
    # Reuse the test application's virtual Net, Clock and observation types.
    # Leave its normal build and all library sources untouched.
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    app = work / "tests/library/blood"
    for dest in (work / "src/blood", app):
        dest.mkdir(parents=True)
        for src in (ROOT / dest.relative_to(work)).glob("*.blood"):
            if src.is_file():
                shutil.copy(src, dest)
    shutil.copy(Path(__file__).with_suffix(".blood"), app)
    change(app / "main.blood", "let args = std.os.args()", """let args = std.os.args()
        if args.len() == 1 && args[0] == "--hint-clock" { hint_clock()?; return 0 }""")
    cases = list(schedules())
    run(app, cases)
    print(f"Blood passed {len(cases)} schedules including all {len(FIRST)} byte cuts.", flush=True)

    # Change both final paths, keeping the original hint clock in place.
    select = "hint_until ?? deadline(options.write_timeout_ms)"
    source = work / "src/blood/application.blood"
    original = source.read_text()
    if original.count(select) != 2:
        raise ValueError("Expected shared clocks for both success and refusal")
    source.write_text(original.replace(select, select.replace("hint_until ?? ", "")))
    run(app, [(f"{END} - 0", SUCCESS),
              (f"{REFUSED_AT} - 0 refuse", f"true {REFUSAL.hex()} 1 2 3 ApplicationFailed")])
    print("Resetting the deadline incorrectly served the queued request and flushed the 500 at equality.")

    # The extracted guard trusts the caller to pass the right version.
    # Force a false legacy flag there, leaving send_hints itself intact.
    source.write_text(original)
    change(source, "let legacy = req.invitation == LEGACY_PEER", "let legacy = false")
    run(app, [(LEGACY_ROOM, f"true {(HINTS + LEGACY).hex()} 1 2 3 Completed")])
    print("Forcing the wrong version sent both forbidden hints to HTTP/1.0.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder))
