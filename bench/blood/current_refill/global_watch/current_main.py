"""Port just the #303 listener delta onto a pinned main export for a disposable build."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from unittest.mock import patch

from . import armed_move, build
from .. import spacing
from ..gates import require

MAIN = "01cef42a23a072207952e863382eed24d1ce3966"
FILES = ("src/blood/idle.blood", "src/blood/room.blood")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=spacing.ROOT)


def extract(root):
    files = git("archive", MAIN, "*.blood")
    subprocess.run(["tar", "-xC", root], input=files, check=True)
    delta = git("diff", "--no-ext-diff", spacing.BASE + "^", spacing.BASE, "--", *FILES)
    subprocess.run(["git", "apply", "--no-index"], input=delta, cwd=root, check=True)
    for path in FILES:
        require((root / path).read_bytes() != git("show", MAIN + ":" + path), "missing listener delta")


def fixed_adapter(src):
    src = build.change(src, "part: u64, fd:", "part: u64, pending: u64, fd:")
    src = build.change(src, "workers, connections: slots }",
                       "workers, connections: slots, max_pending_response_bytes: .Some(pending) }")
    src = build.change(src, "        let group = wire.directory(",
                       "        let pending = 134217728u64 / fds.len()\n        let group = wire.directory(")
    require(src.count("host(group, ") == 7, "watch calls")
    for part in range(4):
        src = src.replace(f"host(group, {part}, ", f"host(group, {part}, pending, ")
    return src


def compile_host(binary, store=False, fixed=False):
    adapter = build.adapter
    with patch.object(build, "extract", extract), patch.object(
            build, "adapter", (lambda: fixed_adapter(adapter())) if fixed else adapter):
        armed_move.compile_host(binary, store)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--store", action="store_true")
    parser.add_argument("--fixed", action="store_true", help="split the pending reply target across rooms")
    compile_host(**vars(parser.parse_args()))
