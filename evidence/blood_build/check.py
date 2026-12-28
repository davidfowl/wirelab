"""Build the public Blood example and the 103 host twice from committed sources."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
APPS = {"hello": "examples/blood", "hints": "tests/server/hints/blood"}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def replay(root, name, exe):
    if name == "hello":
        args = ["tests.library.consumers", "blood"]
    else:
        args = ["tests.server.hints.run", exe]
    subprocess.run([sys.executable, "-m", *args], cwd=root, check=True, timeout=180,
                   env=dict(os.environ, BLOOD_EXAMPLE=str(exe)))


def build(root, name, label):
    app = root / APPS[name]
    exe = app / name
    subprocess.run(["blood", "build", "--release", "-o", name], cwd=app, check=True, timeout=300)
    # Blood 0.0.19 chooses an owner for executable builds. Observe before
    # the separate IR export can populate another store.
    cache = app / ".blood/store-main/k2-cache"
    private = (cache / "build/cursor/HEAD").is_file()
    selected = (cache / "selected-build/HEAD").is_file()
    # A build after check may use either store. A first build has only its own.
    if private == selected or (label == "empty" and selected):
        raise RuntimeError(f"{label} {name}: unexpected store, private={private} selected={selected}")
    binary = digest(exe)
    print(label, name, "private" if private else "workspace", exe.stat().st_size, binary, flush=True)
    replay(root, name, exe)
    # A separate compiler invocation. Equal exported IR does not imply equal executables.
    modules = {}
    if name == "hints":
        out = root / label
        subprocess.run(["blood", "build", "--emit", "ir", "-o", out], cwd=app, check=True, timeout=300)
        modules = {p.name: digest(p) for p in out.glob("*.ll")}
        if not modules:
            raise RuntimeError("no LLVM modules emitted")
        print(label, len(modules), "LLVM modules", flush=True)
        verify = [sys.executable, "-m", "tests.server.hints.ir", "--modules", out]
        subprocess.run(verify, cwd=root, check=True, timeout=600)
        if label == "empty":
            # The admission guard alone survived removing the entry module.
            # This export belongs to the disposable control build.
            entry, = out.glob("*-entry.ll")
            entry.rename(out / "entry.held")
            result = subprocess.run(verify, cwd=root, capture_output=True, text=True, timeout=600)
            if not result.returncode or "differ from the Blood manifest" not in result.stderr:
                raise RuntimeError(f"Missing entry control failed: {result.stderr}")
            print("Missing entry module rejected by inventory", flush=True)
    return binary, modules, private


def fresh(source, name, label, contrast=False):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        subprocess.run(["tar", "-xf", "-"], cwd=root, input=source, check=True)
        app = root / APPS[name]
        for command in ("check", "lint"):
            subprocess.run(["blood", command], cwd=app, check=True, timeout=300)
        if contrast:
            # Keep every other input in place. Only move stores in our private tree.
            store = app / ".blood"
            store.rename(root / "primed")
            with tempfile.TemporaryDirectory(dir=root) as scratch:
                control = build(root, name, "empty")
                store.rename(Path(scratch) / "direct")
            (root / "primed").rename(store)
        result = build(root, name, label)
        if contrast:
            print("Empty versus restored store. Same executable?", control[0] == result[0],
                  "Same LLVM modules?", control[1] == result[1], flush=True)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contrast", action="store_true", help="also set aside and restore the hints store")
    parser.add_argument("apps", nargs="*", help="hello or hints (default both)")
    args = parser.parse_args()
    if set(args.apps) - APPS.keys():
        parser.error("expected hello or hints")
    if args.contrast and args.apps and "hints" not in args.apps:
        parser.error("--contrast needs the hints host")
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
        parser.error("the socket checks require Python assertions")
    if any(os.environ.get(key) for key in ("BLOOD_DB", "BLOOD_STORE_BRANCH", "BLOOD_OBJ_CACHE")):
        parser.error("unset Blood store and object cache overrides first")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    source = subprocess.check_output(["git", "archive", revision, "--", "*.blood", "tests/*.py",
                                      "conformance/*.py", "tests/server/hints/guard.template",
                                      "verification/*.py", "lean/*EarlyHints.lean"], cwd=ROOT)
    print("Committed sources", revision, flush=True)
    subprocess.run(["blood", "--version"], check=True)
    print("Compiler SHA-256", digest(Path(shutil.which("blood"))), flush=True)
    for name in args.apps or APPS:
        first = fresh(source, name, "first")
        second = fresh(source, name, "second", args.contrast and name == "hints")
        if first[0] != second[0]:
            raise RuntimeError(f"{name} executable differs across clean builds")
        if first[2] != second[2]:
            raise RuntimeError(f"{name} used a different store in each clean build")
        if first[1] != second[1]:
            raise RuntimeError(f"{name} LLVM modules differ across clean builds")
        print(name, "matched across two fresh trees", flush=True)


if __name__ == "__main__":
    main()
