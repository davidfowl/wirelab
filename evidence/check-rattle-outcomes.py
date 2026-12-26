"""Check Rattle exchange reports, then distinguish a wrong event from a wrong total."""
import argparse
import hashlib
import json
from pathlib import Path
from runpy import run_path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rattle_probe import OUT, PROJECT, ROOT, build, prepare, replace

sys.path.insert(0, str(ROOT))
from tests.library import outcomes


def mutate(work):
    # Leave the 503 on the wire, but label the refusal as a normal reply.
    server = work / "src/lib.rs"
    server.write_text(replace(server.read_text(),
                              "self.reserve(bytes, upload.is_some()) else {\n                exchange.outcome = ExchangeOutcome::Overloaded;",
                              "self.reserve(bytes, upload.is_some()) else {\n                exchange.outcome = ExchangeOutcome::Completed;"))
    # Restore the original misclassification when a valid Upgrade
    # decision arrives after stop. The response remains 500.
    server.write_text(replace(server.read_text(),
                              "if stopping {\n                    exchange.outcome = ExchangeOutcome::Cancelled;",
                              "if stopping {\n                    exchange.outcome = ExchangeOutcome::ApplicationFailed;"))
    # The refusal never uses Rejected. On a separate connection, preserve
    # the observer event and count that single rejection twice.
    metrics = work / "src/outcomes.rs"
    metrics.write_text(replace(metrics.read_text(),
                               "self.counts[outcome as usize].fetch_add(1, Ordering::Relaxed);",
                               "let n = if matches!(outcome, ExchangeOutcome::Rejected) { 2 } else { 1 };\n"
                               "        self.counts[outcome as usize].fetch_add(n, Ordering::Relaxed);"))


def detect(label, expected, check, *args):
    try:
        check(*args)
    except AssertionError as error:
        if str(error) != expected:
            raise
        print(f"Caught {label}: {error}", flush=True)
    else:
        raise AssertionError(f"{label} escaped detection")


def broken_control(binary):
    # overload checks HTTP 503 before checking the observer. group checks
    # the rejection and a successful sentinel before it compares all totals.
    detect("misreported 503", "expected ['Overloaded'], got ['Completed']",
           outcomes.overload, [binary, "--outcomes-buffered"])
    [first_byte] = [case for case in outcomes.RATTLE if case[0] == "first byte"]
    detect("double rejection count",
           "missing Counter({'total Rejected 1': 1}), unexpected Counter({'total Rejected 2': 1})",
           outcomes.group, [binary, "--outcomes"], [first_byte])
    detect("misreported shutdown during Upgrade",
           "stop gave stopped Drained with ['ApplicationFailed'], expected Drained with ['Cancelled']",
           outcomes.stopping_upgrade, [binary, "--outcomes"])


def build_control(base, graph_file):
    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    graph = json.loads(graph_file.read_text()) if graph_file else plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
        work = Path(tmp)
        prepare(work, base.resolve(strict=True))
        shutil.copytree(PROJECT / "checks", work / "checks")
        mutate(work)
        broken_control(build(work, graph))


def published(path):
    path = path.resolve(strict=True)
    data = path.read_bytes()
    if data != path.with_suffix(".verdict").read_bytes():
        raise ValueError(f"{path} differs from the native verdict")
    print(f"{path} SHA-256 {hashlib.sha256(data).hexdigest()}", flush=True)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rattle", type=Path, metavar="PATH", help="unaltered published handler_checks")
    control = parser.add_mutually_exclusive_group()
    control.add_argument("--build-control", action="store_true", help="build and detect all three regressions")
    control.add_argument("--broken-rattle", type=Path, metavar="PATH", help="published probe with both regressions")
    parser.add_argument("--rattle-base", type=Path, default=(PROJECT / "bazel-out").resolve().parent,
                        help="existing Bazel execution root with native dependencies")
    parser.add_argument("--rattle-graph", type=Path, help="matching aquery JSON for --build-control")
    args = parser.parse_args()
    if args.rattle_graph and not args.build_control:
        parser.error("--rattle-graph requires --build-control")
    healthy = published(args.rattle or args.rattle_base / OUT / "handler_checks")
    count = outcomes.check([healthy, "--outcomes"], rattle=True)
    print(f"Native Rattle {count} outcome schedules passed", flush=True)
    if args.build_control:
        build_control(args.rattle_base, args.rattle_graph)
    elif args.broken_rattle:
        broken_control(published(args.broken_rattle))
