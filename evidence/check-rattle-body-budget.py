"""Run the native budget probe, then give each server a private counter."""
import argparse
from pathlib import Path
from runpy import run_path
import shutil
import sys
import tempfile

from rattle_probe import OUT, PROJECT, ROOT, build, prepare, replace

sys.path.insert(0, str(ROOT))
from tests.library.body_budget import check


def verify(base):
    # Exercise the same verdict that served the public conformance checks.
    binary = base / OUT / "handler_checks"
    if binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
        raise ValueError("Published probe differs from the native verdict")
    check([binary, "--body-budget"], separate_stream=True)
    print("9 shared body budget checks passed", flush=True)

    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    graph = plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
        work = Path(tmp)
        prepare(work, base)
        shutil.copytree(PROJECT / "checks", work / "checks")
        path = work / "src/lib.rs"
        # Keep the reported balance, constructor checks and refund logic.
        # Change only which counter the decoder actually reserves against.
        path.write_text(replace(path.read_text(),
                                "Some(budget) => &budget.shared.available,",
                                "Some(_) => &self.private_available,"))
        mutated = build(work, graph)
        try:
            check([mutated, "--body-budget"], separate_stream=True)
        except AssertionError as error:
            if str(error) != "listeners, chunks need three: status 100, expected 503":
                raise
            print("Caught private counters:", error)
        else:
            raise AssertionError("The listeners did not detect an unshared budget")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", type=Path, default=(PROJECT / "bazel-out").resolve().parent,
                        help="Bazel execution root with native dependencies and handler_checks built")
    verify(parser.parse_args().base.resolve())
