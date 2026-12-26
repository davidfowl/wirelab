"""Preserve a store GET run, including partial samples if the driver fails."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

from bench.history import samples
from bench.library import PER_CONNECTION

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STORE = ROOT / "comparison/boundary"
PROJECT = ["C#", "Blood", "Rattle"]
ALL = ["Kestrel", "Go", "Node", "nginx", *PROJECT]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text(*cmd):
    return subprocess.check_output(cmd, cwd=ROOT, stderr=subprocess.STDOUT, text=True).strip()


def revision():
    paths = ["src", "comparison/boundary", "tests", "bench/library.py", "bench/history/*.py"]
    if text("git", "status", "--porcelain", "--", *paths):
        raise ValueError("commit changes to the measured sources and driver before capture")
    return text("git", "rev-parse", "HEAD")


def artifacts(go, nginx):
    cs = STORE / "csharp/bin/Release/net11.0"
    store = ROOT / "src/rattle/bazel-bin/store"
    paths = {"Store.dll": cs / "Store.dll", "Http11.dll": cs / "Http11.dll",
             "Blood": STORE / "blood/store", "Rattle": store, "verdict": store.with_suffix(".verdict")}
    if go:
        paths.update({"Origin.dll": STORE / "kestrel/bin/Release/net11.0/Origin.dll",
                      "Go": go, "nginx": nginx, "Node": Path(shutil.which("node")),
                      "origin.mjs": STORE / "origin.mjs"})
    hashes = {name: digest(path) for name, path in paths.items()}
    if hashes["Rattle"] != hashes["verdict"]:
        raise ValueError("store differs from its native Rattle verdict")
    return hashes


def cpu_model():
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "model name":
                return value.strip() or None
    except OSError:
        pass
    return None


def cpu_group():
    # Conventional Linux cgroup v2 mount, relative to this process's namespace.
    try:
        for entry in Path("/proc/self/cgroup").read_text().splitlines():
            if entry.startswith("0::/"):
                path = Path(entry[3:])
                if ".." not in path.parts:
                    return Path("/sys/fs/cgroup") / path.relative_to("/")
    except OSError:
        pass
    return None


def quota_limit(group):
    try:
        return (group / "cpu.max").read_text().strip() if group else None
    except OSError:
        return None


def quota_counters(group):
    # Whole cgroup, including the load generator and unrelated activity.
    if group is None:
        return None
    try:
        rows = (group / "cpu.stat").read_text().splitlines()
        values = dict(row.split() for row in rows)
        return {key: int(values[key]) for key in ("nr_periods", "nr_throttled", "throttled_usec")}
    except (OSError, KeyError, ValueError):
        return None


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save(folder, record):
    pending = folder / "manifest.tmp"
    pending.write_text(json.dumps(record, indent=2) + "\n")
    pending.replace(folder / "manifest.json")


def capture(folder, args):
    cmd = ["-m", "bench.library", "--lanes", str(args.lanes), "--trials", str(args.trials),
           "--rounds", str(args.rounds), "--warmup", str(args.warmup)]
    go = args.go_origin.resolve() if args.go_origin else None
    nginx = args.nginx.resolve() if args.nginx else None
    if go:
        cmd += ["--go-origin", str(go), "--nginx", str(nginx)]
    group = cpu_group()
    host = dict(cpu_model=cpu_model(), system=platform.system(), kernel=platform.release(), arch=platform.machine(),
                affinity=sorted(os.sched_getaffinity(0)), quota=quota_limit(group),
                processors=os.getenv("DOTNET_PROCESSOR_COUNT"), python=platform.python_version(),
                sdk=text("dotnet", "--version"), runtimes=[s.split(" [")[0] for s in text("dotnet", "--list-runtimes").splitlines()])
    if go:
        host.update(go=text("go", "version", go).split()[-1], node=text("node", "--version"),
                    nginx=text(nginx, "-v"))
    record = dict(version=1, status="running", started=now(), source=revision(), note=args.note,
                  host=host, binaries=artifacts(go, nginx), servers=ALL if go else PROJECT,
                  lanes=args.lanes, trials=args.trials, warmup=args.warmup * PER_CONNECTION,
                  requests=args.rounds * PER_CONNECTION, command=["python", *cmd])
    folder.mkdir(parents=True, exist_ok=False)
    host["cpu_before"] = quota_counters(group)
    save(folder, record)
    raw = folder / "trials.csv"
    log = folder / "stderr.log"
    try:
        with raw.open("xb") as out, log.open("xb") as err:
            proc = subprocess.run([sys.executable, *cmd], cwd=ROOT, stdout=out, stderr=err)
        record["exit"] = proc.returncode
        proc.check_returncode()
        if revision() != record["source"] or artifacts(go, nginx) != record["binaries"]:
            raise ValueError("source or binary identity changed during capture")
        samples.read(raw, record["servers"], args.lanes, args.trials, record["warmup"], record["requests"])
        record["status"] = "complete"
    except BaseException as error:
        record.update(status="failed", reason=str(error) or type(error).__name__)
        raise
    finally:
        host["cpu_after"] = quota_counters(group)
        if raw.exists():
            record["sha256"] = digest(raw)
        if log.exists() and not log.stat().st_size:
            log.unlink()
        record["finished"] = now()
        save(folder, record)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("name", help="new run ID, e.g. 2026-12-26-store-1")
    p.add_argument("--note", required=True, help="build provenance, host sharing and limitations")
    p.add_argument("--lanes", type=int, choices=(1, 4), required=True)
    p.add_argument("--trials", type=int, default=7)
    p.add_argument("--rounds", type=int, default=128)
    p.add_argument("--warmup", type=int, default=32)
    p.add_argument("--go-origin", type=Path)
    p.add_argument("--nginx", type=Path)
    args = p.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.name) or not args.note.strip():
        p.error("use a lowercase alphanumeric run ID with optional dashes and a nonempty note")
    if args.name in {row["name"] for row in json.loads((HERE / "legacy.json").read_text())}:
        p.error("run ID is reserved for a historical capture")
    if bool(args.go_origin) != bool(args.nginx):
        p.error("specify both reference executables or neither")
    if not __debug__ or min(args.trials, args.rounds, args.warmup) < 1 or any(
            n % args.lanes for n in (args.rounds, args.warmup)):
        p.error("enable assertions and use positive counts with whole connections per lane")
    capture(HERE / "runs" / args.name, args)


if __name__ == "__main__":
    main()
