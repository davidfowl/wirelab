"""Compare two Linux listener policies without altering the client or global settings."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle import routes
from ..shared_idle import capture as cold
from ..report import require

ARMS = ("ordinary", "both")
MODES = ("inherit", "disable")


def enabled(pid):
    status = (Path("/proc") / str(pid) / "status").read_text()
    line, = [line for line in status.splitlines() if line.startswith("THP_enabled:")]
    return int(line.split()[1])


def compare(apps, launcher, mode, folder, reverse):
    memory = run.memory
    binary = dict(zip(apps, ARMS, strict=True))
    current = None
    digest = sha256(launcher.read_bytes()).hexdigest()
    counts = dict(start=0, quiet=0)

    def launch(command, **options):
        nonlocal current
        app = Path(command[0])
        require(app in binary and enabled("self") == 1, "unexpected listener or client setting")
        proc = subprocess.Popen([launcher, mode, *command], **options)
        current = (app, proc.pid, False)
        return proc

    def check(pid, phase):
        app, child, _ = current
        require(pid == child and app.samefile(f"/proc/{pid}/exe"), "wrong native executable")
        before, after = enabled("self"), enabled(pid)
        require(before == 1 and after == int(mode == "inherit"), "wrong THP policy")
        row = dict(mode=mode, phase=phase, build=binary[app], client=before, listener=after,
                   launcher=digest)
        print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
        counts[phase] += 1

    def read(pid, file, key):
        nonlocal current
        value = memory(pid, file, key)
        app, child, started = current
        if not started:
            require((file, key) == ("status", "VmRSS"), "wrong startup reading")
            check(pid, "start")
            current = app, child, True
        return value

    measure = cold.measure

    def quiet(pid):
        sample = measure(pid)
        check(pid, "quiet")
        if mode == "disable":
            require(all(g["AnonHugePages"] == 0 for g in sample[2].values()), "THP still resident")
        return sample

    # Only intercept listener launches in route preflight and run.soak.
    # Keep require_native and the saved digest tied to the server itself.
    caller = SimpleNamespace(Popen=launch, PIPE=subprocess.PIPE)
    with ((folder / f"{mode}.jsonl").open("x") as log,
          patch.object(run, "subprocess", caller), patch.object(routes, "subprocess", caller),
          patch.object(run, "memory", read), patch.object(cold, "measure", quiet),
          patch.object(cold, "ARMS", ARMS)):
        rc = cold.capture(apps, folder / mode, reverse)
    require(digest == sha256(launcher.read_bytes()).hexdigest(), "changed launcher")
    require(counts["start"] == len(ARMS) * len(cold.PLAN) and
            counts["quiet"] == len(ARMS) * sum(plan[1] for plan in cold.PLAN.values()), "coverage")
    return rc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ordinary", type=Path)
    parser.add_argument("both", type=Path)
    parser.add_argument("launcher", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    args.folder.mkdir()
    rc = 0
    for mode in MODES[::-1] if args.reverse else MODES:
        status = compare([args.ordinary, args.both], args.launcher.resolve(), mode, args.folder, args.reverse)
        print(mode, "exit", status, flush=True)
        rc |= status
    raise SystemExit(rc)
