"""Check the compiled session over scripted input and a manual deadline."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from . import link
from .build import ARMS, ROOT, build_probe


def check(work):
    with TemporaryDirectory(dir=work) as folder:
        inspector = link.reader(Path(folder))
        link.shipping(work, Path(folder), inspector)
        for name in ("stock", "split"):
            link.runtime(work / name / "publish/Http11.dll", inspector, name == "split")
        link.prove(work / "sources/split/jit/Http11.dll", inspector, True)
        scripted(work, inspector)


def scripted(work, inspector):
    out = work / "checks"
    out.mkdir(exist_ok=True)
    templates = [Path(__file__).with_name("Parked.cs.in")]
    for name in ("ManualClock", "ScriptedStream"):
        source = ROOT / "tests/library/csharp" / (name + ".cs")
        template = out / (source.name + ".in")
        template.write_text("#nullable enable\n" + source.read_text())
        templates.append(template)
    for name in (*ARMS, "omit"):
        root = work / "sources" / ("split" if name == "omit" else name)
        edits = []
        if name == "omit":
            # Remove only the fill after an allowed blank line. A subsequent
            # GET still works. EOF now goes through the incomplete-line catch.
            line = "line = await RequestLine(true);"
            edits.append(("Server.cs", "await Fill();\n                " + line, line))
        with TemporaryDirectory(dir=out, prefix=name) as folder:
            tree = Path(folder)
            build_probe(tree, templates, edits, root=root)
            if name in ("split", "omit"):
                link.prove(tree / "publish/Http11.dll", inspector, name == "split")
            result = subprocess.run(["dotnet", tree / "publish/Probe.dll"], text=True,
                                    stdout=subprocess.PIPE, timeout=15)
        expected = ["blank EOF status=400 calls=0 Rejected=1"] if edits else []
        if result.returncode != int(bool(edits)) or result.stdout.splitlines() != expected:
            raise ValueError(f"{name} returned {result.returncode}: {result.stdout}")
        print(name, "caught missing refill" if edits else "13 schedules passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    check(parser.parse_args().work.resolve())
