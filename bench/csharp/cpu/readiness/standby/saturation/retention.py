"""Repeat the full saturation schedule without replacing the host or its workers."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from .run import OWNERS, ROUNDS, command, expect, read, setting, snapshot, wave

WAVES = 4
KEYS = "allocated managed committed heap fragmented gen0 gen1 gen2 methods il_bytes".split()


def memory(server, phase):
    fields = read(server)
    if fields[:2] != ["memory", phase]:
        raise ValueError(f"expected {phase}")
    counters = dict(zip(KEYS, map(int, fields[2:]), strict=True))
    counters.update(resident(server))
    command(server, "seen")
    return counters


def external(server):
    started, = expect(server, "workers", 1)
    counters = resident(server)
    return dict(started=started, rss=counters["Rss"], pss=counters["Pss"], threads=counters["threads"])


def resident(server):
    counters = {}
    root = Path(f"/proc/{server.pid}")
    # The host waits for acknowledgement while Linux samples this phase.
    for line in (root / "smaps_rollup").read_text().splitlines():
        key = line.split(":")[0]
        if key in {"Pss", "Pss_Anon", "Pss_File", "Pss_Shmem", "Rss", "Private_Dirty"}:
            counters[key] = int(line.split()[1]) * 1024
    counters["threads"] = len(list((root / "task").iterdir()))
    return counters


def capture(binary, mode, rounds=ROUNDS):
    args = ["taskset", "-c", "2,3", "dotnet", binary, "eager", str(OWNERS),
            "retention", str(rounds), mode]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as server:
        try:
            port, = read(server)
            result = dict(mode=mode, listening=memory(server, "listening"), waves=[])
            for index in range(WAVES):
                print(mode, index + 1, file=sys.stderr, flush=True)
                trial = wave(server, port, "eager", rounds, external if mode == "external" else snapshot)
                command(server, "closed")
                observer, = expect(server, "observer", 1)
                item = dict(trial=trial, observer=observer, closed=memory(server, "closed"),
                            quiet=memory(server, "quiet"))
                if mode == "forced":
                    item["forced"] = memory(server, "forced")
                result["waves"].append(item)
            command(server, "stop")
            for phase in ("drained", "disposed", "collected"):
                result[phase] = memory(server, phase)
            expect(server, "done")
            if server.wait(timeout=15) or server.stdout.read():
                raise ValueError("unclean shutdown")
            return result
        finally:
            if server.poll() is None:
                server.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("mode", choices=["natural", "forced", "external"])
    args = parser.parse_args()
    if os.sched_getaffinity(0) != {0, 1}:
        raise ValueError("pin the client to CPUs 0,1")
    with setting("default"):
        print(json.dumps(capture(args.binary, args.mode), separators=(",", ":")))
