"""Check the timing libraries and count bytes on inline hosted connections."""
import argparse
import csv
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from build import HERE, build, prepare


def run(root, output):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(root, work, "before")
        checks = work / "tests/library/csharp"
        shutil.copytree(root / "tests/library/csharp", checks, ignore=shutil.ignore_patterns("bin", "obj"))
        shutil.copyfile(HERE / "Probe.cs", checks / "Probe.cs")
        program = checks / "Program.cs"
        marker = 'if (args is ["early-hints"])'
        program.write_text(program.read_text().replace(marker, 'if (args is ["lifetime"]) { Probe.Run(); return; }\n\n' + marker))
        build(work, checks, work / "out")
        env = dict(os.environ, DOTNET_TieredCompilation="0")
        exe = ["dotnet", work / "out/Checks.dll"]
        rows = []
        for repeat, order in enumerate([("before", "after"), ("after", "before")], 1):
            for version in order:
                print(repeat, version, flush=True)
                shutil.copyfile(output / version / "csharp/Http11.dll", work / "out/Http11.dll")
                if repeat == 1:
                    for case in ("field-names", "body-lifetime"):
                        subprocess.run([*exe, case], cwd=work, env=env, check=True)
                proc = subprocess.run([*exe, "lifetime"], cwd=work, env=env, text=True, stdout=subprocess.PIPE, check=True)
                values = list(csv.reader(proc.stdout.splitlines()))
                if len(values) != 17 or any(len(row) != 5 for row in values):
                    raise ValueError("incomplete allocation sample")
                rows.extend([version, repeat, *row] for row in values)
        with (output / "allocations.csv").open("x", newline="") as log:
            writer = csv.writer(log, lineterminator="\n")
            writer.writerow(["build", "repeat", "kind", "case", "requests_per_connection", "count", "bytes"])
            writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.root.resolve(), args.output.resolve())
