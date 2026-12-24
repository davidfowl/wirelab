"""Compile the public server example and try to extend its callback's borrow."""
from pathlib import Path
import argparse
import subprocess
import tempfile

PROJECT = Path(__file__).resolve().parents[1] / "src/rattle"


def check(base, work):
    out = base / "bazel-out/k8-fastbuild/bin"
    native = out / "external/rattle+"
    dependencies = [native / "library/core/core", native / "library/std/std", out / "http11"]
    args = [native / "rattle", "bodies", "--crate-name", "example", "--threads", "1"]
    for flag, suffix in (("--interface", ".rti"), ("--codegen-interface", ".rtc")):
        for library in dependencies:
            args.extend([flag, library.with_suffix(suffix)])

    article = (PROJECT / "README.md").read_text().split("## Accepting a protocol switch\n", 1)[1]
    original = article.split("```rust\n", 1)[1].split("```", 1)[0]
    call = "Response::accept_tunnel(echo)"
    if original.count(call) != 1:
        raise ValueError("Expected one tunnel callback in the server example")
    local = original.replace(call, """Response::accept_tunnel(|channel| {
            let channel: &mut dyn ServerHandoff = channel;
            echo(channel)
        })""")
    retained = local.replace("let channel: &mut", "let channel: &'static mut")
    for name, code in (("guide", original), ("borrow", local), ("retain", retained)):
        source = work / (name + ".rs")
        source.write_text(code)
        body = source.with_suffix(".rtb")
        export = source.with_suffix(".rtg")
        run = subprocess.run([*args, "--output", body, "--export-output", export, source],
                             cwd=base, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        if name == "retain":
            if run.returncode != 1 or body.exists() or "a lifetime may not live long enough" not in run.stdout:
                raise RuntimeError("Expected a lifetime error for a retained channel\n" + run.stdout)
            print("Native Rattle rejected extending the callback borrow to 'static")
        elif run.returncode or not body.exists() or not export.exists():
            raise RuntimeError("Failed to compile " + name + "\n" + run.stdout)
        else:
            print("Native Rattle accepted", name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", type=Path, default=(PROJECT / "bazel-out").resolve().parent,
                        help="Bazel execution root containing the built http11 interfaces")
    with tempfile.TemporaryDirectory() as tmp:
        check(parser.parse_args().base.resolve(), Path(tmp))
