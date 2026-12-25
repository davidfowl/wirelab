"""Replace one version of a server with another under load, and go back.

One port, one process at a time. Each swap stops the old process gracefully,
waits for it to exit and starts the other. Every reply names its version, and
every process reports how often its handler ran."""
import argparse
import asyncio
import csv
import io
from pathlib import Path
import random
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OLD = "4d43be2d2766796c89c485bdbdd07d8684040d64"
SOURCE = {"C#": "src/csharp", "Blood": "src/blood"}
PROGRAM = {"C#": "csharp", "Blood": "blood"}
CLIENTS, PAUSE = 24, 1.0
# Too large for the socket buffers, so some replies are partly sent at a stop.
LARGE = 512 * 16384


def build(name, folder, source):
    """Build the rollout server on the library in `source`, a directory."""
    (folder / "src").mkdir(parents=True)
    shutil.copytree(source, folder / SOURCE[name], ignore=shutil.ignore_patterns("bin", "obj", "wire"))
    here = folder / "bench/rollout" / PROGRAM[name]
    shutil.copytree(HERE / PROGRAM[name], here, ignore=shutil.ignore_patterns("bin", "obj", "rollout"))
    shutil.copy(ROOT / "global.json", folder)
    (folder / "workspace.blood").write_text('Workspace { members: ["src/blood", "bench/rollout/blood"] }\n')
    command = (["dotnet", "build", "-c", "Release", "--disable-build-servers", "--verbosity", "quiet"] if name == "C#"
               else ["blood", "build", "-o", "rollout"])
    result = subprocess.run(command, cwd=here, text=True, capture_output=True, timeout=300)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    return ["dotnet", str(here / "bin/Release/net11.0/Probe.dll")] if name == "C#" else [str(here / "rollout")]


def revision(name, commit, folder):
    data = subprocess.run(["git", "archive", commit, SOURCE[name]], cwd=ROOT, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(folder, filter="data")
    return folder / SOURCE[name]


class Traffic:
    def __init__(self, port):
        self.port, self.running = port, True
        # The only version that may answer. None while a swap is under way.
        self.expected = None
        self.replies = dict.fromkeys("on", 0)
        self.closed = dict.fromkeys(("GET", "POST"), 0)
        self.wrong, self.refused, self.answered = [], [], []

    async def client(self, seed):
        pick, reader, writer = random.Random(seed), None, None
        while self.running:
            if writer is None:
                try:
                    reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
                except OSError:
                    self.refused.append(time.monotonic())
                    await asyncio.sleep(.002)
                    continue
            mark, kind = b"?%d-" % pick.getrandbits(50), pick.random()
            method = "GET" if kind < .8 else "POST"
            head = b""
            try:
                if kind < .75:
                    writer.write(b"GET /%s HTTP/1.1\r\nHost: a\r\n\r\n" % mark)
                elif kind < .8:
                    writer.write(b"GET /large HTTP/1.1\r\nHost: a\r\n\r\n")
                else:
                    writer.write(b"POST /%s HTTP/1.1\r\nHost: a\r\nContent-Length: 9000\r\n\r\n" % mark + b"p" * 9000)
                head = await reader.readuntil(b"\r\n\r\n")
                low = head.lower()
                body = await reader.readexactly(int(low.split(b"content-length: ")[1].split(b"\r\n")[0]))
                who = body[:1].decode()
                wanted = who.encode() * LARGE if .75 <= kind < .8 else who.encode() + mark + (b"0" if kind < .75 else b"9000")
                if not head.startswith(b"HTTP/1.1 200") or who not in ("o", "n") or body != wanted:
                    self.wrong.append(f"{method}: {head[:20]} {body[:60]}")
                elif self.expected and who != self.expected:
                    self.wrong.append(f"{method}: answered by {who}, expected {self.expected}")
                else:
                    self.replies[who] += 1
                    self.answered.append((time.monotonic(), who))
                if b"connection: close" in low:
                    writer.close()
                    writer = None
            except (OSError, EOFError) as error:
                # Nothing came back. The server closed the kept connection as
                # we sent, and the client has to retry.
                partial = getattr(error, "partial", b"")
                if head or partial:
                    self.wrong.append(f"{method}: cut off after {len(head)} + {len(partial)} bytes")
                self.closed[method] += 1
                writer.close()
                writer = None
        if writer:
            writer.close()


async def roll(name, commands, swaps, note):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    traffic, rows, missed, ran, server = Traffic(port), [], [], dict.fromkeys("on", 0), None

    async def start(who):
        child = await asyncio.create_subprocess_exec(*commands[who], str(port), who, stdin=subprocess.PIPE,
                                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        limit = time.monotonic() + 10
        while True:
            if child.returncode is not None:
                raise RuntimeError(f"{who} did not start: {(await child.stderr.read())[:300]}")
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.close()
                return child
            except OSError:
                if time.monotonic() > limit:
                    raise RuntimeError(f"{who} is not listening") from None
                await asyncio.sleep(.002)

    async def stop(child, who):
        child.stdin.close()
        output = (await asyncio.wait_for(child.communicate(), 15))[0].decode().split()
        result, calls = output[-2:]
        ran[who] += int(calls)
        return result

    clients = []
    try:
        server, who = await start("o"), "o"
        traffic.expected = who
        clients = [asyncio.create_task(traffic.client(seed)) for seed in range(CLIENTS)]
        for swap in range(swaps):
            await asyncio.sleep(PAUSE)
            closed, begin = dict(traffic.closed), time.monotonic()
            traffic.expected = None
            result = await stop(server, who)
            stopped, gone = time.monotonic(), who
            if result != "Drained":
                missed.append(f"swap {swap}: the stop ended as {result}")
            who = "n" if who == "o" else "o"
            server = await start(who)
            await asyncio.sleep(.2)
            # The old process has exited. What it sent may still be in the
            # clients' socket buffers, and a lost reply will never arrive.
            limit = time.monotonic() + 5
            while ran[gone] != traffic.replies[gone] and time.monotonic() < limit:
                await asyncio.sleep(.01)
            if ran[gone] != traffic.replies[gone]:
                missed.append(f"swap {swap}: {gone} ran {ran[gone]} requests, clients have {traffic.replies[gone]} replies")
            traffic.expected = who
            gap = [moment for moment in traffic.refused if moment >= begin]
            after = [moment for moment, by in traffic.answered if moment > stopped and by == who]
            rows.append({"server": name, "swap": swap, "to": {"o": "old", "n": "new"}[who], "stop_ms": round((stopped - begin) * 1000, 1),
                         "refused_for_ms": round((after[0] - gap[0]) * 1000, 1) if gap and after else 0,
                         "get_unanswered": traffic.closed["GET"] - closed["GET"], "post_unanswered": traffic.closed["POST"] - closed["POST"]})
            note(rows[-1])
        traffic.running = False
        await asyncio.wait_for(asyncio.gather(*clients), 15)
        result = await stop(server, who)
        if result != "Drained" or ran[who] != traffic.replies[who]:
            missed.append(f"at the end: {result}, {who} ran {ran[who]} requests, clients have {traffic.replies[who]} replies")
        missed += traffic.wrong[:5]
        note(f"{name}: {traffic.replies['o']} replies from the old build, {traffic.replies['n']} from the new")
        return rows, missed
    finally:
        for client in clients:
            client.cancel()
        if server and server.returncode is None:
            server.kill()


def pair(name, work, old=OLD, new=None):
    """Commands for the old and the new build. `new` may name altered sources."""
    return {"o": build(name, work / "old", revision(name, old, work / "archive")),
            "n": build(name, work / "new", new or ROOT / SOURCE[name])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--servers", nargs="+", default=list(SOURCE), choices=SOURCE)
    parser.add_argument("--swaps", type=int, default=20)
    parser.add_argument("--csv", default="rollout.csv")
    args = parser.parse_args()
    rows, failed = [], False
    for name in args.servers:
        with tempfile.TemporaryDirectory() as tmp:
            result, missed = asyncio.run(roll(name, pair(name, Path(tmp)), args.swaps, lambda row: print(row, flush=True)))
        rows += result
        failed |= bool(missed)
        print(f"{name}: " + ("every limit held" if not missed else "missed limits\n  " + "\n  ".join(missed)), flush=True)
    with open(args.csv, "w", newline="") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    sys.exit(failed)
