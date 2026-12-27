"""Linux x86-64. Observe presence only around the sleeping child workers' stacks."""
import os
from pathlib import Path
import struct
from time import monotonic_ns

from ..report import require

PAGE = 4096
BELOW = 64
POLL = 232  # epoll_wait on this ABI


def mask(raw):
    require(len(raw) == (1 + BELOW) * 8, "short page sample")
    # Index zero denotes the page containing the blocked stack pointer.
    # Keep only the Linux pagemap present bit. No page or task identifiers.
    bits = 0
    for value, in struct.iter_unpack("<Q", raw):
        bits = (bits << 1) | (value >> 63)
    require(bits & 1, "absent poll frame")
    return bits


def windows(root, tasks):
    frames = {}
    for index, (tid, _) in enumerate(tasks):
        fields = (root / "task" / tid / "syscall").read_text().split()
        if fields[0] == str(POLL):
            require(len(fields) == 9, "syscall format")
            frames[index] = int(fields[-2], 16) // PAGE
    require(len(frames) == 64 and len(tasks) == 65, "expected all workers polling")
    pages = sorted(frames.values())
    require(pages[0] >= BELOW and all(b - a > BELOW for a, b in zip(pages, pages[1:])),
            "overlapping stack bands")
    writable = []
    for line in (root / "maps").read_text().splitlines():
        region, mode, *_ = line.split()
        if mode == "rw-p":
            writable.append(tuple(int(end, 16) // PAGE for end in region.split("-")))
    require(all(any(low <= page - BELOW and page < high for low, high in writable)
                for page in pages), "band outside writable mapping")
    return frames


def observe(pid, tasks):
    require(os.sysconf("SC_PAGE_SIZE") == PAGE and os.uname().machine == "x86_64", "page ABI")
    start = monotonic_ns()
    root = Path("/proc") / str(pid)
    frames = windows(root, tasks)
    bits = [None] * len(tasks)
    with (root / "pagemap").open("rb", buffering=0) as table:
        for i, page in frames.items():
            bits[i] = mask(os.pread(table.fileno(), 8 * (1 + BELOW), 8 * (page - BELOW)))
    require(windows(root, tasks) == frames, "poll frames changed")
    return frames, bits, monotonic_ns() - start
