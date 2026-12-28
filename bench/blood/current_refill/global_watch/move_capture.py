"""An owner parks after the offer but before the matching donor leaves."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
from pathlib import Path
from select import select
from tempfile import TemporaryFile
from time import monotonic_ns, process_time_ns, sleep

from bench.library import memory, process_clock
from tests.library.idle_slots import Client, GET, LIMIT, admitted
from tests.server.admission.handover.run import listener
from tests.server.admission.handover.window.reuse import reuse
from . import decision, public
from ..gates import require

PINS = dict(old=public.PIN, old_marked=decision.MARKED,
            new="ce1fee746526327cbd74325604b2926f01e446cb7e7eea783d3cc359720a0574",
            new_marked="e2202dc7f5e992101d34798bb02aee32fa081e9aa7ded81830549c8520858061")
RETURN = 350_000_000


def order(reverse, pins=PINS, pause=False):
    plan = [(str(n), delay, arm) for n in (1, 2, 4) for delay in ((0,) if pause else (RETURN, 0)) for arm in pins]
    return plan[::-1] if reverse else plan


def wave(port, row, pause_clock=None):
    with ExitStack() as stack:
        def connect():
            peer = stack.enter_context(Client(port))
            row["ports"].append(peer.peer.getsockname()[1])
            return peer

        def stays(headers):
            require(headers.get("Connection", "").lower() != "close", "unexpected close")

        owners = [connect() for _ in range(8)]
        for c in owners:
            stays(c.get(GET + GET[:1]))
        donor, second, *others = owners
        row["filled"] = monotonic_ns()
        sleep(.12)
        row["arrival"] = monotonic_ns()
        ninth = connect()
        ninth.peer.sendall(GET + GET[:1])
        row["offer"] = monotonic_ns()
        require(donor.get(GET[1:]).get("Connection", "").lower() == "close", "no donor")
        require(donor.reader.read(1) == b"", "no donor EOF")
        row["ending"] = monotonic_ns()
        stays(second.get(GET[1:]))
        row["idle"] = monotonic_ns()
        # Let the ordinary 5 ms stay finish while the donor is still draining.
        sleep(.035)
        row["closing"] = monotonic_ns()
        donor.close()
        stays(ninth.reply())
        row["ninth"] = monotonic_ns()

        def sample():
            sleep(.05)
            row["begin_ns"] = monotonic_ns()
            server, driver = pause_clock(), process_time_ns()
            sleep(.2)
            row.update(pause_server_ns=pause_clock()-server, pause_client_ns=process_time_ns()-driver,
                       finish_ns=monotonic_ns())
            peers = [c.peer for c in [ninth, second, *others]]
            require(not select(peers, [], [], 0)[0], "owner readable during protection")
            row["quiet"] = len(peers)

        timing = {}
        with ThreadPoolExecutor(max_workers=1) as pool:
            if row["delay"]:
                row["target_ns"] = row["idle"] + row["delay"]
                job = pool.submit(reuse, second, row)
            admitted(port, timing, before_reply=sample if pause_clock else None)
            if row["delay"]:
                job.result()
        row["ports"].append(timing.pop("port"))
        row.update(timing)
        if "reuse_reply_ns" not in row:
            require(select([second.peer], [], [], LIMIT)[0] and second.closed(), "no retirement")
            row["end"] = monotonic_ns()
        else:
            require(row["announced"], "missing second announcement")
        for c in [ninth, *others]:
            stays(c.get(GET[1:]))
            row["checks"].append(monotonic_ns())


def capture(path, binaries, reverse, pins=PINS, pause=False):
    with ExitStack() as stack, path.open("x") as out:
        apps = {arm: stack.enter_context(public.hosts(binary.resolve(), pin))
                for (arm, pin), binary in zip(pins.items(), binaries, strict=True)}
        for n, delay, arm in order(reverse, pins, pause):
            row = dict(n=n, delay=delay, arm=arm, sha256=pins[arm], ports=[], checks=[])
            with TemporaryFile() as log:
                with listener(str(apps[arm][n]), output=log) as (proc, port):
                    clock = process_clock(proc.pid)
                    cpu, driver = clock(), process_time_ns()
                    try:
                        wave(port, row, clock if pause else None)
                    except (AssertionError, RuntimeError, OSError, ValueError) as error:
                        row["failure"] = repr(error)
                    row.update(server_ns=clock()-cpu, client_ns=process_time_ns()-driver,
                               peak_kib=memory(proc.pid, "status", "VmHWM"))
                log.seek(0)
                row["marks"] = log.read().decode().splitlines()
            print(json.dumps(row), file=out, flush=True)
            print(n, delay, arm, row.get("failure", row.get("reuse_error", "ok")),
                  (row.get("received", 0)-row.get("start", 0))/1e6, len(row["marks"]), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("binaries", type=Path, nargs=4)
    parser.add_argument("--reverse", action="store_true")
    capture(**vars(parser.parse_args()))
