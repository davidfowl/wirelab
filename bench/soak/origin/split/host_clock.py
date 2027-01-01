"""Linux clock observations for the optional timing stream, never rate limits."""
import math
import os
from pathlib import Path
import re
import subprocess
import time

from .. import demand

SOURCE = Path("/sys/devices/system/clocksource/clocksource0/current_clocksource")
PTP = "/dev/ptp_hyperv"
READINGS = ("raw_ns", "ptp_ns")


def synchronized():
    try:
        result = subprocess.run(["timedatectl", "show", "--property=NTPSynchronized", "--value"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=True, timeout=1)
    except (OSError, subprocess.SubprocessError):
        return None
    return {b"yes": True, b"no": False}.get(result.stdout.strip())


def read_ns(clock):
    if clock is not None:
        try:
            return time.clock_gettime_ns(clock)
        except OSError:
            pass
    return None


def snapshot(role, phase):
    try:
        source = SOURCE.read_text().strip()
    except OSError:
        source = None
    sync = synchronized()
    resolution = math.ceil(time.clock_getres(time.CLOCK_MONOTONIC) * 10**9)
    try:
        fd = os.open(PTP, os.O_RDONLY)
    except OSError:
        fd = None
    try:
        # Linux clock_gettime(2), Dynamic clocks. Never substitute CLOCK_REALTIME
        # or an arbitrary ptpN device when the Hyper-V clock is unavailable.
        clock = (~fd << 3) | 3 if fd is not None else None
        before = time.monotonic_ns()
        raw = read_ns(getattr(time, "CLOCK_MONOTONIC_RAW", None))
        ptp = read_ns(clock)
        after = time.monotonic_ns()
    finally:
        if fd is not None:
            os.close(fd)
    return dict(role=role, phase=phase, source=source, resolution_ns=resolution,
                synchronized=sync, monotonic_before_ns=before, raw_ns=raw,
                ptp_ns=ptp, monotonic_after_ns=after)


def check(clocks, rows):
    """Each pair must enclose the recorded probes in its own clock domain."""
    if not isinstance(clocks, dict) or set(clocks) != {"origin", "driver"}:
        raise ValueError("expected both clock records")
    gaps = []
    for role, begin, end in (("origin", rows[0][1], rows[-1][3]), ("driver", rows[0][2], rows[-1][2])):
        pair = clocks[role]
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("expected two clock observations")
        for phase, item in zip(("before", "after"), pair):
            if (not isinstance(item, dict) or set(item) != {
                    "role", "phase", "source", "resolution_ns", "synchronized",
                    "monotonic_before_ns", "monotonic_after_ns", *READINGS}
                    or item["role"] != role or item["phase"] != phase):
                raise ValueError("mismatched clock observation")
            source = item["source"]
            if source is not None and (not isinstance(source, str) or not re.fullmatch(r"[\w.-]+", source)):
                raise ValueError("invalid clock source")
            if item["synchronized"] is not None and type(item["synchronized"]) is not bool:
                raise ValueError("invalid synchronization state")
            for key in ("resolution_ns", "monotonic_before_ns", "monotonic_after_ns", *READINGS):
                if key not in READINGS or item[key] is not None:
                    demand.count(item, key)
            if not item["resolution_ns"] or item["monotonic_after_ns"] < item["monotonic_before_ns"]:
                raise ValueError("invalid resolution or clock bracket")
            for key in ("source", "synchronized", *READINGS):
                if item[key] is None:
                    gaps.append(f"{role} {phase} missing {key}")
            if item["synchronized"] is False:
                gaps.append(f"{role} {phase} unsynchronized")
        first, last = pair
        if first["monotonic_after_ns"] > begin or last["monotonic_before_ns"] < end:
            raise ValueError("clock readings do not enclose probes")
        for key in ("source", "resolution_ns"):
            if first[key] != last[key]:
                gaps.append(f"{role} changed {key}")
        for key in READINGS:
            if first[key] is not None and last[key] is not None and last[key] <= first[key]:
                raise ValueError(f"{role} {key} did not advance")
    return gaps
