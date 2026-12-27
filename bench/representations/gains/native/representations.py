"""Run the pinned checkout's in-memory representation tests with native Rattle."""
import argparse
import filecmp
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile


CASES = {
    "fc62fa15cc488ab87e4aaf76fb59d23b24ccb263": 20,
    "3df935bb050d78f93f70f7b9bb2984f687b96d04": 22,
}
COMPILER = "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0"
HARNESSES = ("representation_test_harness", "representation_test_io_harness")


def prepare(project):
    # Rattle disallows a partial move across Response's private fields.
    checks = project / "checks/representations.rs"
    text = checks.read_text()
    move = "|response| { bodies.push(response.body); Ok(()) }"
    take = "|mut response| { bodies.push(std::mem::take(&mut response.body)); Ok(()) }"
    if text.count(move) != 1:
        raise ValueError("expected one pipeline body transfer")
    checks.write_text(text.replace(move, take))

    # Use the normal :http11 contracts.
    build = project / "BUILD.bazel"
    build.write_text('load("@rattle//bazel:rules.bzl", "rattle_test")\n' + build.read_text() + """
rattle_library(
    name = "representation_checks",
    root = "checks/representations.rs",
    srcs = ["checks/representations.rs"],
    deps = ["@rattle//library/std", ":http11"],
    proofs = [],
    proved = True,
)

rattle_test(
    name = "representation_test",
    crate = ":representation_checks",
    proved = True,
)
""")


def verify(project, count):
    for name in HARNESSES:
        binary = project / "bazel-bin" / name
        if not filecmp.cmp(binary, binary.with_suffix(".verdict"), shallow=False):
            raise ValueError(f"{name} differs from verdict")
        # Rattle writes an empty IO harness when there are no IO clauses.
        if name == "representation_test_harness" and not binary.stat().st_size:
            raise ValueError("empty representation harness")
    lines = (project / "bazel-testlogs/representation_test/test.log").read_text().splitlines()
    if f"{count} passed, 0 failed" not in lines:
        raise ValueError(f"expected {count} passing representation tests")


SERVERS = ("wire", "hello", "store", "handler_checks", "client_example", "activation", "duplex_progress")


def verify_servers(project):
    for name in SERVERS:
        binary = project / "bazel-bin" / name
        if not binary.stat().st_size or not filecmp.cmp(binary, binary.with_suffix(".verdict"), shallow=False):
            raise ValueError(f"{name} empty or different from verdict")


def server_checks(project, bazel, options):
    root = project.parents[1]
    subprocess.run([*bazel, "build", *options, *(":" + name for name in SERVERS)], cwd=project, check=True)
    verify_servers(project)
    subprocess.run(["sha256sum", "bazel-bin/wire", "bazel-bin/hello"], cwd=project, check=True)
    subprocess.run([sys.executable, "-B", "evidence/check-rattle-borrow.py"], cwd=root, check=True)
    env = dict(os.environ, RATTLE_EXAMPLE="src/rattle/bazel-bin/hello", RATTLE_EXE="src/rattle/bazel-bin/wire")
    for suite in ("consumers", "handlers", "framing_edges", "early_refusal", "client_framing",
                  "chunk_metadata", "boundaries", "body_budget"):
        engine = "Native Rattle" if suite == "body_budget" else "rattle"
        subprocess.run([sys.executable, "-B", "-u", "-m", "tests.library." + suite, engine],
                       cwd=root, env=env, check=True)


def run(root, analysis_only, with_server=False):
    if not root.is_absolute():
        raise ValueError("expected an absolute checkout path")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if revision not in CASES or subprocess.check_output(["git", "status", "--porcelain"], cwd=root):
        raise ValueError("expected clean fc62fa15 or 3df935bb")
    if not analysis_only:
        with (root.parent / ".tools/rattle/rattle/build/rattle").open("rb") as compiler:
            if hashlib.file_digest(compiler, "sha256").hexdigest() != COMPILER:
                raise ValueError("unexpected Rattle compiler")

    # Keep MODULE.bazel's relative override. Archive tracked sources only.
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        paths = [] if with_server else ["src/rattle"]
        source = Path(tmp) / "source.tar"
        subprocess.run(["git", "archive", "--output", source, revision, *paths], cwd=root, check=True)
        with tarfile.open(source) as archive:
            archive.extractall(tmp, filter="data")
        project = Path(tmp) / "src/rattle"
        cache = Path(os.environ["XDG_CACHE_HOME"]) / "bazel"
        bazel = ["bazel", f"--output_user_root={cache}", f"--output_base={tmp}/output", "--batch"]
        # Bazel 9.3.1's host profiler can fail where network interfaces are hidden.
        options = ["--noexperimental_collect_system_network_usage", "--jobs=3"]
        # Build the untouched server targets first. Only the test harness needs
        # the extra targets. Both invocations use this revision's private output.
        if with_server and not analysis_only:
            server_checks(project, bazel, options)
        prepare(project)
        if analysis_only:
            query = 'mnemonic("RattleVerdict", deps(:representation_test))'
            graph = subprocess.check_output(bazel + ["aquery", *options, query], cwd=project, text=True)
            for name in HARNESSES:
                if f"  Target: //:{name}" not in graph.splitlines():
                    raise ValueError(f"missing verdict action for {name}")
            print(f"{revision} both harness verdict actions present (graph only)")
            return
        subprocess.run(bazel + ["test", *options, "--nocache_test_results", "--test_output=all",
                                ":representation_test"], cwd=project, check=True)
        verify(project, CASES[revision])
        print(f"{revision} verdicts match, {CASES[revision]} native representation tests passed")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("checkout", type=Path)
    cli.add_argument("--analysis-only", action="store_true", help="show the action graph without compiling")
    cli.add_argument("--with-server", action="store_true", help="also verify the seven ordinary binaries first")
    args = cli.parse_args()
    run(args.checkout, args.analysis_only, args.with_server)
