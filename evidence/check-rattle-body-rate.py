"""Alter the Rattle body deadline rule and require controlled-clock schedules to notice.

A body earns one second for every 64 KiB of content received (#101). Each
build uses the native Rattle actions. An altered build must fail the schedule
its change should break. A build failure or a hang is not a catch."""
from pathlib import Path
from runpy import run_path
import shutil
import subprocess
import sys
import tempfile

from rattle_probe import PROJECT, ROOT, build, replace

COUNT = "60 body rate schedules passed"
CHANGES = {
    "nothing": None,
    "let any progress add a second": ("src/request_body.rs", "        if steps != 0 && !self.frozen { source.extend(steps); }\n",
        "        let _ = steps; source.extend(1);\n",
        "/buffer chunked=false paced width=1 total=8 "),
    "never move the deadline": ("src/request_body.rs", "        if steps != 0 && !self.frozen { source.extend(steps); }\n",
        "        let _ = steps;\n", "/buffer chunked=false split width=1 total=65540 early=65536 at=1999999999 "),
    "move the deadline by the declared length": ("src/request_body.rs",
        "        let before = self.earned / BODY_RATE_BYTES;\n",
        "        if self.earned == 0 { source.extend(self.length.unwrap_or(0) as u64 / BODY_RATE_BYTES); }\n        let before = self.earned / BODY_RATE_BYTES;\n",
        "/buffer chunked=false split width=1 total=65540 early=65535 at=1000000000 "),
    "count 32 KiB as 64 KiB": ("src/phase.rs", "pub const BODY_RATE_BYTES: u64 = 64 * 1024;",
        "pub const BODY_RATE_BYTES: u64 = 32 * 1024;", "/buffer chunked=false split width=1 total=65540 early=65536 at=2000000000 "),
}


def schedules(work, base, graph, prepare_clock, edit):
    prepare_clock(work, base, False)
    shutil.copyfile(ROOT / "tests/library/rattle/body_rate.rs", work / "checks/handler.rs")
    if edit:
        file, old, new, _ = edit
        (work / file).write_text(replace((work / file).read_text(), old, new))
    return subprocess.run([build(work, graph)], text=True, capture_output=True, timeout=120)


if __name__ == "__main__":
    base = (Path(sys.argv[1]) if len(sys.argv) > 1 else (PROJECT / "bazel-out").resolve().parent).resolve()
    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    graph = plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    prepare_clock = run_path(str(ROOT / "evidence/check-rattle-read.py"))["prepare_clock"]
    for name, edit in CHANGES.items():
        with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
            done = schedules(Path(tmp), base, graph, prepare_clock, edit)
        failures = [line for line in done.stdout.splitlines() if line.startswith("body rate: ")]
        if edit is None:
            if done.returncode or COUNT not in done.stdout:
                raise RuntimeError(done.stdout + done.stderr)
            print(done.stdout.strip(), flush=True)
        elif done.returncode != 1 or not any(edit[3] in line for line in failures):
            raise RuntimeError(f"not caught: {name}\n{done.stdout}{done.stderr}")
        else:
            print(f"caught: {name} ({len(failures)} schedules, first: {failures[0][11:]})", flush=True)
