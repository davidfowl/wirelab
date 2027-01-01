"""Check the private nginx route or compare with RC10 on isolated loopback."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import resource
import socket
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bench.rollout.canary import trial
from bench.rollout.receipts.replay import require
from bench.soak import run
from evidence.server_build import edge, reader
from evidence.server_build.b9923a21.rollout.run import targets
from .. import admission, capacity, outcomes, proxied

HERE = Path(__file__).parent
CONFIG = HERE / "origin.conf.in"
NGINX = "a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140"


def overload(nginx):
    # With only one body's worth of credit, the first POST reaches the
    # origin and is refused there. Compare the local nginx refusal separately.
    row = dict(busy=[], fresh=[], holder=[], free=[], outcomes={})
    with admission.origin_server("C#", admission.WORKERS, admission.CAPACITY,
                                 totals=row["outcomes"]) as (origin, _):
        with trial.edge(nginx, origin, template=CONFIG.read_text()) as (port, _, log):
            asyncio.run(asyncio.wait_for(admission.sequence(origin, port, row), timeout=10))
            asyncio.run(capacity.logged(log, 2))
            lines = [line.split()[1:7] for line in log.read_text().splitlines()]
            require(lines == [["POST", "/sum", "PASSED", f"127.0.0.1:{origin}", code, code]
                              for code in ("503", "200")], "wrong origin attempt")
    outcomes.admission(row["outcomes"])
    return row


def capture(mode, archive, nginx, output, *, group_prefix=None):
    require(group_prefix is None or mode == "compare", "--group-prefix requires compare")
    require({n for _, n in socket.if_nameindex()} == {"lo"}, "use tools/netns.py")
    require(len(os.sched_getaffinity(0)) == 4 and os.environ["DOTNET_PROCESSOR_COUNT"] == "4"
            and int(os.environ["DOTNET_GCHeapHardLimit"], 16) == run.HEAP_LIMIT
            and resource.getrlimit(resource.RLIMIT_NOFILE) == (512, 512), "wrong process limits")
    require(reader._runtime() == "11.0.1" and edge.fingerprint(nginx) == NGINX, "different runtime or proxy")
    target = targets()[1]
    output.mkdir()
    info = dict(harness=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                build=target.identity(), runtime=reader._runtime(), nginx=NGINX,
                baseline=edge.fingerprint(proxied.TEMPLATE), deployment=edge.fingerprint(CONFIG))
    with TemporaryDirectory() as root, (output / "capture.json").open("x") as stream:
        try:
            command, verify = edge.stage(Path(root), archive, target)
            verify()
            with patch.dict(run.SERVERS, {"C#": command}):
                if mode == "check":
                    from .check import check
                    info["overload"] = overload(nginx)
                    info["controls"] = check(nginx)
                else:
                    from .measure import measure
                    if group_prefix is not None:
                        info["hosted"] = True
                    info["exits"] = measure(nginx, output, group_prefix=group_prefix)
            verify()
            require(edge.fingerprint(nginx) == NGINX and edge.fingerprint(CONFIG) == info["deployment"]
                    and edge.fingerprint(proxied.TEMPLATE) == info["baseline"], "changed nginx inputs")
            info["complete"] = True
        finally:
            print(json.dumps(info, indent=2), file=stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["check", "compare"])
    for name in ("archive", "nginx", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--group-prefix", type=Path, help="compare only, prefix of fresh cgroups -a1, -b1, -b2, -a2")
    args = parser.parse_args()
    if args.mode != "compare" and args.group_prefix is not None:
        parser.error("--group-prefix requires compare")
    capture(**vars(args))
