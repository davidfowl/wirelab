"""Linux RSS of a direct child server, in KiB. Never publish mapping names.

anonymous + file + other = rss. The kernel's Anonymous includes private
copies of file pages. Of the remainder, file means a pathname outside
known shared-memory names. Other includes memfd, /dev/shm and special maps.

The remaining counters are overlapping views by mapping label. Stack
labels usually identify only the main thread. Unlabelled worker stacks,
GC and native allocations can share anonymous memory. Heap means [heap]
only. DLL names suggest managed images. CoreCLR doublemapper aliases can
count the same physical pages twice and contain more than JIT method code.
"""

import os
from pathlib import Path
import re

HEADER = re.compile(r"^[0-9a-f]+-[0-9a-f]+\s+(\S+)\s+[0-9a-f]+\s+\S+\s+\d+\s*(.*)$")
RUNTIME = {"libcoreclr.so", "libclrjit.so", "libclrgc.so", "libhostfxr.so", "libhostpolicy.so"}


def _mappings(lines):
    header = None
    for line in lines:
        if match := HEADER.match(line):
            if header:
                yield header, values
            header, values = match.groups(), {}
        elif line.startswith(("Rss:", "Anonymous:")):
            fields = line.split()
            if (not header or len(fields) != 3 or fields[2] != "kB"
                    or not fields[1].isdigit() or fields[0] in values):
                raise ValueError("invalid smaps counter")
            values[fields[0]] = int(fields[1])
    if not header:
        raise ValueError("empty smaps")
    yield header, values


def _summarize(lines):
    result = dict(rss_kib=0, anonymous_kib=0, file_kib=0, other_kib=0,
                  stack_kib=0, heap_kib=0, runtime_kib=0, managed_kib=0,
                  doublemapper_kib=0, doublemapper_exec_kib=0, anon_exec_kib=0)
    for (flags, name), values in _mappings(lines):
        rss, anon = values.get("Rss:", -1), values.get("Anonymous:", -1)
        if not 0 <= anon <= rss:
            raise ValueError("missing or inconsistent smaps counters")
        result["rss_kib"] += rss
        result["anonymous_kib"] += anon
        file = name.startswith("/") and not name.startswith(("/memfd:", "/dev/shm/", "/SYSV"))
        result["file_kib" if file else "other_kib"] += rss - anon
        name = name.removesuffix(" (deleted)")
        if name == "[stack]" or name.startswith(("[stack:", "[anon: glibc: pthread stack:")):
            result["stack_kib"] += rss
        elif name == "[heap]":
            result["heap_kib"] += rss
        elif name == "/memfd:doublemapper":
            result["doublemapper_kib"] += rss
            if "x" in flags:
                result["doublemapper_exec_kib"] += rss
        elif file and name.rsplit("/", 1)[-1] in RUNTIME:
            result["runtime_kib"] += rss
        elif file and name.lower().endswith(".dll"):
            result["managed_kib"] += rss
        if "x" in flags:
            result["anon_exec_kib"] += anon
    return result


def resident(pid):
    """Sample the benchmark's live child. The process may change during the walk."""
    if type(pid) is not int or pid <= 0:
        raise ValueError("expected child pid")
    child = Path("/proc") / str(pid)
    try:
        with (child / "status").open(errors="replace") as status:
            if not any(line.split() == ["PPid:", str(os.getpid())] for line in status):
                raise ValueError("expected a direct child")
        with (child / "smaps").open(errors="replace") as maps:
            return _summarize(maps)
    except OSError:
        raise ValueError("cannot read live child memory") from None


if __name__ == "__main__":
    def mapping(name, rss, anon, flags="rw-p"):
        return f"1000-9000 {flags} 00000000 00:01 1 {name}\nRss: {rss} kB\nAnonymous: {anon} kB\n"

    sample = (mapping("[stack]", 4, 4) + mapping("[heap]", 8, 8)
              + mapping("", 4, 4, "r-xp") + mapping("/rt/libcoreclr.so", 16, 4)
              + mapping("/my app/App.dll", 8, 0) + mapping("/memfd:doublemapper (deleted)", 8, 0, "r-xs")
              + mapping("/memfd:doublemapper (deleted)", 4, 0) + mapping("[vdso]", 4, 0))
    assert _summarize(sample.splitlines()) == dict(
        rss_kib=56, anonymous_kib=20, file_kib=20, other_kib=16,
        stack_kib=4, heap_kib=8, runtime_kib=16, managed_kib=8,
        doublemapper_kib=12, doublemapper_exec_kib=8, anon_exec_kib=4)
    for invalid in ("", mapping("", 4, 8), sample.rsplit("Anonymous:", 1)[0]):
        try:
            _summarize(invalid.splitlines())
        except ValueError:
            continue
        raise AssertionError("accepted incomplete or contradictory counters")
    print("resident memory checks passed")
