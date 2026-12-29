"""Observe read failure timing in a private native Rattle test build (#111)."""
import argparse
from pathlib import Path
from runpy import run_path
import shutil
import subprocess
import sys
import tempfile

from rattle_probe import PROJECT, ROOT, build, replace

sys.path.insert(0, str(ROOT))
from tests.library import outcomes

NANOS = outcomes.SHORT * 1_000_000


def prepare_probe(work, base, changed):
    # Use the same per-reader clock hook as the successful-read probe. TCP
    # supplies no scripted clock, so the same binary can report live samples.
    run_path(str(ROOT / "evidence/check-rattle-read.py"))["prepare_clock"](work, base, False)
    shutil.copyfile(ROOT / "tests/library/rattle/read_errors.rs", work / "checks/handler.rs")
    shutil.copy(PROJECT / "checks/outcomes.rs", work / "checks")
    phase = work / "src/phase.rs"
    code = replace(phase.read_text(), "pub(super) fn remaining(&self) -> u64 {", """
    pub(super) fn remaining(&self) -> u64 { self.sample().1 }
    fn sample(&self) -> (u64, u64) {""")
    code = replace(code, "clock::remaining(self.limit, elapsed)",
                   "(elapsed, clock::remaining(self.limit, elapsed))")
    code = replace(code, "let left = self.budget.remaining();", """let (before, left) = self.budget.sample();
        if left == 0 {
            eprintln!("phase,before,0,{},{before},{left}", self.budget.limit);
        }""")
    # Setup errors return before the production reader samples time again.
    # A diagnostic-only sample here must never affect the classification.
    code = replace(code, "self.read_error = Some(error.kind());\n                    return Err(error);", """let (elapsed, remaining) = self.budget.sample();
                    let errno = error.raw_os_error().unwrap_or(0);
                    eprintln!("phase,setup,{errno},{},{elapsed},{remaining}", self.budget.limit);
                    self.read_error = Some(error.kind());
                    return Err(error);""")
    # Preserve the result and reuse the decision's own monotonic sample.
    # Recording only the returned error would lose errno at equality.
    code = replace(code, "if self.budget.remaining() == 0 {", """let (elapsed, remaining) = self.budget.sample();
        if result.is_err() || remaining == 0 {
            let errno = result.as_ref().err().and_then(|e| e.raw_os_error()).unwrap_or(0);
            eprintln!("phase,read,{errno},{},{elapsed},{remaining}", self.budget.limit);
        }
        if remaining == 0 {""")
    if changed:
        code = replace(code, "if remaining == 0 {", "if remaining == 0 && result.is_ok() {")
    phase.write_text(code)


def scripted(binary, changed):
    result = subprocess.run([binary], text=True, capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    # Generate expected outcomes from the operation, the injected completion
    # instant and the configured duration, independently of the reported clock.
    cases = [(mode, op, errno, tick)
             for mode in ("buffer", "pull", "drain")
             for op in ("setup", "read")
             for errno in (11, 4, 110, 5)
             for tick in (NANOS - 1, NANOS, NANOS + 1)]
    differences = 0
    diagnostics = iter(result.stderr.splitlines())
    for case, actual in zip(cases, result.stdout.splitlines(), strict=True):
        mode, op, errno, tick = case
        samples = [f"phase,{op},{errno},{NANOS},{tick},{max(0, NANOS - tick)}"]
        # Only an interrupted read that is in time is tried again, and the
        # deadline ends that try.
        again = op == "read" and errno == 4 and tick < NANOS
        if again:
            samples.append(f"phase,read,11,{NANOS},{NANOS},0")
        # Without the look at the clock after a failure, an interrupted read
        # that is late is tried again too. The look before the try stops it.
        late = changed and op == "read" and errno == 4 and tick >= NANOS
        if late:
            samples.append(f"phase,before,0,{NANOS},{tick},0")
        for sample in samples:
            diagnostic = next(diagnostics, None)
            if diagnostic != sample:
                raise AssertionError(f"{case}: expected {sample}, saw {diagnostic!r}")
        expired = op == "read" and (tick >= NANOS or again)
        expected = "BodyTimeout" if expired else "TransportFailed"
        prefix = f"{mode},{op},{errno},{tick},"
        if actual == prefix + expected:
            continue
        if not (changed and expired and not late and actual == prefix + "TransportFailed"):
            raise AssertionError(f"{case}: expected {expected}, saw {actual!r}")
        differences += 1
    if extra := list(diagnostics):
        raise AssertionError(f"unexpected reads: {extra}")
    if changed and differences != 21:
        raise AssertionError(f"expected 21 late read errors to change, saw {differences}")
    print(f"{len(cases)} controlled failures, {differences} misclassifications", flush=True)


def live(binary, buffered):
    # The same adapter and incomplete request as tests.library.outcomes.
    # One worker, one body and one fresh GET. Keep a separate log per process
    # and always print the first observation, even when the assertion fails.
    flag = "--outcomes-buffered" if buffered else "--outcomes"
    [case] = [row for row in outcomes.DEADLINES["body"] if row[0] == "body"]
    with tempfile.TemporaryFile(mode="w+") as diagnostics:
        try:
            with outcomes.Server([binary, flag], body=True, diagnostics=diagnostics) as server:
                outcomes.run(server, *case)
                server.stop("Drained")
        finally:
            diagnostics.seek(0)
            lines = diagnostics.read().splitlines()
            print(flag, lines, flush=True)
    if len(lines) != 1:
        raise AssertionError(f"{flag}: expected a single phase observation")
    tag, operation, errno, limit, elapsed, remaining = lines[0].split(",")
    if buffered:
        # The connection waited without a worker (#291). The one that ends it
        # finds the deadline passed and does not read.
        if (tag, operation, int(errno)) != ("phase", "before", 0):
            raise AssertionError(f"{flag}: expected no read after the deadline")
    elif (tag, operation, int(errno)) != ("phase", "read", 11):
        raise AssertionError(f"{flag}: expected Linux EAGAIN from the stalled read")
    if int(limit) != NANOS or int(elapsed) < NANOS or int(remaining) != 0:
        raise AssertionError(f"{flag}: inconsistent deadline sample")


def check(binary, changed):
    scripted(binary, changed)
    if not changed:
        for buffered in (True, False):
            live(binary, buffered)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", type=Path, default=(PROJECT / "bazel-out").resolve().parent)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--keep", type=Path, help="new directory in which to save both native verdicts")
    source.add_argument("--replay", type=Path, help="rerun a previously built pair")
    args = parser.parse_args()
    if not args.replay:
        plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
        graph = plan["query"](PROJECT)
        plan["audit"](graph, PROJECT)
        if args.keep:
            args.keep.mkdir()
    for name in ("original", "changed"):
        changed = name == "changed"
        if args.replay:
            check((args.replay / name).resolve(), changed)
            continue
        with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
            work = Path(tmp)
            prepare_probe(work, args.base.resolve(), changed)
            binary = build(work, graph)
            if args.keep:
                shutil.copy(binary, args.keep / name)
            check(binary, changed)
