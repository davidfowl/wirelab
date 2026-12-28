"""Check that comparison/proxies notices when one of our own proxies is broken.

The first build ignores the length of a GET, so its content becomes a request of
its own. The second ends a reply that was cut short as if it were whole. Rattle is
built with rustc here, so its altered builds carry no native verdict."""
import argparse
import importlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from comparison.proxies import interrupt, run

BUILDS = importlib.import_module("evidence.check-client-pool").BUILDS
CHANGES = importlib.import_module("evidence.check-proxy-client").CHANGES
LENGTH = importlib.import_module("evidence.check-proxies").LENGTH
FOLDERS = {"C#": ("csharp", "src/csharp"), "Blood": ("blood", "src/blood"), "Rattle": ("rust", "src/rattle")}


def alter(folder, changes):
    for file, old, new in changes:
        text = (folder / file).read_text()
        if text.count(old) != 1:
            raise SystemExit(f"The code moved: {file}")
        (folder / file).write_text(text.replace(old, new))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("name", nargs="*", default=list(FOLDERS))
    parser.add_argument("--server", default=run.SERVERS["C#"][-1], help="the built origin, comparison/proxies/csharp")
    args = parser.parse_args()
    server, missed = ["dotnet", args.server], 0
    for name in args.name:
        build, library = FOLDERS[name]
        folders, steps, command = BUILDS[build]
        short = [change[2:] for change in CHANGES[build] if change[0] == "end a short reply well"]
        broken = {
            "ignore the length of a GET": ([(f"{library}/{file}", old, new) for file, old, new in LENGTH[name]],
                                           lambda proxy: [f"{row['case']}: {row['result']}" for row in run.pair("C#", server, proxy, {}) if run.failed(row)]),
            "end a short reply well": (short,
                                       lambda proxy: [f"{row['case']}: {row['detail']}" for row in interrupt.cases("C#", server, proxy, {}, only_endings=True)
                                                      if row["result"] == "BROKEN"]),
        }
        for label, (changes, faults) in broken.items():
            with tempfile.TemporaryDirectory(prefix="proxies.") as folder:
                copy = Path(folder)
                for part in folders:
                    shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns(".blood"))
                shutil.copy(ROOT / "global.json", copy)
                (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
                run.OURS[f"our {name}"] = [part if part == "dotnet" else str(copy / part) for part in command]
                for changed in (False, True):
                    if changed:
                        alter(copy, changes)
                    for where, step in steps:
                        result = subprocess.run(step, cwd=copy / where, capture_output=True, text=True)
                        if result.returncode:
                            raise SystemExit(result.stdout[-3000:] + result.stderr[-3000:])
                    found = faults(f"our {name}")
                    if not changed and found:
                        raise SystemExit(f"{name} fails unaltered: {found}")
                missed += not found
                print(f"{name} caught, {label}: {found[0][:160]}" if found else f"{name}: NOBODY NOTICED: {label}", flush=True)
    raise SystemExit(missed != 0)


if __name__ == "__main__":
    main()
