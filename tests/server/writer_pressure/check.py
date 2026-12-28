"""Run the portable reader against each native soak app and judge the observed order."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from conformance import writer_pressure
from spec.vigil.check import judge_writer

ROOT = Path(__file__).resolve().parents[3]


def identity(server, binary):
    artifacts = [binary]
    if server == "Rattle" and binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
        raise ValueError("Rattle workload differs from native verdict")
    if server == "C#":
        artifacts.append(binary.with_name("Http11.dll"))
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in artifacts}


def run(server, binary):
    before = identity(server, binary)
    command = ["dotnet", binary] if server == "C#" else [binary]
    rows = writer_pressure.check(command)
    if identity(server, binary) != before:
        raise ValueError("build changed during check")
    judge_writer(rows)
    print(json.dumps(dict(server=server, builds=before, observations=rows)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", type=Path, default=ROOT / "bench/soak/blood/soak")
    parser.add_argument("--rattle", type=Path, default=ROOT / "src/rattle/bazel-bin/soak")
    parser.add_argument("--csharp", type=Path, default=ROOT / "bench/soak/csharp/bin/Release/net11.0/Probe.dll")
    parser.add_argument("--mode", choices=("native", "compat"), default="native",
                        help="compat runs without Rattle and makes no native verdict claim")
    args = parser.parse_args()
    for name, path in (("Blood", args.blood), ("Rattle", args.rattle), ("C#", args.csharp)):
        if name != "Rattle" or args.mode == "native":
            run(name, path.resolve(strict=True))
