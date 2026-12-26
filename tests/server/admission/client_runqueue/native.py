"""Bracket restoration of the calling CPython thread after an absolute sleep."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import time

PAUSE_NS = 30_000_000


def _require_runtime():
    if (sys.platform != "linux" or sys.implementation.name != "cpython"
            or sysconfig.get_config_var("Py_GIL_DISABLED")
            or time.get_clock_info("monotonic").implementation != "clock_gettime(CLOCK_MONOTONIC)"):
        raise RuntimeError("requires Linux GIL-enabled CPython with CLOCK_MONOTONIC")


def build(work: Path) -> Path:
    _require_runtime()
    work.mkdir(parents=True, exist_ok=True)
    path = work.resolve() / "runqueue.so"
    subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
                    "-I", sysconfig.get_path("include"), str(Path(__file__).with_name("helper.c")),
                    "-o", str(path)], check=True, timeout=60)
    return path


def load(path):
    """Return pause() yielding entry, deadline, woke, lo, hi, CPU delta, wait before/after (ns)."""
    _require_runtime()
    # PyDLL keeps the GIL on entry. C owns both the detach and reattach.
    measure = ctypes.PyDLL(str(Path(path).resolve())).measure_pause
    measure.argtypes = [ctypes.POINTER(ctypes.c_int64)]
    measure.restype = ctypes.c_int
    samples = ctypes.c_int64 * 8

    def pause():
        times = samples()
        error = measure(times)
        if error:
            raise OSError(error, os.strerror(error))
        return tuple(times)

    return pause
