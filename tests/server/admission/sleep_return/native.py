"""Observe one 30 ms sleep on Linux with a marker before returning to Python."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import time

PAUSE_NS = 30_000_000
HOLD_NS = 120_000_000


def build(work: Path) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    path = work.resolve() / "sleep_return.so"
    subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
                    str(Path(__file__).with_name("helper.c")), "-o", str(path)], check=True, timeout=60)
    return path


def _bind(path, mode):
    if sys.platform != "linux" or time.get_clock_info("monotonic").implementation != "clock_gettime(CLOCK_MONOTONIC)":
        raise RuntimeError("requires Linux and Python CLOCK_MONOTONIC")
    # CDLL releases the GIL across the call. Allocate separately per invocation
    # so multiple client threads can share the callable.
    measure = ctypes.CDLL(str(Path(path).resolve())).measure_pause
    measure.argtypes = [ctypes.POINTER(ctypes.c_int64), ctypes.c_int]
    measure.restype = ctypes.c_int
    samples = ctypes.c_int64 * 3

    def pause():
        times = samples()
        error = measure(times, mode)
        if error:
            raise OSError(error, os.strerror(error))
        return tuple(times)

    return pause


def load(path):
    """Return the unaltered driver operation yielding entry, deadline and return in ns."""
    return _bind(path, 0)


def control(path, mode):
    """Delay the native marker ('before') or delay leaving C ('after') by 120 ms."""
    if mode not in ("before", "after"):
        raise ValueError("expected before or after")
    return _bind(path, 1 if mode == "before" else 2)
