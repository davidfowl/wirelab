"""Read a paused local child's memory before, during and after a 32 MiB allocation."""
from pathlib import Path
import subprocess
import sys

CHILD = """
import mmap
print("idle", flush=True)
input()
with mmap.mmap(-1, 32 << 20, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS) as buf:
    for i in range(0, len(buf), mmap.PAGESIZE):
        buf[i] = 1
    print("resident", flush=True)
    input()
print("released", flush=True)
input()
"""


def kib(text, key):
    value, unit = next(line.split()[1:] for line in text.splitlines()
                       if line.startswith(key + ":"))
    if unit != "kB":
        raise ValueError("unexpected unit")
    return int(value)


def main():
    with subprocess.Popen([sys.executable, "-B", "-c", CHILD], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as child:
        proc = Path("/proc") / str(child.pid)
        start = (proc / "stat").read_text().rpartition(")")[2].split()[19]
        for expected in ("idle", "resident", "released"):
            if child.stdout.readline().strip() != expected:
                raise ValueError("missing allocation milestone")
            rollup = (proc / "smaps_rollup").read_text()
            status = (proc / "status").read_text()
            if (proc / "stat").read_text().rpartition(")")[2].split()[19] != start:
                raise ValueError("different process")
            print(expected, "KiB", "rollup", kib(rollup, "Rss"),
                  "VmRSS", kib(status, "VmRSS"), "VmHWM", kib(status, "VmHWM"))
            print(file=child.stdin, flush=True)
        if child.wait(timeout=5):
            raise ValueError("child failed")


if __name__ == "__main__":
    main()
