"""On an empty watchdog turn skip the clock and arm the existing wake."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import armed_idle, current_main, guard_park
from ..switch_build import change


def quiet(src):
    src = guard_park.park(src)
    head, guard = src.split("priv fn guard_open(")
    body, rest = guard.split("priv fn offer_watch(")
    body = change(body, "        let now = std.sys.Clock.now()",
                  "        let now = if since == 0 { 0 } else { std.sys.Clock.now() }")
    return head + "priv fn guard_open(" + body + "priv fn offer_watch(" + rest


def compile_host(binary, store=False):
    armed = armed_idle.armed
    with patch.object(armed_idle, "armed", lambda src: quiet(armed(src))):
        current_main.compile_host(binary, store, fixed=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--store", action="store_true")
    compile_host(**vars(parser.parse_args()))
