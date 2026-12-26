"""Force a second idle decision after a successful intervening GET."""
import argparse
from contextlib import closing
from dataclasses import astuple
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

from tests.interop import server
from tests.library import busy_timeline as timeline, idle_slots
from ..busy_probe import build


def capture(app, log, mode):
    port = idle_slots.EXAMPLES["csharp"][1]
    clock = time.monotonic_ns
    client = dict(sends=[], replies=[])
    waiter = {}
    with log.open("x") as output, server(
            ["dotnet", app, str(port), "1"], port,
            env=dict(os.environ, HTTP11_BUSY_CASE=mode), stderr=output):
        with closing(idle_slots.Client(port)) as old:
            peer = client["port"] = old.peer.getsockname()[1]

            def get():
                client["sends"].append(clock())
                old.get()
                client["replies"].append(clock())

            get()
            waiter["start"] = clock()
            with closing(idle_slots.Client(port)) as queued:
                waiter["port"] = queued.peer.getsockname()[1]
                queued.peer.sendall(idle_slots.GET)
                waiter["sent"] = clock()
                timeline.until(log, peer, "candidate")
                get()
                timeline.until(log, peer, "close")
                try:
                    get()
                except AssertionError as error:
                    if error.args != (b"",):
                        raise
                    client["eof"] = clock()
                else:
                    raise AssertionError("GET after close unexpectedly completed")
                queued.reply()
                waiter["received"] = clock()
    return dict(mode=mode, client=client, waiter=waiter,
                events=[astuple(e) for e in timeline.events(log)])


def run(root):
    root.mkdir()
    with tempfile.TemporaryDirectory() as temp:
        app = build(Path(temp))
        hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in (app, app.with_name("Http11.dll"))}
        with (root / "runs.jsonl").open("x") as saved:
            for index, mode in enumerate(("stale", "race", "race", "stale")):
                row = capture(app, root / f"{index}.log", mode)
                print(json.dumps(dict(row, builds=hashes), separators=(",", ":")), file=saved, flush=True)
                print(index, mode, "captured", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    if not __debug__:
        cli.error("enable response assertions")
    run(cli.parse_args().root)
