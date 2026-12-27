"""Hold worker eligibility fixed while swapping the body path in native Rattle."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

from ..activation.capture import held
from ..equal_mix import capture as equal
from ..report import require

HERE = Path(__file__).parent
ARMS = ("shipping", "narrow", "ordinary")
COLD = ("narrow", "ordinary")


def pins():
    fields = [line.split() for line in (HERE / "hashes").read_text().splitlines()]
    hashes = {name: digest for digest, name in fields}
    require(set(hashes) == {*ARMS, "ordinary_hold", "launch"}
            and len(set(hashes.values())) == len(hashes) == len(fields)
            and all(len(h) == 64 and bytes.fromhex(h).hex() == h for h in hashes.values()),
            "adapter manifest")
    require(all(hashes[k] == equal.PINS[k] for k in ("shipping", "narrow", "launch")),
            "changed baseline")
    return hashes


def identify(root, expected):
    for key, digest in expected.items():
        path = root / key
        actual = (sha256(path.read_bytes()).hexdigest() if key == "launch"
                  else equal.cold.pins("Rattle", path)[0])
        require(actual == digest, "wrong " + key)


def cohort(hashes):
    return dict(shipping=hashes["shipping"], ordinary=hashes["ordinary"],
                hold=hashes["ordinary_hold"])


def capture(root, out, reverse):
    hashes = pins()
    identify(root, hashes)
    out.mkdir()
    leaders = [held(root / "ordinary_hold", n) for n in (1, 64)]
    with (out / "leaders.jsonl").open("x") as stream:
        print(json.dumps(dict(hashes=cohort(hashes), leaders=leaders, reverse=reverse)), file=stream)

    # Each workload gets its original count and deadline checks. The
    # three adapters share the earlier launcher and inherited policy.
    with (patch.object(equal, "ARMS", ARMS), patch.object(equal, "PINS", hashes),
          patch.object(equal.prior, "ARMS", ARMS), patch.object(equal.prior, "PINS", hashes)):
        status = equal.capture(root, out / "equal", reverse)
    cold = out / "cold"
    cold.mkdir()
    with patch.object(equal.pages, "ARMS", COLD):
        status |= equal.pages.compare([root / k for k in COLD], root / "launch",
                                      "inherit", cold, reverse)
    identify(root, hashes)
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.root.resolve(), args.dest, args.reverse))
