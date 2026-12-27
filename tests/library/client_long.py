"""Read long replies with a length through all three clients, with scripted reads.

Each client reads such a reply straight into its body and leaves the last bytes to its
ordinary buffer. Vary where each read ends, cut the reply short, and send one byte too
many (RFC 9112 sections 6.3, 9.2 and 9.3). A length that never arrives must not take memory.

usage: python -m tests.library.client_long [csharp|blood|rattle ...]"""
from pathlib import Path
import subprocess
import sys

from tests.library import clients

LENGTHS = 8192, 8193, 12289, 16385, 40000, 65536, 100_003, 300_000
WIDTHS = 1, 977, 4096, 8191, 8192, 32768, 1 << 20
PROMISE, SPARE = 16 << 20, 4 << 20


def reply(length, sent):
    body = bytes((i * 31 + (i >> 8)) & 255 for i in range(sent))
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % length, body


def cases():
    for length in LENGTHS:
        for width in WIDTHS:
            for change in (0, -1, -length // 2, 1):
                yield length, width, change


def check(name, length, width, change, answer):
    head, body = reply(length, length + change)
    label = f"{name}, length {length}, width {width}, change {change}"
    total = len(head) + len(body)
    if change < 0:
        assert answer == f"failed - {total} refused", f"{label}: accepted a cut reply: {answer[:60]}"
        return
    status, got, fetched, state = answer.split()
    assert (status, got) == ("200", body[:length].hex()), f"{label}: wrong body after {status}"
    # The extra byte may stay unseen only if a read ended just before it.
    seen = int(fetched) == total
    assert seen or int(fetched) == total - 1, f"{label}: fetched {fetched} of {total}"
    assert state == ("ready" if change == 0 or not seen else "refused"), f"{label}: {state} after {fetched} of {total}"
    assert seen or width < total, f"{label}: left the extra byte unread"


def peak(command, rows):
    """The largest resident memory in bytes after the client answered each row."""
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        for row in rows:
            process.stdin.write(row)
            process.stdin.flush()
            answer = process.stdout.readline()
            assert answer.startswith("failed - "), answer[:60]
        status = Path(f"/proc/{process.pid}/status").read_text()
        process.stdin.close()
        assert process.wait(10) == 0
    return int(status.split("VmHWM:")[1].split()[0]) * 1024


def run(name, command):
    command = [*command, "--window"]
    rows = []
    for length, width, change in cases():
        head, body = reply(length, length + change)
        rows.append(f"GET {width} {(head + body).hex()}\n")
    done = subprocess.run(command, input="".join(rows), stdout=subprocess.PIPE, text=True, timeout=120)
    answers = done.stdout.splitlines()
    for case, answer in zip(cases(), answers):
        check(name, *case, answer)
    assert done.returncode == 0 and len(answers) == len(rows), f"{name}: {len(answers)} of {len(rows)} answers, exit {done.returncode}"
    for sent in (1, 9000):
        # The same bytes with an honest length show what the program itself needs.
        few, many = (peak(command, [f"GET 8192 {b''.join(reply(length, sent)).hex()}\n"]) for length in (sent + 1, PROMISE))
        assert many - few < SPARE, f"{name}: a promise of 16 MiB with {sent} bytes sent took {(many - few) >> 10} KiB"
    print(name, len(rows), "long replies and 2 empty promises passed")


if __name__ == "__main__":
    for library in sys.argv[1:] or clients.STREAMING:
        run(library, clients.STREAMING[library])
