"""Short fixed-work ownership observation at the two-stage collector (#257)."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..current_bursts.measure import Timed
from ..live_buffer.body_size.workers.maps import observe
from ..long_run import measure
from ..report import require
from ..turnover import measure as turnover

WORK = "fixed_rotate"
PLAN = {WORK: turnover.PLAN[WORK]}
PERIODS = 3
FIELDS = ("live", "high", "promotions", "drops", "low_high")


def mappings(pid):
    begin, end, totals = observe.measure(pid)
    # Emit only aggregate counts. No addresses or names from smaps.
    ordinary = totals["ordinary"]
    return dict(map_ns=end - begin, ordinary_kib=ordinary["Size"],
                ordinary_rss=ordinary["Rss"], ordinary_anon=ordinary["Anonymous"],
                all_anon=sum(group["Anonymous"] for group in totals.values()))


async def owners(peer):
    peer.writer.write(b"GET /owners HTTP/1.1\r\nHost: a\r\n\r\n")
    status, head = await peer.head()
    require(status == 200 and b"connection: close" not in head, "lost control connection")
    length = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
    body = await peer.reader.readexactly(length)
    # Bare adapter echoes the empty query for the same request.
    values = body.split()
    require(not body or len(values) == 5 and all(v.isdigit() for v in values), "counter format")
    return dict.fromkeys(FIELDS, -1) if not body else dict(zip(FIELDS, map(int, values), strict=True))


class Observed(Timed):
    async def wave(self, wave, uploads, clients, probe):
        result = await super().wave(wave, uploads, clients, probe)
        # The previous wave has paid back its entire credit. Only this
        # driver can launch the next one, after both observations.
        result.update(await owners(probe))
        result.update(mappings(self.pid))
        return result


class Snapshot(measure.Snapshot):
    def quiet(self):
        return dict(super().quiet(), **mappings(int(self.proc.name)))


def capture(stage, owners_binary, output, reverse=False):
    builds = dict(stage=stage, owners=owners_binary)
    order = list(builds)
    if reverse:
        order.reverse()
    require(PLAN[WORK][1] == PERIODS, "changed cold plan")
    with patch.object(turnover, "Turnover", Observed), patch.object(measure, "Snapshot", Snapshot), \
         patch.object(measure, "PLAN", PLAN), patch.object(measure, "PERIODS", PERIODS):
        return measure.measure(builds, [(WORK, label) for label in order], output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path)
    parser.add_argument("owners", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.stage, args.owners, args.output, args.reverse))
