"""Check native Rattle body reads at deadline and at forced cancellation."""
import argparse
from pathlib import Path
from runpy import run_path
import shutil
import subprocess
import sys
import tempfile

from rattle_probe import PROJECT, ROOT, build, prepare, replace

LIMIT = 1_000_000_000


def prepare_clock(work, base, stale):
    prepare(work, base)
    (work / "checks").mkdir()
    shutil.copyfile(ROOT / "tests/library/rattle/late_reads.rs", work / "checks/handler.rs")
    phase = work / "src/phase.rs"
    code = replace(phase.read_text(), "pub trait TimedRead: Read {", """use std::sync::atomic::{AtomicUsize, Ordering};

pub trait TimedRead: Read {
    fn test_clock(&self) -> Option<Arc<AtomicUsize>> { None }""")
    code = replace(code, "start: Instant,", "start: Instant, scripted: Option<(Arc<AtomicUsize>, usize)>,")
    code = replace(code, "start: Instant::now(),", "start: Instant::now(), scripted: None,")
    code = replace(code, "Self { reader, budget: Budget::start(timeout),", """let mut budget = Budget::start(timeout);
        if let Some(now) = reader.get_ref().test_clock() {
            let start = now.load(Ordering::SeqCst);
            budget.scripted = Some((now, start));
        }
        Self { reader, budget,""")
    code = replace(code, "self.start.elapsed().as_nanos()", """match &self.scripted {
            Some((now, start)) => (now.load(Ordering::SeqCst) - *start) as u128,
            None => self.start.elapsed().as_nanos(),
        }""")
    if stale:
        # 'left' came from the correct clock contract before the refill.
        code = replace(code, "if self.budget.remaining() == 0 {", "if left == 0 {")
    phase.write_text(code)


def run_clock(work, graph, keep):
    binary = build(work, graph)
    if keep is not None:
        with keep.open("xb") as out:
            out.write(binary.read_bytes())
        keep.chmod(0o700)
    return subprocess.check_output([binary], text=True, timeout=60).splitlines()


def expected(mode, cut, tick, *, live):
    if live:
        events = {"buffer": "BN", "pull": "SabcdEN", "drain": "SEN"}[mode]
    else:
        prefix = {"fixed-last": "abc", "chunk-last": "abc", "trailer": "abcd"}.get(cut, "")
        events = {"buffer": "", "pull": "S" + prefix + "F", "drain": "SF"}[mode]
    result = "true" if live else "false"
    return f"{mode},{cut},{tick},{events},{result},{result}"


def check(lines, stale):
    cases = [(mode, cut, tick)
             for mode in ("buffer", "pull", "drain")
             for cut in ("fixed", "fixed-last", "chunk", "chunk-last", "trailer")
             for tick in (LIMIT-1, LIMIT, LIMIT+1)]
    if len(lines) != len(cases):
        raise ValueError(f"Expected {len(cases)} results, got {len(lines)}")
    failures = 0
    for line, (mode, cut, tick) in zip(lines, cases):
        baseline = expected(mode, cut, tick, live=tick < LIMIT)
        want = baseline
        if stale and tick >= LIMIT:
            # Bytes at hand are taken without another look at the clock, so
            # nothing after this one check catches them.
            want = expected(mode, cut, tick, live=True)
        if line != want:
            raise ValueError(f"Expected {want!r}, got {line!r}")
        failures += line != baseline
    print(f"{len(cases)} schedules, {failures} violations of the publication rule")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", type=Path, default=(PROJECT / "bazel-out").resolve().parent,
                        help="Bazel execution root with native dependencies built")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--keep", type=Path, help="new directory for independent replay of both verdicts")
    mode.add_argument("--cancel", action="store_true", help="run only the listener cancellation pair")
    args = parser.parse_args()
    if args.keep:
        args.keep.mkdir()
    base = args.base.resolve()
    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    graph = plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    if args.cancel:
        sys.path.insert(0, str(ROOT))
        from tests.library.rattle.cancel_reads import run_pair
        run_pair(base, graph)
        sys.exit(0)
    for stale in (False, True):
        print("Stale sample:", stale, flush=True)
        with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
            prepare_clock(Path(tmp), base, stale)
            destination = args.keep / ("stale" if stale else "original") if args.keep else None
            check(run_clock(Path(tmp), graph, destination), stale)
