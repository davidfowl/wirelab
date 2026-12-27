"""Build the four historical Rattle trials, with no proof verdict.

The public e358916 library predates the listener changes and the contiguous
field optimization. All timing and capacity consumers use that exact source
tree and the patches in this checkout. Shallow clones may need to fetch the
commit first. This script only reads local Git objects.
"""
import argparse
from functools import cache, partial
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory, gettempdir

from bench.representations.fragments.build import LARGE, TEXT
from bench.representations.lifetime.rattle.build import compile_rust
from bench.representations.once.selected import edit
from bench.representations.paths import build as paths

STUDIES = Path(__file__).resolve().parents[1]
ROOT = STUDIES.parents[1]
REVISION = "e3589160e3c623fb9b7dd0a1c0a51f0aab2fd14b"
TREE = "773197b8713bf5eba47bf57925f62c1949968b77"
CHANGES = {
    "storage": {"message.rs"},
    "classification": {"lib.rs", "message.rs"},
    "lifetime": {"message.rs", "request_body.rs"},
    "fragments": {"endpoints.rs", "lib.rs"},
}


@cache
def historical_sources():
    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=ROOT,
                                       env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))

    try:
        tree = git("rev-parse", "--verify", REVISION + ":src/rattle").decode().strip()
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f"fetch the public Rattle baseline {REVISION} before building") from error
    if tree != TREE:
        raise ValueError("unexpected Rattle source tree")
    files = {}
    for entry in git("ls-tree", "-rz", TREE).split(b"\0")[:-1]:
        record, name = entry.decode("ascii").split("\t")
        mode, kind, oid = record.split()
        if (mode, kind) != ("100644", "blob") or not re.fullmatch(r"(?:[\w-]+/)*[.\w-]+", name) or name in (".", ".."):
            raise ValueError(f"unexpected Rattle entry: {name}")
        files[name] = git("cat-file", "blob", oid)
    if not {"src/lib.rs", "BUILD.bazel", "MODULE.bazel"} <= files.keys():
        raise ValueError("missing Rattle library")
    return files


def install_sources(work):
    # paths.build supplies a temporary sibling of the checkout. Compatibility
    # builds use an empty system temporary directory. Never edit a checkout.
    work = work.absolute()
    src = work / "src/rattle"
    if (work.parent not in (ROOT.parent, Path(gettempdir())) or work == ROOT or
            not work.is_dir() or not work.name.startswith("tmp") or (work / ".git").exists() or
            (work / "current-source").exists() or src.resolve() != src):
        raise ValueError("expected a disposable Rattle build directory")
    files = historical_sources()
    if src.exists():
        # Move the copied tree aside so even new modules cannot leak into a trial.
        src.rename(work / "current-source")
    for name, data in files.items():
        target = src / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as file:
            file.write(data)
    return {name.removeprefix("src/"): data for name, data in files.items() if name.startswith("src/")}


def apply_patch(work, patch):
    # A temporary tree under another Git checkout can silently skip patches.
    subprocess.run(["git", "apply", patch], check=True, cwd=work,
                   env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(work.parent)))


def configure(work, trial, *, study):
    baseline = install_sources(work)
    src = work / "src/rattle"
    if trial:
        patch = STUDIES / study / "rattle/trial.patch"
        apply_patch(work, patch)
        actual = {str(path.relative_to(src / "src")): path.read_bytes()
                  for path in (src / "src").rglob("*.rs")}
        changed = {name for name in actual.keys() | baseline.keys() if actual.get(name) != baseline.get(name)}
        if changed != CHANGES[study]:
            raise ValueError(f"unexpected {study} changes: {sorted(changed)}")

    consumer = src / "examples/hello.rs"
    consumer.parent.mkdir(exist_ok=True)
    shutil.copyfile(STUDIES / "specialize/routes.rs", consumer)
    if study == "fragments":
        # Match fragments.build.routes without its C# and Blood fixtures.
        marker = '        .repeated("POST", "/echo"'
        for method in ("GET", "HEAD"):
            for path, text in [("/", "Hello World!"), ("/unicode", TEXT), ("/empty", ""), ("/large", LARGE)]:
                if (method, path) != ("GET", "/"):
                    edit(consumer, marker, f'        .fixed_text("{method}", "{path}", "{text}", 0, None)?\n' + marker)


def compatibility(dest, trial, prepare):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        src = work / "src/rattle"
        prepare(work, trial)
        lib = src / "libhttp11.rlib"
        compile_rust(src, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", lib)
        compile_rust(src, "--extern", f"http11={lib}", "examples/hello.rs", "-o", dest / "rust")


def build(output, compat=False):
    output = output.absolute()
    if output.is_symlink() or (output.exists() and any(output.iterdir())):
        raise FileExistsError(f"expected an empty output directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    engine = "rust" if compat else "native"
    # Publish only the complete matrix. The first three trials use identical routes.
    with TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)
        for study in CHANGES:
            prepare = partial(configure, study=study)
            for version in ("before", "after"):
                dest = stage / study / version
                dest.mkdir(parents=True)
                binary = dest / engine
                trial = version == "after"
                if not trial and study in ("classification", "lifetime"):
                    shutil.copy(stage / "storage/before" / engine, binary)
                elif compat:
                    compatibility(dest, trial, prepare)
                else:
                    paths.build(ROOT, dest, trial, True, prepare=prepare)
                if not binary.is_file() or not binary.stat().st_size or not os.access(binary, os.X_OK):
                    raise RuntimeError(f"missing executable {binary}")
        stage.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compat", action="store_true", help="build rustc compatibility consumers only")
    args = parser.parse_args()
    build(args.output, args.compat)
