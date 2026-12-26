"""Run both observers and both altered Blood copies. Keep the first failure."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from . import live, probe, replay


def run(folder):
    folder.mkdir()
    for target, control, modes in [
            ("hello", None, ["idle"]), ("store", None, ["immediate", "delayed"]),
            ("hello", "early", ["early"]), ("store", "extra", ["extra"])]:
        with TemporaryDirectory() as work:
            app = probe.build(Path(work), target, control)
            for mode in modes:
                live.capture(folder, app, mode, control)
    replay.replay(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for observations")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    run(args.output)
