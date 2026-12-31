"""Recompute local resource results from the retained samples, without running the servers."""
import csv
import gzip
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path

from bench.soak.origin import attempts, proxied, trial
from . import waiter

HERE = Path(__file__).parent
RC = HERE.parent
REPEAT = import_module("evidence.server_build.97696b55.resources.level.repeat")


def digest(table, name):
    with table.open() as stream:
        value, = [row["sha256"] for row in csv.DictReader(stream) if row["name"] == name]
    return value


def inputs(directory, mode):
    """Check the saved manifest against the kit. Binary checks require the original ZIP."""
    if directory == HERE:
        app = json.loads((RC / "load/dotnet.json").read_bytes())
        archive = digest(RC / "archives.csv", "load-dotnet.zip")
    else:
        app = json.loads((directory / "dotnet.json").read_bytes())
        if directory.name == "pool":
            writer = json.loads((HERE / "writer/measured.json").read_bytes())
            setting = (directory / "array-pool.txt").read_bytes()
            if setting != b"DOTNET_SYSTEM_BUFFERS_SHAREDARRAYPOOL_MAXARRAYSPERPARTITION=64\n":
                raise ValueError("different array pool setting")
            if dict(writer, harness=app["harness"]) != app:
                raise ValueError("different application in array pool comparison")
        elif mode in ("half", "mixed"):
            measured = json.loads((directory / "measured.json").read_bytes())
            if dict(app, harness=measured["harness"]) != measured:
                raise ValueError("different application after observer change")
            app = measured
        archive = digest(HERE / "archives.csv", f"{directory.name}-{mode}-load.zip")
    kit = RC / "dotnet.json"
    original = json.loads(kit.read_bytes())
    if original["revision"] != app["revision"] or sha256(kit.read_bytes()).hexdigest() != app["kit_sha256"]:
        raise ValueError("different library kit")
    files = {Path(k).name: v for k, v in app["files"].items()}
    for name in ("Http11.dll", "Http11.pdb"):
        if files[name] != original["files"][name]:
            raise ValueError("different library or symbols")
    hashes = (RC / "interop/SHA256SUMS").read_text().splitlines()
    nginx, = [line.split()[0] for line in hashes if line.endswith("  peers/nginx/objs/nginx")]
    return dict(server="C#", nginx=nginx, template=sha256(proxied.TEMPLATE.read_bytes()).hexdigest(),
                app={key: files[key] for key in ("Http11.dll", "Probe.dll")},
                candidate=dict(app, archive_sha256=archive, root="left"))


def mixed(directory, mode, rate):
    folder = directory / mode
    plan = folder / "plan.json"
    traffic = folder / "traffic.jsonl.gz"
    expected = inputs(directory, mode)
    settings, _ = trial.read_plan(plan)
    machine = (folder / "machine.txt").read_text().splitlines()
    if (settings.get("local_resources") is not True or settings["rate"] != rate or machine[0] != mode
            or machine[-3:] != [expected["nginx"], expected["candidate"]["archive_sha256"], settings["counter_sha256"]]):
        raise ValueError("workload or recorded input mismatch")
    report = trial.score(plan, traffic, folder / "samples.jsonl", candidate_inputs=expected)
    if report != json.loads((folder / "score.json").read_bytes()):
        raise ValueError("score differs from the retained observations")
    with gzip.open(traffic) as stream:
        batch, summary = map(json.loads, stream)
    offers = batch["offers"]
    if attempts.check_log(summary["attempt_log"], summary["origin_port"], offers) != summary["proxy"]:
        raise ValueError("nginx attempt mismatch")
    counts = report["application"]["allocation"]
    cost = (counts["allocated_bytes"] - counts["payload_bytes"]) / counts["checked"] / 1024
    print(f"{rate}/s  {counts['checked']}/{offers['scheduled']} checked  {cost:.2f} KiB overhead  "
          f"exit {trial.status(report)}", report["misses"], report["steady_offer_issues"])


def replay(directory):
    for mode, name in (("waiter", "waiter.json"), ("recovery", "waves.json.gz")):
        raw = (directory / name).read_bytes()
        row = json.loads(raw if mode == "waiter" else gzip.decompress(raw))
        if any(row.get(k) != v for k, v in inputs(directory, mode).items()):
            raise ValueError("changed recovery inputs")
        if mode == "waiter":
            waiter.validate(row)
        else:
            REPEAT.validate(row, isolated=True)
    print("original" if directory == HERE else directory.name, "waiter and 20 waves passed")
    mixed(directory, "half", 100)
    mixed(directory, "mixed", 200)


if __name__ == "__main__":
    replay(HERE)
    replay(HERE / "writer")
    replay(HERE / "pool")
