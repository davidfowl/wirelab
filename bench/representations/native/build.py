"""Build the four Rattle trials from this checkout, with no proof verdict."""
import argparse
from functools import partial
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.fragments.build import LARGE, TEXT
from bench.representations.lifetime.rattle.build import compile_rust
from bench.representations.once.selected import edit
from bench.representations.paths import build as paths

STUDIES = Path(__file__).resolve().parents[1]
ROOT = STUDIES.parents[1]
CHANGES = {
    "storage": {"message.rs"},
    "classification": {"lib.rs", "message.rs"},
    "lifetime": {"message.rs", "request_body.rs"},
    "fragments": {"endpoints.rs", "lib.rs"},
}


def configure(work, trial, *, study):
    src = work / "src/rattle"
    if trial:
        patch = STUDIES / study / "rattle/trial.patch"
        # A temporary tree under another Git checkout can silently skip patches.
        subprocess.run(["git", "apply", patch], check=True, cwd=work,
                       env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(work.parent)))
        changed = {path.name for path in (src / "src").glob("*.rs")
                   if path.read_bytes() != (ROOT / path.relative_to(work)).read_bytes()}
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
        shutil.copytree(ROOT / "src/rattle/src", src / "src")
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
