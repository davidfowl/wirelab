"""Check saved upgrade, rollback and loss-control observations before summarizing."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from .pressure import (BACKLOG, EXIT, FILES, OBSERVE_MS, QUEUED, SYN_SENT,
                       build_pair, check_library, require)

SERVERS = ("csharp", "blood", "rattle", "rattle-stream")


def validate(header, trials, records=None):
    pair = build_pair(records)
    revisions = tuple(rev[:8] for rev in pair)
    require(records is None or header["rounds"] >= 2, "need both recovery orders")
    builds = header["builds"]
    require(tuple(builds) == tuple(pair), "expected both pinned revisions")
    for revision, files in builds.items():
        require(set(files) == set(FILES), "incomplete artifact list")
        require(all(re.fullmatch("[a-f0-9]{64}", digest) for digest in files.values()), "digest")
        check_library(files, pair[revision])
        require(files["activation"] == files["activation.verdict"], "Rattle verdict")
    a, b = builds.values()
    for binary in ("csharp/Http11.dll", "blood", "activation"):
        require(a[binary] != b[binary], f"identical {binary} across revisions")

    if records is not None:
        require(trials and trials[-1] == {"after": builds}, "missing or changed final artifact digests")
        trials = trials[:-1]
    expected = [(i, old, new, name, retain)
                for i in range(1, header["rounds"] + 1)
                for old, new in (revisions, revisions[::-1])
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
    return trials


def report(path, records=None):
    header, *trials = map(json.loads, path.read_text().splitlines())
    trials = validate(header, trials, records)
    for name in SERVERS:
        rows = [r for r in trials if r["server"] == name]
        outcomes = Counter(outcome for r in rows for outcome in r["queued"])
        print(name, len(rows), "uploads and fresh replies, queued GETs", dict(outcomes))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path, default=Path(__file__).with_name("pressure.jsonl"))
    parser.add_argument("--records", nargs=2, type=Path, metavar=("OLD", "NEW"))
    args = parser.parse_args()
    report(args.archive, args.records)
