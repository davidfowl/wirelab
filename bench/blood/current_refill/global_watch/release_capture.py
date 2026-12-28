"""Keep the 925 ms last-suffix schedule and record both sides of the handover."""
from argparse import ArgumentParser
import json
from pathlib import Path
from shlex import quote
from tempfile import TemporaryDirectory
from time import monotonic_ns
from unittest.mock import patch

from . import eighth, public

PIN = "1bd16f57b951c2b24b5bccd14315d4ce929ff72f8aea73a20fc538eb8209fcbf"
PINS = public.pins(PIN)


def trial(app, row):
    class Client(eighth.idle.Client):
        def __init__(self, port):
            super().__init__(port)
            self.source = self.peer.getsockname()[1]
            row["ports"].append(self.source)

        def close(self):
            if self.peer.fileno() != -1:
                row["closes"].append([self.source, monotonic_ns()])
            super().close()

    with TemporaryDirectory() as tmp, patch.object(eighth.idle, "Client", Client):
        log = Path(tmp, "marks")
        launch = Path(tmp, "example")
        launch.write_text(f'#!/bin/sh\nexec {quote(str(app))} "$@" > {quote(str(log))}\n')
        launch.chmod(0o700)
        try:
            eighth.trial(launch, row)
        finally:
            row["marks"] = log.read_text().splitlines() if log.exists() else []


def capture(path, binary, reverse):
    with public.hosts(binary.resolve(), PIN) as apps, path.open("x") as out, patch.object(eighth, "PINS", PINS):
        for n, prompt in eighth.plan(reverse):
            row = dict(name=n, prefix=True, prompt=prompt, sha256=PIN, ports=[], closes=[])
            try:
                trial(apps[n], row)
            except (OSError, AssertionError, ValueError, RuntimeError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=out, flush=True)
            print(n, prompt, row.get("failure", row.get("passed")), len(row["marks"]), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--reverse", action="store_true")
    capture(**vars(parser.parse_args()))
