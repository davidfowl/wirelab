"""Compare the shipping listener and one guarded return, without gating worker entry."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from ..activation.capture import held
from ..ordinary_body.capture import equal, identify
from ..ordinary_body.shipping import manifest
from ..report import require
from . import bands

HERE = Path(__file__).parent
ARMS = ("shipping", "guarded")


def pins():
    old = manifest()
    lines = [line.split() for line in (HERE / "hashes").read_text().splitlines()]
    hashes = {name: digest for digest, name in lines}
    require(set(hashes) == {*ARMS, "hold", "launch"} and len(set(hashes.values())) == len(lines) == 4
            and all(len(h) == 64 and bytes.fromhex(h).hex() == h for h in hashes.values()),
            "expected four distinct publications")
    require(hashes["shipping"] == old["current"] and hashes["launch"] == old["launch"],
            "wrong shipping or launcher")
    return hashes


def measure(log):
    roster = equal.cold.roster
    previous = None

    def read(pid):
        nonlocal previous
        tasks = roster(pid)
        frames, bits, elapsed, attempts = bands.observe(pid, tasks)
        if previous and previous[0] == pid:
            require(previous[1:] == (tuple(tasks), frames), "worker moved")
        previous = pid, tuple(tasks), frames
        print(json.dumps(dict(tasks=list(tasks.values()), bands=bits, ns=elapsed, attempts=attempts),
                         separators=(",", ":")), file=log, flush=True)
        return tasks
    return read


def capture(root, out, reverse):
    hashes = pins()
    identify(root, hashes)
    out.mkdir()
    leaders = [held(root / "hold", n) for n in (1, 64)]
    with (out / "leaders.jsonl").open("x") as stream:
        cohort = {k: hashes[k] for k in (*ARMS, "hold")}
        print(json.dumps(dict(hashes=cohort, leaders=leaders, reverse=reverse)), file=stream)

    with (out / "bands.jsonl").open("x") as stream, patch.object(equal.cold, "roster", measure(stream)):
        with (patch.object(equal, "ARMS", ARMS), patch.object(equal, "PINS", hashes),
              patch.object(equal.prior, "ARMS", ARMS), patch.object(equal.prior, "PINS", hashes)):
            result = equal.capture(root, out / "equal", reverse)
        cold = out / "cold"
        cold.mkdir()
        with patch.object(equal.pages, "ARMS", ARMS):
            result |= equal.pages.compare([root / k for k in ARMS], root / "launch",
                                          "inherit", cold, reverse)
    identify(root, hashes)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.root.resolve(), args.dest, args.reverse))
