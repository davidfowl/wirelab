"""Check two live connections and a third connection reading the counters."""
import argparse
import asyncio
from pathlib import Path
from unittest.mock import patch

from bench.soak import run
from ....report import require
from ....workers import identity
from .capture import decode, query


async def check(port, child):
    a, b = run.Peer(port), run.Peer(port)
    try:
        async with asyncio.timeout(5):
            while child.poll() is None:
                try:
                    await a.open()
                    break
                except ConnectionRefusedError:
                    await asyncio.sleep(.01)
            else:
                raise RuntimeError("early exit")
        await b.open()
        original = a.writer, b.writer
        await a.upload(*run.UPLOADS[1], False)
        await a.get(b"/echo?next", b"?next")
        await b.get(b"/echo?second", b"?second")
        await b.get(b"/echo?again", b"?again")
        up, echo, probe = decode(await query(port, b"/settle?workers"))
        require(sum(up) == 1 and sorted(v for v in echo if v) == [1, 2] and sum(probe) == 1,
                "wrong first counts")
        first, second = up.index(1), echo.index(2)
        require(echo[first] == 1 and not probe[first] and not probe[second], "wrong successor")
        await b.upload(*run.UPLOADS[1], True)
        await a.get(b"/free", str(run.BUDGET).encode())
        require(original == (a.writer, b.writer), "replaced socket")
        up[second] += 1
        probe[first] += 1
        uploads, echoes, probes = decode(await query(port, b"/settle?workers"))
        require(uploads == up and echoes == echo and probes[first] == 1 and not probes[second]
                and sum(probes) == 3 and all(y >= x for x, y in zip(probe, probes, strict=True)),
                "changed worker or category")
    finally:
        a.close()
        b.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    with patch.object(identity, "check", check):
        identity.main(parser.parse_args().binary)
