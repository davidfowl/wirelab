"""Run the paired #210 workloads with the pressure-window watcher."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch

from tests.library import busy_progress, busy_timeline
from tests.server.admission.batch_limit import run as paired
from tests.server.admission import busy_probe
from . import variant

ARMS = ("stock", "window")


def build(work):
    hook = paired.monitor.build(work)
    stock = busy_probe.build(work)
    window = shutil.copytree(stock.parent, work / "window") / stock.name
    library = work / "src/csharp"
    variant.apply(library, trace=True)
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-p:AllowUnsafeBlocks=false", "-v:q"], cwd=library / "Http11",
                   check=True, timeout=300)
    binary = library / "Http11/bin/Release/net11.0/Http11.dll"
    if paired.digest(binary) == paired.digest(stock.with_name(binary.name)):
        raise ValueError("expected a different watcher build")
    shutil.copy(binary, window.with_name(binary.name))
    return {"stock": stock, "window": window}, hook


def terminal(trace, log):
    """Keep claims after the last exchange separate from follow-up evidence."""
    polls = [e.ns for e in log if e.name == "queued"]
    records = []
    ports = {e.port for e in log if e.name == "retire"}
    for index, client in enumerate(trace["clients"]):
        if client["port"] not in ports:
            continue
        own = sorted((e for e in log if e.port == client["port"]), key=lambda e: e.ns)
        busy_timeline.connection(own, busy_progress.SLOTS)
        if sum(e.name == "candidate" for e in own) != 1:
            continue
        mark, poll, candidate, cas = busy_timeline.decision(own, polls)
        replies = [e.ns for e in own if e.name == "replied"]
        count = busy_progress.ROUNDS + 1
        if (len(replies) == len(client["replies"]) == len(client["sends"]) == count
                and replies[-1] <= mark.ns and client["replies"][-1] <= poll):
            records.append(dict(index=index, count=count, received=client["replies"][-1],
                                replied=replies[-1], mark=mark.ns, stamp=mark.value, poll=poll,
                                scan=candidate.extra, candidate=candidate.ns, decision_ns=cas.ns))
    return records


def extract(root, kind):
    from .report import windows
    with patch.object(paired, "ARMS", ARMS):
        data = paired.extract(root, kind)
    if kind == "busy":
        for row in data["window"]["launches"]:
            folder = root / "window" / row["name"]
            log = list(busy_timeline.events(folder / "server.log"))
            row["windows"] = windows(log)
            row["terminal"] = terminal(json.loads((folder / "clients.json").read_text()), log)
    return data


def capture(root, kind, client, server):
    with patch.object(paired, "ARMS", ARMS), patch.object(paired, "build", build):
        paired.capture(root, kind, client, server)
    with (root / "results.json").open("x") as out:
        print(json.dumps(extract(root, kind), separators=(",", ":")), file=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("busy", "idle"))
    parser.add_argument("--keep", required=True, type=Path)
    parser.add_argument("--cpus", required=True, nargs=2, type=int)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable response assertions")
    capture(args.keep, args.kind, *args.cpus)
