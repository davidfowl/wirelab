"""Repeat the local on/off comparison or inspect all four retained controls."""
import argparse
import gzip
import json
from pathlib import Path
import subprocess
import sys

from ... import attempts, outcomes, replay, trial
from .. import proxy, witness

ORDER = ("before", "witness1", "witness2", "after")


def run(output, archive, nginx):
    output.mkdir()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    for name in ORDER:
        folder = output / name
        folder.mkdir()
        command = [sys.executable, "-B", "-m", "bench.soak.origin.split.host", "--control",
                   "--records", "evidence/server_build/b9923a21",
                   "--revision", "b9923a213f3c5b19a75e137ca252a088fd195573",
                   "--probe-revision", "65a2276205b3ba8774af704f70c7cc923979a944",
                   "--language", "dotnet", "--root", "left", "--archive", archive, "--nginx", nginx,
                   "--rate", "100", "--output", folder / "trial"]
        if name.startswith("witness"):
            with subprocess.Popen([sys.executable, "-B", "-m", witness.__name__, "--respond"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as peer:
                try:
                    code = witness.capture(folder, revision, peer.stdout, peer.stdin, command)
                    peer.stdin.close()
                    if peer.wait(timeout=4):
                        raise ValueError("responder failed")
                finally:
                    if peer.poll() is None:
                        peer.kill()
        else:
            code = subprocess.run(command, timeout=25).returncode
        if code not in (0, 1):
            raise ValueError(f"incomplete control {name}, exit {code}")


def read(path):
    data = path.read_bytes() if path.exists() else gzip.decompress(path.with_suffix(".jsonl.gz").read_bytes())
    return list(map(json.loads, data.splitlines()))


def report(folder):
    plan, digest = trial.read_plan(folder / "trial/plan.json")
    record, summary = read(folder / "trial/traffic.jsonl")
    if (record["plan_sha256"] != digest or summary["plan_sha256"] != digest
            or "candidate" in plan or "control_archive" not in plan or plan["rate"] != 100):
        raise ValueError("expected a matching control")
    row = record["offers"]
    replay.check(row, start_ns=plan["driver_start_ns"])
    attempts.check_log(summary["attempt_log"], summary["origin_port"], row)
    outcomes.reconcile(summary)
    cost = proxy.score(plan, summary)
    result = dict(name=folder.name, checked=row["checked"], refused=row["refused"], skipped=row["skipped"],
                  p99_ns=row["due_to_check_p99_ns"], nginx_cpu_s=cost["cpu_ticks"] / cost["hz"],
                  errors=summary["errors"])
    if folder.name.startswith("witness"):
        probes = read(folder / "witness.jsonl")
        receipt = probes.pop()
        if receipt["plan_sha256"] != digest or receipt["count"] != len(probes):
            raise ValueError("mismatched control probes")
        elapsed = receipt["pair_end_ns"] - receipt["pair_start_ns"]
        result.update(probes=len(probes), max_gap_ns=max(b[2] - a[2] for a, b in zip(probes, probes[1:])),
                      observer_cpu_ns=receipt["observer_cpu_ns"], pair_elapsed_ns=elapsed)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", nargs=3, type=Path, metavar=("OUTPUT", "WRITER_ZIP", "NGINX"))
    args = parser.parse_args()
    root = Path(__file__).parent
    if args.run:
        run(*args.run)
        root = args.run[0]
    for label in ORDER:
        print(json.dumps(report(root / label)))
