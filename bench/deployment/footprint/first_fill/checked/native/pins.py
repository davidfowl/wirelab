"""Require the measured executable and companion DLL from all three archives."""
import json
from pathlib import Path

from ...run import BUILDS, baseline

ROOT = Path(__file__).resolve().parents[2]
ARCHIVES = (ROOT, ROOT / "paced", ROOT / "paced/retained")


def expected(name):
    pins = json.loads(Path(__file__).with_name("symbols.json").read_text())[name]
    for folder in ARCHIVES:
        with (folder / "trials.jsonl").open() as rows:
            first = json.loads(next(rows))
        for key in ("Store", "jit/Http11.dll"):
            file = Path(key).name
            digest = first[f"{name}/{key}"]
            if pins.setdefault(file, digest) != digest:
                raise ValueError(f"archives disagree for {name}/{file}")
    return pins


def check(out):
    for name in BUILDS:
        pins = expected(name)
        for file in ("Store", "Http11.dll", "Http11.pdb"):
            if baseline.digest(out / name / file) != pins[file]:
                raise ValueError(f"{name}/{file} hash changed")
    print("Both Store and ILC input hashes match all three archives. Both PDBs match the replay.")
