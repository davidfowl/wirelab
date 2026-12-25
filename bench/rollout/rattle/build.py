"""Build the rollout probe against two revisions of the native Rattle library."""
from hashlib import sha256
from pathlib import Path
from runpy import run_path
import io
import os
import shutil
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PROJECT = ROOT / "src/rattle"
OUT = Path("bazel-out/k8-fastbuild/bin")
COMPILER = OUT / "external/rattle+/rattle"
SHARED = ("clock", "reset", "chain", "upgrade", "lines", "framing", "declaration")
LIBRARY = ("Interface", "Bodies", "Contracts", "Theorem", "Typing")


def native(graph, base, work, destination, *, before_activation=False):
    # Only outbound and the main library changed since the old revision.
    # The standard library and unchanged contract dependencies come from
    # a native build of :hello. Keep their output directories read-only.
    out = work / OUT
    (out / "outbound").mkdir(parents=True)
    for name in (*SHARED, "external"):
        (out / name).symlink_to((base / OUT / name).resolve(strict=True))
    (work / "external").symlink_to((base / "external").resolve(strict=True))
    # Reuse the proved public example target, never the example executable.
    if before_activation:
        # The original public API cannot compile the additional constructor.
        probe = subprocess.check_output(
            ["git", "show", "d32eb5e5af07196156039cb37a548524b8586fe6:bench/rollout/rattle/rollout.rs"],
            cwd=ROOT)
        (work / "examples/hello.rs").write_bytes(probe)
    else:
        shutil.copyfile(HERE / "rollout.rs", work / "examples/hello.rs")
    targets = {t["id"]: t["label"] for t in graph["targets"]}
    for name, stages in (("outbound", LIBRARY), ("http11", LIBRARY),
                         ("hello", ("Bodies", "Theorem", "Verdict"))):
        label = "//outbound:outbound" if name == "outbound" else "//:" + name
        for stage in stages:
            [action] = [a for a in graph["actions"] if targets[a["targetId"]] == label
                        and a["mnemonic"] == "Rattle" + stage]
            args = action["arguments"]
            if before_activation and name == "http11" and stage == "Theorem":
                # 4d43be2 predates both the listener syscalls and their proof.
                # Reproduce that revision's action. Still require Theorem and
                # Typing, and never substitute current sources into the old tree.
                index = args.index("Lib.antt=proofs/Lib.antt")
                if args[index - 1] != "--antt" or (work / "proofs/Lib.antt").exists():
                    raise ValueError("Unexpected proof inputs for the historic listener")
                args = args[:index - 1] + args[index + 1:]
            if args[:4] != [str(COMPILER), stage.lower(), "--crate-name", name]:
                raise ValueError(f"Unexpected {name} {stage} tool")
            if {"--axiom", "--unproved", "--trial"}.intersection(args):
                raise ValueError("Unexpected proof option")
            env = dict(os.environ, **{v["key"]: v["value"] for v in action.get("environmentVariables", [])})
            print(destination.name, name, stage, flush=True)
            subprocess.run(args, cwd=work, env=env, check=True, timeout=900)
            # Intermediate caches are private to this one-use build.
            parent = out / "outbound" if name == "outbound" else out
            cache = parent / f"{name}.{stage.lower()}.cache"
            if cache.is_dir() and not cache.is_symlink():
                shutil.rmtree(cache)
    shutil.copyfile(out / "hello.verdict", destination)
    destination.chmod(0o700)
    print(destination.name, sha256(destination.read_bytes()).hexdigest(), flush=True)
    return [str(destination)]


def pair(work, old, *, graph=None, base=None):
    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    if graph is None:
        graph = plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    if base is None:
        base = (PROJECT / "bazel-out").resolve(strict=True).parent
    print("native compiler", sha256((base / COMPILER).read_bytes()).hexdigest(), flush=True)
    # Reject a new dependency revision instead of silently testing the old
    # HTTP implementation against the new revision's helper contracts.
    subprocess.run(["git", "diff", "--exit-code", "--quiet", old, "--",
                    *(f"src/rattle/{name}" for name in (*SHARED, "MODULE.bazel", ".bazelversion"))],
                   cwd=ROOT, check=True)
    commands = {}
    for key in ("o", "n"):
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            root = Path(tmp)
            if key == "o":
                archive = subprocess.check_output(["git", "archive", old, "src/rattle"], cwd=ROOT)
                with tarfile.open(fileobj=io.BytesIO(archive)) as files:
                    files.extractall(root, filter="data")
            else:
                shutil.copytree(PROJECT, root / "src/rattle", ignore=shutil.ignore_patterns("bazel-*"))
            before_activation = key == "o" and old == "4d43be2d2766796c89c485bdbdd07d8684040d64"
            commands[key] = native(graph, base, root / "src/rattle", work / ("rollout-" + key),
                                   before_activation=before_activation)
    return commands
