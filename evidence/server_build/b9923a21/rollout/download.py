"""Keep an original download through primary controller loss and a new worker's GET."""
import asyncio
from functools import partial
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from time import monotonic_ns

from bench.rollout.receipts.replay import require
from bench.soak import run
from bench.soak.origin import demand, limits, proxied, sockets
from . import pressure, samples, takeover
from .run import driver, RC9, targets

# Leave a partial final 16 KiB segment. Read in whole cycles of the 251-byte pattern.
SIZE = (32 << 20) + 37
BLOCK = bytes(range(251)) * 1024
MARKS = ("held", "reload", "first", "pending", "lost", "takeover", "pending_after",
         "fresh", "released", "complete", "exited", "stopped")


def pending(pid, port):
    """Observe the one established upstream connection on the old origin."""
    began = monotonic_ns()
    process = Path("/proc") / str(pid)

    def start():
        # Field 22 follows a parenthesized command which may contain ')'.
        return limits.number((process / "stat").read_text().rpartition(")")[2].split()[19])

    ticks = start()
    require((process / "ns/net").readlink() == Path("/proc/self/ns/net").readlink(),
            "different observer namespace")
    owned = {}
    for entry in (process / "fd").iterdir():
        try:
            owned[int(entry.name)] = str(entry.readlink())
        except FileNotFoundError:
            # Another socket closed. We still require our descriptor twice.
            continue
    output = subprocess.check_output(
        ["ss", "-tinHe4O", f"src 127.0.0.1 and sport = :{port}"], text=True, timeout=1)
    rows = [line.split() for line in output.splitlines() if line.startswith("ESTAB ")]
    if len(rows) != 1:
        raise RuntimeError("inconclusive download, expected one established upstream")
    fields, = rows
    require(fields[3] == f"127.0.0.1:{port}" and fields[4].startswith("127.0.0.1:"), "different endpoints")

    def counter(name):
        found = [word.split(":", 1)[1] for word in fields if word.startswith(name + ":")]
        if not found and name == "bytes_acked":
            # Keep the actual delivery outcome even when this kernel lacks
            # TCP_INFO. Replay requires a positive count for both observations.
            return None
        if len(found) != 1:
            raise RuntimeError(f"inconclusive download, missing or ambiguous {name} in ss")
        return limits.number(found[0])

    inode = counter("ino")
    descriptors = [n for n, link in owned.items() if link == f"socket:[{inode}]"]
    require(len(descriptors) == 1, "expected one origin descriptor for the upstream")
    fd, = descriptors
    sockets.recheck(pid, dict(fd=fd, inode=inode, port=port))
    require(ticks == start(), "origin changed during sampling")
    queued, acked = limits.number(fields[2]), counter("bytes_acked")
    if not queued or acked == 0:
        raise RuntimeError("inconclusive download, no outstanding or acknowledged bytes")
    return dict(pid=pid, start_ticks=ticks, port=port, peer_port=limits.number(fields[4].split(":")[1]),
                fd=fd, inode=inode, send_q=queued, bytes_acked=acked,
                began_ns=began, ended_ns=monotonic_ns())


def check_pending(before, after, port, size):
    identity = ("pid", "start_ticks", "port", "peer_port", "fd", "inode")
    for row in (before, after):
        require(row.get("bytes_acked") is not None, "inconclusive download, missing bytes_acked")
        for key in (*identity, "send_q", "bytes_acked", "began_ns", "ended_ns"):
            require(key in row, f"missing download {key}")
            demand.count(row, key)
        require(0 < row["port"] == port <= 65535 and 0 < row["peer_port"] <= 65535
                and min(row["pid"], row["inode"], row["start_ticks"]) > 0, "invalid download identity")
        require(row["began_ns"] <= row["ended_ns"], "reversed observation")
        # A full response can sit in TCP after the writer finishes. Include
        # unacknowledged bytes and even the headers before comparing to body size.
        require(row["send_q"] > 0 and 0 < row["bytes_acked"] < size - row["send_q"],
                "inconclusive download, no evidence of an unfinished origin send")
    require(all(before[key] == after[key] for key in identity), "different download socket")
    require(before["ended_ns"] <= after["began_ns"] and before["bytes_acked"] <= after["bytes_acked"],
            "overlapping observations or reversed acknowledgement count")


async def receive(reader, size):
    digest = sha256()
    for offset in range(0, size, len(BLOCK)):
        expected = BLOCK[:size - offset]
        chunk = await reader.readexactly(len(expected))
        require(chunk == expected, "wrong streamed response bytes")
        digest.update(chunk)
    require(await reader.read(1) == b"", "missing EOF after response")
    return digest.hexdigest()


def expected_digest():
    digest = sha256()
    for offset in range(0, SIZE, len(run.PATTERN)):
        digest.update(run.PATTERN[:SIZE - offset])
    return digest.hexdigest()


class Download(pressure.Pressure):
    async def exercise(self, row, start):
        step = row["step"]
        row.update(base_ns=start, pids=[host.pid for host in self.hosts])
        old, new = self.origins
        retiring = self.hosts[0]
        response, fresh = proxied.Peer(self.port), proxied.Peer(self.port)
        response.ordinal, fresh.ordinal = -1, -2

        def observe():
            if self.groups[0] is not None:
                records = row.setdefault("limits", [[], []])
                for target, group, pid in zip(records, self.groups, row["pids"], strict=True):
                    target.append(samples.sample(group, pid))

        def now():
            return monotonic_ns() - start

        try:
            async with asyncio.timeout(10):
                observe()
                await response.begin(b"GET /bytes/%d" % SIZE, b"Connection: close\r\n")
                status, head = await response.head()
                fields = head.split(b"\r\n")
                require(status == 200 and b"x-wirelab-upstream: 200" in fields
                        and b"connection: close" in fields
                        and [x for x in fields if x.startswith(b"content-length:")] == [
                            b"content-length: %d" % SIZE], "wrong download headers")
                step["held"] = now()
                await self.request_reload(0, step)
                step["before"] = pending(retiring.pid, old)
                observe()
                step["pending"] = now()
                self.confirm_loss(now, step)
                step["takeover"] = now()
                step["after"] = pending(retiring.pid, old)
                step["pending_after"] = now()
                await fresh.get(b"/echo?fresh", b"?fresh")
                step["fresh"] = now()
                require(retiring.poll() is None and len(driver.retired(*self.state(), 0, 2)) == 1,
                        "outgoing worker lost")
                step["released"] = now()
                step["body_sha256"] = await receive(response.reader, SIZE)
                step["complete"] = now()
                await driver.until(lambda: len(driver.retired(*self.state(), 0, 2)) == 2)
                step["exited"] = now()
                step["free"] = int(await run.ask(old, b"/free"))
                row["free"] = int(await run.ask(new, b"/free"))
                observe()
                retiring.stdin.close()
                retiring.stdin = None
                await driver.until(lambda: retiring.poll() is not None)
                step["stopped"] = now()
        finally:
            response.close()
            fresh.close()


def check_limits(row, groups):
    step = row["step"]
    base = row["base_ns"]
    for pid, records in zip(row["pids"], row["limits"], strict=True):
        samples.validate(records)
        ready, busy, drained = records
        identity = ready["identity"]
        require(identity["pid"] == pid and identity["group_inode"] not in groups, "wrong process or reused group")
        groups.add(identity["group_inode"])
        if pid == row["pids"][0]:
            require(step["before"]["start_ticks"] == identity["start_ticks"], "different writer process")
        require(base <= ready["began_ns"] <= ready["ended_ns"] <= base + step["held"]
                and step["before"]["ended_ns"] <= busy["began_ns"] <= busy["ended_ns"] <= base + step["pending"]
                and base + step["exited"] <= drained["began_ns"] <= drained["ended_ns"] <= base + step["stopped"],
                "resource readings outside the handoff")


def validate(rows, *, hosted=False):
    pair = targets(RC9)
    traces, groups = [], set()
    check_groups = hosted or any("limits" in row for row in rows)
    for row, direction, builds in zip(rows, pressure.DIRECTIONS, (pair, pair[::-1]), strict=True):
        require("failure" not in row and row.get("checked_after") is True, "unfinished download")
        require(row["direction"] == direction and row["builds"] == [b.identity() for b in builds],
                "different build or direction")
        takeover.check_handoff(row, pressure.template())
        step = row["step"]
        times = [demand.count(step, key) for key in MARKS]
        require(all(a < b for a, b in zip(times, times[1:])), "wrong download order")
        old, new = row["ports"]
        before, after = step["before"], step["after"]
        check_pending(before, after, old, SIZE)
        base = demand.count(row, "base_ns")
        require(len(set(row["pids"])) == len(row["pids"]) == 2 and before["pid"] == row["pids"][0]
                and base + step["first"] <= before["began_ns"] <= before["ended_ns"] <= base + step["pending"]
                and base + step["takeover"] <= after["began_ns"] <= after["ended_ns"] <= base + step["pending_after"],
                "wrong writer or observations outside the loss interval")
        require(step["body_sha256"] == expected_digest() and step["free"] == row["free"] == run.BUDGET,
                "download content or credit mismatch")
        workers = row["workers"]
        get, streamed = row["attempts"]
        require(get.split()[0] in workers[2:] and
                get == f'{get.split()[0]} -2 GET /echo PASSED 127.0.0.1:{new} 200 200', "wrong replacement")
        owner = workers[1 - step["first_worker"]]
        require(streamed == f"{owner} -1 GET /bytes/{SIZE} PASSED 127.0.0.1:{old} 200 200", "wrong writer")
        takeover.check_counts(row, 2, 2)  # One proxied GET and a direct credit check each.
        if check_groups:
            require("limits" in row, "missing resource observations")
            check_limits(row, groups)
        traces.append(takeover.trace(f"{direction} download", MARKS))
    return "\n".join(traces)


def capture(archives, nginx, rows, *, groups=None):
    pressure.exercise(archives, nginx, rows, Download, groups)
    return validate(rows, hosted=groups is not None)


if __name__ == "__main__":
    hosted = sys.argv[1:2] == ["--hosted"]
    groups = None
    if hosted:
        sys.argv.pop(1)
        if sys.argv[1:2] != ["--replay"]:
            prefix = sys.argv.pop(1)
            groups = {direction: [Path(f"{prefix}-{direction}-{i}") for i in range(2)]
                      for direction in pressure.DIRECTIONS}
    pressure.main(partial(capture, groups=groups), partial(validate, hosted=hosted))
