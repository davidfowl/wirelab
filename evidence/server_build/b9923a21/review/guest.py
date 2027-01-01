"""Compare the Azure-path RC10 library with the archived writer without running the app."""
from argparse import ArgumentParser
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

from evidence.server_build import edge, soak
from ..rollout.run import PROBE, RC10


def compare(archive, strict):
    review = Path(__file__).resolve().parent
    target = edge.select_probe(review.parent, RC10, PROBE)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _, check = edge.stage(root, archive, target)
        kit = root / soak.PROBE / "Http11.dll"
        check()
        print("Writer archive", target.digest)
        print(PROBE, "Probe.dll", edge.fingerprint(root / soak.PROGRAM["dotnet"]))
        print(RC10, "archive Http11.dll", edge.fingerprint(kit))
        print(RC10, "guest path Http11.dll", edge.fingerprint(strict), flush=True)
        run(["dotnet", "run", "--file", review / "Compare.cs", "--", kit, strict, "--azure"], check=True)
        check()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("strict", type=Path)
    args = parser.parse_args()
    compare(args.archive, args.strict)
