"""Equal work per round with a full upload ledger. See #254."""
import argparse
import asyncio
import csv
from pathlib import Path
import time

from bench.soak import run

STARTS, ROUNDS = 3, 3
SLOTS = run.BUDGET // run.LARGEST


class Fixed(run.Traffic):
    upload_size = run.LARGEST

    async def reserve(self, peer):
        await peer.open()
        peer.writer.write(b"POST /sum HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n"
                          b"Content-Length: %d\r\n\r\n" % self.upload_size)
        if (await peer.head())[0] != 100:
            raise AssertionError("missing upload grant")

    async def refuse(self, peer):
        await peer.open()
        peer.writer.write(b"POST /sum HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n"
                          b"Content-Length: 1\r\n\r\n")
        status, head = await peer.head()
        if status != 503 or b"content-length: 0\r\n" not in head or await peer.reader.read(1):
            raise AssertionError("expected an empty refusal followed by EOF")
        self.refused += 1

    async def client(self, peer, index):
        marker = b"?%d" % index
        start = time.monotonic()
        await peer.get(b"/echo" + marker, marker)
        self.small.append(time.monotonic() - start)
        await peer.get(b"/bytes/1000000", run.PATTERN[:1_000_000])
        self.completed.append(2)
        self.served += 2

    async def finish(self, peer):
        peer.writer.write(run.BIG)
        await peer.writer.drain()
        await peer.finish(*await peer.head(), b"%d %d" % (run.LARGEST, run.BIG_SUM))
        self.served += 1

    async def run(self, seconds):
        # Use the interval only as a watchdog. No clock selects the work.
        grants = [run.Peer(self.port) for _ in range(SLOTS)]
        refusals = [run.Peer(self.port) for _ in range(SLOTS)]
        clients = [run.Peer(self.port) for _ in range(run.STEADY)]
        probe = run.Peer(self.port)
        try:
            async with asyncio.timeout(seconds):
                await asyncio.gather(*(self.reserve(p) for p in grants))
                await probe.get(b"/free", b"0")
                await asyncio.gather(*(self.refuse(p) for p in refusals))
                await asyncio.gather(*(self.finish(p) for p in grants),
                                     *(self.client(p, i) for i, p in enumerate(clients)))
        finally:
            for peer in [*grants, *refusals, *clients, probe]:
                peer.close()


def main(output, diagnostic=None):
    failed = False
    baseline = run.SERVERS["Rattle"][0]
    sequence = ["original"] * STARTS
    if diagnostic:
        if diagnostic.read_bytes() == Path(baseline).read_bytes():
            raise ValueError("expected a distinct diagnostic executable")
        sequence = ["original", "release", "release", "original", "original", "release"]
    with output.open("x") as stream:
        writer = None
        for start, variant in enumerate(sequence):
            binary = baseline if variant == "original" else str(diagnostic)
            run.SERVERS["Rattle"][0] = binary

            def record(row):
                nonlocal writer
                sample = {"start": start, "variant": variant, **row}
                if writer is None:
                    writer = csv.DictWriter(stream, sample, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(sample)
                stream.flush()

            try:
                rows, misses = run.soak("Rattle", ROUNDS, 15, record, resources=True, traffic_factory=Fixed)
            finally:
                run.SERVERS["Rattle"][0] = baseline
            for row in rows:
                if (row["served"], row["refused"], row["steady_min"], row["steady_max"]) != (
                        SLOTS + 2 * run.STEADY, SLOTS, 2, 2):
                    raise AssertionError("unequal work")
            print(start, [row["quiet_kib"] for row in rows], misses, flush=True)
            failed |= bool(misses)
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--diagnostic", type=Path, help="separate native build with release_kept at /settle")
    args = parser.parse_args()
    raise SystemExit(main(args.output, args.diagnostic))
