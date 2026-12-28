"""Check saved upgrade, rollback and loss-control observations before summarizing."""
from collections import Counter
import json
from pathlib import Path
import re
import sys

from .pressure import BACKLOG, EXIT, FILES, OBSERVE_MS, PINS, QUEUED, REVISIONS, SYN_SENT, require

SERVERS = ("csharp", "blood", "rattle", "rattle-stream")


def validate(header, trials):
    builds = header["builds"]
    require(tuple(builds) == PINS, "expected both pinned revisions")
    for files in builds.values():
        require(set(files) == set(FILES), "incomplete artifact list")
        require(all(re.fullmatch("[a-f0-9]{64}", digest) for digest in files.values()), "digest")
        require(files["activation"] == files["activation.verdict"], "Rattle verdict")
    a, b = builds.values()
    for binary in ("csharp/Http11.dll", "blood", "activation"):
        require(a[binary] != b[binary], f"identical {binary} across revisions")

    expected = [(i, old, new, name, retain)
                for i in range(1, header["rounds"] + 1)
                for old, new in (REVISIONS, REVISIONS[::-1])
                for name in SERVERS
                for retain in ((True, False) if i % 2 else (False, True))]
    require(expected and len(trials) == len(expected), "incomplete trial set")
    for row, key in zip(trials, expected, strict=True):
        require("failure" not in row, "failed trial")
        require(tuple(row[k] for k in ("round", "old", "new", "server", "retain")) == key, "trial order")
        full = row["full"]
        require((full["depth"], full["limit"], full["state"]) == (QUEUED, BACKLOG, SYN_SENT)
                and full["wait_ns"] >= OBSERVE_MS * 1_000_000, "overflow observation")
        require(row["primary"] == EXIT and row["post"] == "Aabc", "upload after primary exit")
        keep = row["retain"]
        require(row["same"] is keep and row["pending"] == (QUEUED if keep else 0), "listener transfer")
        require(row["queued"] == ["B" if keep else "reset"] * QUEUED, "original clients")
        require(row["fresh"] == "B", "fresh client")
        require(all(row[k] > 0 for k in ("stop_to_exit_ns", "drain_ns", "replace_ns", "serve_ns")), "timing")


def report(path):
    header, *trials = map(json.loads, path.read_text().splitlines())
    validate(header, trials)
    for name in SERVERS:
        rows = [r for r in trials if r["server"] == name]
        outcomes = Counter(outcome for r in rows for outcome in r["queued"])
        print(name, len(rows), "uploads and fresh replies, queued GETs", dict(outcomes))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if sys.argv[1:] else Path(__file__).with_name("pressure.jsonl"))
