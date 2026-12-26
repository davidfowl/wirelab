"""Linux smaps snapshot while the benchmark child waits at a barrier.

Classify each mapping by backing name and its current execute permission.
The CoreCLR doublemapper is a proxy for JIT code, including runtime stubs
and writable views. Runtime files include the JIT compiler and framework
assemblies. Anonymous mappings include stacks, native and managed heaps.
These are mapping labels, even when a file page has become a private copy.

RSS counts each resident view. PSS divides shared pages among mappings,
including aliases in one process. A gap can also reflect other processes
and per-mapping integer KiB rounding. Neither measures generated method
size, live managed allocations or peak memory.
"""
import os
import re

BUCKETS = tuple(f"{kind}_{mode}" for kind in ("jit", "runtime", "file", "anon")
                for mode in ("exec", "other"))
FIELDS = ("rss_kib", "pss_kib", "private_dirty_kib") + tuple(
    f"{bucket}_{metric}_kib" for bucket in BUCKETS for metric in ("rss", "pss"))

_HEADER = re.compile(rb"([0-9a-f]+)-([0-9a-f]+)\s+([r-][w-][x-][ps])\s+"
                     rb"[0-9a-f]+\s+[0-9a-f]+:[0-9a-f]+\s+[0-9]+\s*(.*)")
_COUNTERS = (b"Rss", b"Pss", b"Private_Dirty")


def _bucket(perms, name):
    name = name.removesuffix(b" (deleted)")
    if name in (b"/memfd:doublemapper", b"/memfd:doublemapper-template"):
        kind = "jit"
    elif not name or name.startswith(b"["):
        kind = "anon"
    elif b"/shared/Microsoft.NETCore.App/" in name or name.rsplit(b"/", 1)[-1] in (
            b"dotnet", b"libhostfxr.so", b"libhostpolicy.so", b"libcoreclr.so", b"libclrjit.so", b"libclrgc.so"):
        kind = "runtime"
    else:
        kind = "file"
    return kind + ("_exec" if b"x" in perms else "_other")


def _parse(lines):
    result = dict.fromkeys(FIELDS, 0)
    end = 0
    bucket = None
    counters = {}
    for line in lines:
        if bucket is None:
            header = _HEADER.fullmatch(line.rstrip(b"\n"))
            if not header or not end <= int(header[1], 16) < int(header[2], 16):
                raise ValueError("expected ordered smaps headers")
            end = int(header[2], 16)
            bucket = _bucket(header[3], header[4])
            continue
        key, _, value = line.partition(b":")
        if key in _COUNTERS:
            parts = value.split()
            if key in counters or len(parts) != 2 or parts[1] != b"kB" or not parts[0].isdigit():
                raise ValueError("invalid smaps counter")
            counters[key] = int(parts[0])
        elif key == b"VmFlags":
            if len(counters) != len(_COUNTERS):
                raise ValueError("missing smaps counter")
            rss, pss, dirty = (counters[k] for k in _COUNTERS)
            if max(pss, dirty) > rss:
                raise ValueError("inconsistent smaps counters")
            result[f"{bucket}_rss_kib"] += rss
            result[f"{bucket}_pss_kib"] += pss
            result["rss_kib"] += rss
            result["pss_kib"] += pss
            result["private_dirty_kib"] += dirty
            counters.clear()
            bucket = None
        elif b"-" in key:
            raise ValueError("missing smaps VmFlags")
    if bucket is not None or not result["rss_kib"]:
        raise ValueError("empty or incomplete smaps snapshot")
    return result


def sample(pid):
    """Sample a live direct child without reaping it. Return only integer KiB."""
    if type(pid) is not int or pid <= 0:
        raise ValueError("expected a child process")
    try:
        if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None:
            with open(f"/proc/{pid}/smaps", "rb") as lines:
                return _parse(lines)
    except (OSError, OverflowError):
        pass
    raise RuntimeError("cannot sample live benchmark child")
