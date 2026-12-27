"""Report selected explicit stack adjustments on the pinned native x86-64 executables."""
import argparse
import re
from pathlib import Path
import subprocess

from ..report import require
from .capture import ARMS, pins, stages

NAMES = ("soak::download::closure-1::FnOnce::call_once", "http11::phase::finish_output")


def prologues(text):
    amounts = {}
    for block in text.split("\n\n"):
        line, _, rest = block.partition("\n")
        name = next((n for n in NAMES if line.endswith("<" + n + ">:")), None)
        if name:
            head = "\n".join(rest.splitlines()[:10])
            require(name not in amounts, "ambiguous symbol")
            amount, = re.findall(r"\bsub\s+\$(0x[0-9a-f]+),%rsp", head)
            amounts[name] = int(amount, 16)
    require(set(amounts) == set(NAMES), "missing prologue")
    return [amounts[n] for n in NAMES]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root.resolve()
    stages.previous.identify(root, pins())
    for arm in ARMS:
        listing = subprocess.check_output(["objdump", "-d", root / arm], text=True)
        print(arm, *prologues(listing))
