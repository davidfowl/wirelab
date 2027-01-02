"""Compare the Azure-path library with its archived application without running the app."""
from argparse import ArgumentParser
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

from evidence.server_build import edge, soak
from evidence.server_build.d51511ae.rollout.run import RC12
from ..rollout.run import PROBE, RC10


def compare(archive, strict, *, revision=RC10):
    review = Path(__file__).resolve().parent
    if revision == RC10:
        target = edge.select_probe(review.parent, RC10, PROBE)
        mode = "--azure"
    elif revision == RC12:
        target = edge.select(review.parents[1] / RC12[:8], "dotnet", RC12)
        mode = "--azure-rc12"
    else:
        raise ValueError("unreviewed guest revision")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _, check = edge.stage(root, archive, target)
        kit = root / soak.PROBE / "Http11.dll"
        check()
        print("Writer archive" if revision == RC10 else "Load archive", target.digest)
        print(target.record.get("probe_revision", revision), "Probe.dll", edge.fingerprint(root / soak.PROGRAM["dotnet"]))
        print(revision, "archive Http11.dll", edge.fingerprint(kit))
        print(revision, "guest path Http11.dll", edge.fingerprint(strict), flush=True)
        run(["dotnet", "run", "--file", review / "Compare.cs", "--", kit, strict, mode], check=True)
        check()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("strict", type=Path)
    args = parser.parse_args()
    compare(args.archive, args.strict)
