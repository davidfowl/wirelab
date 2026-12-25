"""Build a temporary native http11 library and handler probe using Bazel's Rattle actions."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "src/rattle"
OUT = Path("bazel-out/k8-fastbuild/bin")


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one occurrence of {old!r}")
    return text.replace(old, new)


def prepare(work, base):
    (work / OUT).mkdir(parents=True)
    for dependency in ("external", "clock", "reset", "chain", "upgrade", "lines", "framing",
                       "outbound", "declaration"):
        (work / OUT / dependency).symlink_to((base / OUT / dependency).resolve(strict=True))
    (work / "external").symlink_to((base / "external").resolve(strict=True))
    for source in ("src", "proofs"):
        shutil.copytree(PROJECT / source, work / source)

def build(work, graph, *, entry="handler_checks"):
    targets = {t["id"]: t["label"] for t in graph["targets"]}
    for name, stages in (("http11", ("Interface", "Bodies", "Contracts", "Theorem", "Typing")),
                         (entry, ("Bodies", "Theorem", "Verdict"))):
        for stage in stages:
            [action] = [a for a in graph["actions"] if targets[a["targetId"]] == "//:" + name
                        and a["mnemonic"] == "Rattle" + stage]
            args = action["arguments"]
            if args[:4] != [str(OUT / "external/rattle+/rattle"), stage.lower(), "--crate-name", name]:
                raise ValueError("Unexpected native action")
            env = dict(os.environ, **{v["key"]: v["value"] for v in action.get("environmentVariables", [])})
            print(name, stage, flush=True)
            subprocess.run(args, cwd=work, env=env, check=True, timeout=600)
            cache = work / OUT / f"{name}.{stage.lower()}.cache"
            if cache.is_dir() and not cache.is_symlink():
                shutil.rmtree(cache)
    verdict = work / OUT / f"{entry}.verdict"
    binary = work / "probe"
    shutil.copyfile(verdict, binary)
    binary.chmod(0o700)
    print("Native verdict SHA-256", hashlib.sha256(verdict.read_bytes()).hexdigest(), flush=True)
    return binary
