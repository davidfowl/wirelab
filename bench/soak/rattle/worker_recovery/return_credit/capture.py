"""Compare one guarded cleanup with one bounded retry on the same native diagnostic."""
import argparse
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle import routes
from ..report import require
from ..shared_idle import capture as cold

MODES = ("one", "two")
WIDTH = 7


def decode(body, mode, workers):
    label, *data = body.split(b" ")
    require(label == mode.encode() and len(data) == workers * WIDTH and
            all(v.isdigit() for v in data), "missing counters or wrong policy")
    return [list(map(int, data[i:i + WIDTH])) for i in range(0, len(data), WIDTH)]


def compare(ordinary, diagnostic, mode, folder, reverse):
    ask = run.ask
    pending = None
    periods = iter((name, i) for name, (_, n, _) in cold.PLAN.items() for i in range(n))
    image = None

    def launch(command, **options):
        nonlocal image
        binary = Path(command[0])
        require(binary in (ordinary, diagnostic), "unknown listener")
        proc = subprocess.Popen([*command, mode] if binary == diagnostic else command, **options)
        image = proc.pid, binary
        return proc

    async def request(port, path):
        nonlocal pending
        if path != b"/settle" or image[1] == ordinary:
            return await ask(port, path)
        require(pending is None, "duplicate snapshot")
        pending = decode(await ask(port, b"/settle?returns"), mode, run.WORKERS)
        return b""

    measure = cold.measure

    def snapshot(pid):
        nonlocal pending
        cut = measure(pid)
        require(pid == image[0] and image[1].samefile(f"/proc/{pid}/exe"), "listener identity")
        if image[1] == diagnostic:
            work, period = next(periods)
            require(pending is not None, "missing counters")
            row = dict(work=work, period=period, build=mode, workers=pending)
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
            pending = None
        return cut

    caller = SimpleNamespace(Popen=launch, PIPE=subprocess.PIPE)
    with ((folder / f"{mode}.jsonl").open("x") as log,
          patch.object(run, "subprocess", caller), patch.object(routes, "subprocess", caller),
          patch.object(run, "ask", request), patch.object(cold, "measure", snapshot),
          patch.object(cold, "ARMS", ("ordinary", mode))):
        rc = cold.capture([ordinary, diagnostic], folder / mode, reverse)
    require(pending is None and next(periods, None) is None, "missing period")
    return rc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ordinary", type=Path)
    parser.add_argument("diagnostic", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    args.folder.mkdir()
    rc = 0
    for mode in MODES[::-1] if args.reverse else MODES:
        status = compare(args.ordinary, args.diagnostic, mode, args.folder, args.reverse)
        print(mode, "exit", status, flush=True)
        rc |= status
    raise SystemExit(rc)
