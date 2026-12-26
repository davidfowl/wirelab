"""Measure generated code on the timing binaries. Keep raw listings temporary."""
import argparse
from contextlib import redirect_stdout
import csv
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.representations.paths.check import check
from bench.representations.specialize import check as endpoints


def jit(root, folder):
    path = folder / (root.name + ".asm")
    env = dict(os.environ, DOTNET_JitDisasm="*:MoveNext *HeaderScratch*:Finish",
               DOTNET_JitStdOutFile=str(path), DOTNET_TieredCompilation="0")
    subprocess.run([sys.executable, "-B", "-m", "bench.representations.specialize.check",
                    root, "csharp"], check=True, stdout=sys.stderr, env=env)
    listing = path.read_text().split("; Assembly listing for method ")
    for name, prefix in (("Session", "<Session>"), ("DispatchAsync", "<DispatchAsync>"),
                         ("Finish", "HeaderScratch:Finish(")):
        method, = [m for m in listing if m.startswith("Wire+" + prefix)]
        assert "(FullOpts)" in method.splitlines()[0]
        size, = re.findall(r"^; Total bytes of code (\d+)", method, re.M)
        calls = len(re.findall(r"\bcall\s+CORINFO_HELP_NEWARR_1_VC\b", method))
        yield "csharp", name, size, calls


def native(root):
    for engine, patterns in {
        "blood": [("read_fields", r"blood\$wire_wire\.read_fields_[a-f0-9]+\$[a-f0-9]+"),
                  ("initial_fields", r"blood\$wire_wire\.initial_fields_[a-f0-9]+\$[a-f0-9]+"),
                  ("read_fields_into", r"blood\$wire_wire\.read_fields_into_[a-f0-9]+\$[a-f0-9]+")],
        "rattle": [(name, rf"http11::message::{name}::<http11::phase::Phase>")
                   for name in ("fields", "read_trailers")],
    }.items():
        binary = root / engine
        listing = subprocess.check_output(["nm", "-S", "-C", binary], text=True)
        text = subprocess.check_output(["size", binary], text=True)
        yield engine, "text", int(text.splitlines()[1].split()[0]), "na"
        for method, pattern in patterns:
            sizes = re.findall(r"^\w+ (\w+) [Tt] " + pattern + "$", listing, re.M)
            if engine == "blood" and (method == "read_fields") != (root.name == "before"):
                assert not sizes
                continue
            size, = sizes
            yield engine, method, int(size, 16), "na"


def verify(root):
    # The compatibility binary here is called rattle, unlike the earlier rust label.
    for engine in ("csharp", "blood", "rattle"):
        with redirect_stdout(sys.stderr):
            check(root, engine)
        if engine != "csharp":
            with endpoints.server([root / engine, str(endpoints.PORT)], endpoints.PORT):
                endpoints.budget(True)
                endpoints.endpoint_checks()
                endpoints.checks()
                endpoints.budget(True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["build", "engine", "method", "bytes", "newarr_vc_sites"])
    with TemporaryDirectory() as tmp:
        for trial in ("before", "after"):
            root = args.root.resolve() / trial
            verify(root)
            for row in [*jit(root, Path(tmp)), *native(root)]:
                writer.writerow([trial, *row])
