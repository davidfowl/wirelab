"""Replay native Rattle actions with a controlled clock, then a stale time sample."""
import argparse
import hashlib
import os
from pathlib import Path
from runpy import run_path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "src/rattle"
OUT = Path("bazel-out/k8-fastbuild/bin")
LIMIT = 1_000_000_000


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one occurrence of {old!r}")
    return text.replace(old, new)


def prepare(work, base, stale):
    (work / OUT).mkdir(parents=True)
    for dependency in ("external", "clock", "reset", "chain", "upgrade", "lines", "framing",
                       "outbound", "declaration"):
        (work / OUT / dependency).symlink_to((base / OUT / dependency).resolve(strict=True))
    (work / "external").symlink_to((base / "external").resolve(strict=True))
    shutil.copytree(PROJECT / "src", work / "src")
    (work / "checks").mkdir()
    shutil.copyfile(ROOT / "tests/library/rattle/late_reads.rs", work / "checks/handler.rs")
    phase = work / "src/phase.rs"
    code = replace(phase.read_text(), "pub trait TimedRead: Read {", """use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};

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


def build(work, graph, keep):
    targets = {t["id"]: t["label"] for t in graph["targets"]}
    for name, stages in (("http11", ("Interface", "Bodies", "Contracts", "Theorem", "Typing")),
                         ("handler_checks", ("Bodies", "Theorem", "Verdict"))):
        for stage in stages:
            [action] = [a for a in graph["actions"] if targets[a["targetId"]] == "//:" + name
                        and a["mnemonic"] == "Rattle" + stage]
            args = action["arguments"]
            if args[:4] != [str(OUT / "external/rattle+/rattle"), stage.lower(), "--crate-name", name]:
                raise ValueError("Unexpected native action")
            env = dict(os.environ, **{v["key"]: v["value"] for v in action.get("environmentVariables", [])})
            print(name, stage, flush=True)
            subprocess.run(args, cwd=work, env=env, check=True, timeout=600)
            cache = work / OUT / f"{name}.{stage.lower()}.cache"
            if cache.is_dir() and not cache.is_symlink():
                shutil.rmtree(cache)
    verdict = work / OUT / "handler_checks.verdict"
    binary = work / "probe"
    shutil.copyfile(verdict, binary)
    binary.chmod(0o700)
    print("Native verdict SHA-256", hashlib.sha256(verdict.read_bytes()).hexdigest(), flush=True)
    if keep is not None:
        with keep.open("xb") as out:
            out.write(verdict.read_bytes())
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
            if cut in ("chunk", "chunk-last"):
                # Another refill check precedes the delimiter. Only an
                # application pull exposes the bytes before that check.
                if mode == "pull":
                    want = f"pull,{cut},{tick},SabcdF,false,false"
            else:
                want = expected(mode, cut, tick, live=True)
        if line != want:
            raise ValueError(f"Expected {want!r}, got {line!r}")
        failures += line != baseline
    print(f"{len(cases)} schedules, {failures} violations of the publication rule")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", type=Path, default=(PROJECT / "bazel-out").resolve().parent,
                        help="Bazel execution root with native dependencies built")
    parser.add_argument("--keep", type=Path, help="new directory for independent replay of both verdicts")
    args = parser.parse_args()
    if args.keep:
        args.keep.mkdir()
    base = args.base.resolve()
    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    graph = plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    for stale in (False, True):
        print("Stale sample:", stale, flush=True)
        with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
            prepare(Path(tmp), base, stale)
            destination = args.keep / ("stale" if stale else "original") if args.keep else None
            check(build(Path(tmp), graph, destination), stale)
