"""Rebuild the native public probe with the Upgrade counter scoped to a single field."""
import argparse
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
from verification.upgrade_quota import check_reset


def replay(work, base, graph):
    # Reuse the exact checked dependencies of the original verdict,
    # including the upgrade contract. Only the caller changes.
    (work / OUT).mkdir(parents=True)
    for dependency in ("external", "clock", "reset", "chain", "upgrade", "lines", "framing",
                       "outbound", "declaration"):
        (work / OUT / dependency).symlink_to((base / OUT / dependency).resolve(strict=True))
    (work / "external").symlink_to((base / "external").resolve(strict=True))
    for directory in ("src", "checks"):
        shutil.copytree(PROJECT / directory, work / directory)
    path = work / "src/message.rs"
    source = path.read_text()
    counter = "    let mut empty_protocols = 0;\n"
    arm = '            "upgrade" if response_to.is_none() || status == 101 => {\n'
    if source.count(counter) != 1 or source.count(arm) != 1:
        raise ValueError("Missing Upgrade accumulator")
    path.write_text(source.replace(counter, "").replace(arm, arm + "            " + counter))

    targets = {t["id"]: t["label"] for t in graph["targets"]}
    for name, stages in (("http11", ["Interface", "Bodies", "Contracts", "Theorem", "Typing"]),
                         ("handler_checks", ["Bodies", "Theorem", "Verdict"])):
        for stage in stages:
            [action] = [a for a in graph["actions"] if targets[a["targetId"]] == "//:" + name
                        and a["mnemonic"] == "Rattle" + stage]
            args = action["arguments"]
            if args[:4] != [str(OUT / "external/rattle+/rattle"), stage.lower(), "--crate-name", name]:
                raise ValueError("Unexpected action for " + name)
            env = dict(os.environ, **{v["key"]: v["value"] for v in action.get("environmentVariables", [])})
            print("Replaying", name, stage, flush=True)
            subprocess.run(args, cwd=work, env=env, check=True, timeout=600)
    changed = work / OUT / "handler_checks.verdict"
    original = base / OUT / "handler_checks.verdict"
    if original.read_bytes() != original.with_suffix("").read_bytes():
        raise ValueError("Baseline does not match native verdict")
    if changed.read_bytes() == original.read_bytes():
        raise ValueError("Unchanged probe")
    binary = work / "altered"
    shutil.copyfile(changed, binary)
    binary.chmod(0o700)
    check_reset([str(original.with_suffix(""))], [str(binary)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", type=Path, default=(PROJECT / "bazel-out").resolve().parent)
    base = parser.parse_args().base.resolve()
    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    graph = plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
        replay(Path(tmp), base, graph)
