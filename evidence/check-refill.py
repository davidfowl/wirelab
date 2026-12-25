"""Compare the uninstrumented native hello verdict with a stale-sample rebuild."""
import argparse
import hashlib
import os
from pathlib import Path
from runpy import run_path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "src/rattle"
OUT = Path("bazel-out/k8-fastbuild/bin")
sys.path.insert(0, str(ROOT))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rebuild(work, base, graph, stale):
    # Only dependencies of the http11 library are shared across the two
    # builds. The application, library and compiler caches are private.
    (work / OUT).mkdir(parents=True)
    for name in ("external", "clock", "reset", "chain", "upgrade", "lines", "framing",
                 "outbound", "declaration"):
        (work / OUT / name).symlink_to((base / OUT / name).resolve(strict=True))
    (work / "external").symlink_to((base / "external").resolve(strict=True))
    for name in ("src", "proofs", "examples"):
        shutil.copytree(PROJECT / name, work / name)
    if stale:
        phase = work / "src/phase.rs"
        text = phase.read_text()
        post = "if self.budget.remaining() == 0 {"
        if text.count(post) != 1:
            raise ValueError("Expected a single post-refill observation")
        phase.write_text(text.replace(post, "if left == 0 {"))

    targets = {t["id"]: t["label"] for t in graph["targets"]}
    for crate, stages in (("http11", ("Interface", "Bodies", "Contracts", "Theorem", "Typing")),
                          ("hello", ("Bodies", "Theorem", "Verdict"))):
        for stage in stages:
            [action] = [a for a in graph["actions"] if targets[a["targetId"]] == "//:" + crate
                        and a["mnemonic"] == "Rattle" + stage]
            args = action["arguments"]
            if args[:4] != [str(OUT / "external/rattle+/rattle"), stage.lower(), "--crate-name", crate]:
                raise ValueError("Unexpected native action")
            env = dict(os.environ, **{v["key"]: v["value"] for v in action.get("environmentVariables", [])})
            print(crate, stage, flush=True)
            subprocess.run(args, cwd=work, env=env, check=True, timeout=600)
            cache = work / OUT / f"{crate}.{stage.lower()}.cache"
            if cache.is_dir() and not cache.is_symlink():
                shutil.rmtree(cache)
    return work / OUT / "hello.verdict"


def compile_pair(base, directory):
    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    graph = plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    print("compiler", digest(base / OUT / "external/rattle+/rattle"))
    published = base / OUT / "hello"
    if published.read_bytes() != published.with_suffix(".verdict").read_bytes():
        raise ValueError("Published hello differs from its verdict")
    for name in ("original", "stale"):
        with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
            verdict = rebuild(Path(tmp), base, graph, name == "stale")
            print(name, digest(verdict), flush=True)
            if (verdict.read_bytes() == published.read_bytes()) != (name == "original"):
                raise ValueError("Expected only the original rebuild to match the published server")
            with (directory / name).open("xb") as out:
                out.write(verdict.read_bytes())


def check_module(work, module):
    run = subprocess.run(["lean", "-o", module + ".olean", module + ".lean"], cwd=work,
                         env=dict(os.environ, LEAN_PATH=str(work)), text=True, timeout=120,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if run.returncode or "sorryAx" in run.stdout:
        raise ValueError(run.stdout)
    if module in ("Refill", "NativeReader"):
        print(run.stdout, end="")


def proof(work, pair):
    from verification.clock_contract import translate
    from verification.refill import extract, controls, BUFFER

    source = PROJECT / "clock/src/lib.rt"
    (work / "ClockSpec.lean").write_text(translate(source.read_text()))
    check_module(work, "ClockSpec")
    for module in ("PhaseClock", "ClockBridge", "Refill"):
        shutil.copyfile(ROOT / "lean" / (module + ".lean"), work / (module + ".lean"))
        check_module(work, module)

    lines = ["import Refill", "open Refill"]

    def emit(label, paths):
        rows = ["[" + ", ".join(row) + "]" for row in paths]
        print(f"{label}: {len(rows)} symbolic paths", *sorted(set(rows)), sep="\n  ")
        lines.append(f"def {label} : List Trace := [\n  " + ",\n  ".join(rows) + "]")

    def reject(label, paths):
        # Failure to decode is not a passing negative control. Require a
        # modeled publication enabled with one unit left before and zero after.
        emit(label, paths)
        lines.append(f"""
theorem {label}Rejected : checked {label} = false := by decide
theorem {label}Late :
    {label}.any (fun p => enabled 1 0 p && p.getLast? == some .publish) = true := by decide
#print axioms {label}Rejected
#print axioms {label}Late""")

    for name in ("original", "stale"):
        binary = pair / name
        print(name, digest(binary))
        for target, paths in sorted(extract(binary).items()):
            label = name + ("Generic" if target == BUFFER else "Socket")
            if name == "stale":
                reject(label, paths)
                continue
            emit(label, paths)
            lines.append(f"""
theorem {label}Valid : checked {label} = true := by decide
def {label}Publication := @publish_iff {label} {label}Valid
#print axioms {label}Publication""")
    for label, paths in controls(pair / "original"):
        reject(label, paths)
    (work / "NativeReader.lean").write_text("\n".join(lines) + "\n")
    check_module(work, "NativeReader")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", type=Path, default=(PROJECT / "bazel-out").resolve().parent,
                        help="Bazel execution root with a built hello target")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--keep", type=Path, help="retain both verdicts and generated Lean in a new directory")
    mode.add_argument("--replay", type=Path, help="check a saved pair without rebuilding")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        pair = args.replay or args.keep or work
        if args.keep:
            args.keep.mkdir()
        if not args.replay:
            compile_pair(args.base.resolve(), pair)
        proof(work, pair)
        if args.keep:
            shutil.copyfile(work / "NativeReader.lean", pair / "NativeReader.lean")
