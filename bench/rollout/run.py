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
ORIGINAL_PROBE = "c871c40b232d47391580b63f721e006607e28e33"
ACTIVATION = "04abc43e911cbb4be1aa30ba20f9eed287dc17be"
# The last probe before every Blood host had to name how an abandoned reply ends (#436).
BEFORE_ABORT = "769de7eee35ed4431c20e9d18fc4611ddb4d4ccd"
SOURCE = {"C#": "src/csharp", "Blood": "src/blood"}
PROGRAM = {"C#": "csharp", "Blood": "blood"}
CLIENTS, PAUSE = 24, 1.0
# Too large for the socket buffers, so some replies are partly sent at a stop.
LARGE = 512 * 16384
# First native build with shared listener support, before #82's grace fix.
RATTLE_ACTIVATION = "baf48c0c1880dbbcf8799440f2cbc5d883444c4c"


def pinned(commit, path):
    return subprocess.check_output(["git", "show", f"{commit}:{path}"], cwd=ROOT)


def with_listener(name, source):
    """Backport just the listener layer in the temporary old source tree."""
    files = ("HttpServer.cs", "ServerOptions.cs", "Server.cs") if name == "C#" else ("listener.blood", "shutdown.blood")
    for file in files:
        path = source / file
        data = pinned(ACTIVATION, f"{SOURCE[name]}/{file}")
        if file == "Server.cs":
            # Keep the old request/response loop and its reservation lifetime.
            boundary = b"    static bool Token(char c)"
            prefix, _ = data.split(boundary)
            _, original = path.read_bytes().split(boundary)
            data = prefix + boundary + original
        path.write_bytes(data)
    return source


def build(name, folder, source, *, legacy=False):
    """Build the rollout server on the library in `source`, a directory."""
    (folder / "src").mkdir(parents=True)
    shutil.copytree(source, folder / SOURCE[name], ignore=shutil.ignore_patterns("bin", "obj", "wire", ".blood"))
    here = folder / "bench/rollout" / PROGRAM[name]
    shutil.copytree(HERE / PROGRAM[name], here, ignore=shutil.ignore_patterns("bin", "obj", "rollout", ".blood"))
    if legacy:
        # The unmodified older library cannot compile the new overloads.
        file = "Program.cs" if name == "C#" else "main.blood"
        (here / file).write_bytes(pinned(ORIGINAL_PROBE, f"bench/rollout/{PROGRAM[name]}/{file}"))
    elif name == "Blood" and not (source / "abort.blood").exists():
        # An older library with the listener backported has no such choice to name.
        for file in ("main.blood", "package.blood"):
            (here / file).write_bytes(pinned(BEFORE_ABORT, f"bench/rollout/blood/{file}"))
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
        self.receipts = None
        # The only version that may answer. None while a swap is under way.
        self.expected = None
        self.connections = self.fresh_unanswered = self.gap_connections = 0
        self.replacing = False
        self.replacement = None
        self.last_reply = dict.fromkeys("on", 0.0)
        self.replies = dict.fromkeys("on", 0)
        self.closed = dict.fromkeys(("GET", "POST"), 0)
        self.wrong, self.connect_failures, self.answered = [], [], []
        self.refusals = 0

    async def client(self, seed):
        pick, reader, writer = random.Random(seed), None, None
        owner = None
        while self.running:
            fresh = writer is None
            in_gap = fresh and self.replacing
            gap_owner = self.replacement if in_gap else None
            if fresh:
                owner = None
                try:
                    reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
                    self.connections += 1
                    connection = self.connections
                    if self.receipts is not None:
                        self.receipts.connected(seed, connection)
                    if in_gap:
                        self.gap_connections += 1
                except OSError as error:
                    self.connect_failures.append(time.monotonic())
                    if isinstance(error, ConnectionRefusedError):
                        self.refusals += 1
                    await asyncio.sleep(.002)
                    continue
            mark, kind = b"?%d-" % pick.getrandbits(50), pick.random()
            method = "GET" if kind < .8 else "POST"
            post = None
            if self.receipts is not None and method == "POST":
                post = self.receipts.begin(connection)
                mark = b"?%d-" % post
            head = b""
            try:
                if kind < .75:
                    writer.write(b"GET /%s HTTP/1.1\r\nHost: a\r\n\r\n" % mark)
                elif kind < .8:
                    writer.write(b"GET /large HTTP/1.1\r\nHost: a\r\n\r\n")
                else:
                    writer.write(b"POST /%s HTTP/1.1\r\nHost: a\r\nContent-Length: 9000\r\n\r\n" % mark + b"p" * 9000)
                head = await reader.readuntil(b"\r\n\r\n")
                fields = head.lower().split(b"\r\n")[1:]
                suffix = mark + (b"0" if kind < .75 else b"9000")
                large = .75 <= kind < .8
                size = LARGE if large else 1 + len(suffix)
                lengths = [line.partition(b":")[2].strip() for line in fields if line.startswith(b"content-length:")]
                if (not head.startswith(b"HTTP/1.1 200 ") or lengths != [str(size).encode()]
                        or any(line.startswith(b"transfer-encoding:") for line in fields)):
                    self.wrong.append(f"{method}: wrong response head {head[:120]!r}")
                    writer.close()
                    writer = None
                    continue
                body = await reader.readexactly(size)
                who = body[:1].decode("ascii", "replace")
                wanted = body[:1] * LARGE if large else body[:1] + suffix
                if who not in ("o", "n") or body != wanted:
                    self.wrong.append(f"{method}: {head[:20]} {body[:60]}")
                elif gap_owner and who != gap_owner:
                    self.wrong.append(f"{method}: gap connection answered by {who}, expected {gap_owner}")
                elif self.expected and who != self.expected:
                    self.wrong.append(f"{method}: answered by {who}, expected {self.expected}")
                elif owner and who != owner:
                    self.wrong.append(f"{method}: connection changed from {owner} to {who}")
                else:
                    if self.receipts is not None and fresh:
                        self.receipts.first_reply(connection, who)
                    owner = who
                    self.replies[who] += 1
                    self.last_reply[who] = time.monotonic()
                    self.answered.append((self.last_reply[who], who))
                    if post is not None:
                        self.receipts.end(post, who)
                if b"connection: close" in fields:
                    writer.close()
                    writer = None
            except (OSError, EOFError) as error:
                # A reused socket can close before the next request is
                # admitted. A new connection opened after exit has no such
                # old owner. Count a reset even if no bytes reached a handler.
                if fresh:
                    self.fresh_unanswered += 1
                if in_gap:
                    self.wrong.append(f"{method}: lost first reply on a gap connection")
                partial = getattr(error, "partial", b"")
                if head or partial:
                    self.wrong.append(f"{method}: cut off after {len(head)} + {len(partial)} bytes")
                if post is not None:
                    self.receipts.end(post, None)
                self.closed[method] += 1
                writer.close()
                writer = None
        if writer:
            writer.close()


def valid_marker(data, who):
    head, boundary, body = data.partition(b"\r\n\r\n")
    fields = head.lower().split(b"\r\n")[1:]
    lengths = [line.partition(b":")[2].strip() for line in fields if line.startswith(b"content-length:")]
    return (head.startswith(b"HTTP/1.1 200 ") and bool(boundary)
            and body == who.encode() + b"?ready0" and lengths == [b"8"]
            and not any(line.startswith(b"transfer-encoding:") for line in fields)
            and b"connection: close" in fields)


def account(row, traffic, ran, previous):
    """Partition failures at row boundaries, including time between swaps."""
    now = dict(traffic.closed, errors=len(traffic.connect_failures), refused=traffic.refusals)
    previous = previous or dict.fromkeys(now, 0)
    row.update(get_unanswered=now["GET"] - previous["GET"],
               post_unanswered=now["POST"] - previous["POST"],
               connect_errors=now["errors"] - previous["errors"],
               refused_connections=now["refused"] - previous["refused"],
               connections=traffic.connections, fresh_unanswered=traffic.fresh_unanswered,
               wrong_replies=len(traffic.wrong),
               old_handlers=ran["o"], new_handlers=ran["n"],
               old_replies=traffic.replies["o"], new_replies=traffic.replies["n"])
    return now


def mismatches(ran, traffic):
    """A late reply can change an already checked version's total."""
    return [f"{who} ran {ran[who]} requests, clients have {traffic.replies[who]} replies"
            for who in ran if ran[who] != traffic.replies[who]]


async def roll(name, commands, swaps, note, *, inherited=False, receipts=None):
    with socket.create_server(("127.0.0.1", 0), backlog=1024) as listener:
        port = listener.getsockname()[1]
        if inherited:
            listener.setblocking(False)
        else:
            listener.close()
        return await exercise(name, commands, swaps, note, port, listener if inherited else None, receipts=receipts)


async def exercise(name, commands, swaps, note, port, listener, *, receipts=None):
    traffic, rows, missed, ran, server = Traffic(port), [], [], dict.fromkeys("on", 0), None

    traffic.receipts = receipts

    async def start(who):
        args = [*commands[who], str(port), who]
        options = {}
        if listener:
            # Connect once with no worker present. TCP success alone cannot
            # show that a new process accepted the original connection.
            fd = listener.fileno()
            args.append(str(fd))
            options["pass_fds"] = (fd,)
            reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 5)
            writer.write(b"GET /?ready HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
        if receipts is not None:
            if not listener:
                raise ValueError("POST recording requires an inherited listener")
            args.append("receipts")
            receipts.start(who)
        child = None
        try:
            child = await asyncio.create_subprocess_exec(*args, stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options)
            if listener:
                data = await asyncio.wait_for(reader.read(), 10)
                if not valid_marker(data, who):
                    raise RuntimeError(f"{who}: missing or wrong queued reply {data[:120]!r}")
                traffic.replies[who] += 1
                return child
            limit = time.monotonic() + 10
            while True:
                if child.returncode is not None:
                    raise RuntimeError(f"{who} did not start: {(await child.stderr.read())[:300]}")
                try:
                    _, ready = await asyncio.open_connection("127.0.0.1", port)
                    ready.close()
                    return child
                except OSError:
                    if time.monotonic() > limit:
                        raise RuntimeError(f"{who} is not listening") from None
                    await asyncio.sleep(.002)
        except BaseException:
            if child and child.returncode is None:
                child.kill()
                await child.wait()
            raise
        finally:
            if listener:
                writer.close()

    async def stop(child, who):
        if receipts is not None:
            receipts.stop()
        child.stdin.close()
        output = (await asyncio.wait_for(child.communicate(), 15))[0].decode().split()
        if receipts is not None:
            receipts.report(who, output[2:])
            output = output[:2]
        if child.returncode or len(output) != 2 or not output[1].isdecimal():
            raise RuntimeError(f"{who}: unexpected exit {child.returncode} or stop report {output!r}")
        result, calls = output
        ran[who] += int(calls)
        return result

    clients = []
    previous = None
    try:
        server, who = await start("o"), "o"
        traffic.expected = who
        clients = [asyncio.create_task(traffic.client(seed)) for seed in range(CLIENTS)]
        for swap in range(swaps):
            await asyncio.sleep(PAUSE)
            # An open port or a queued readiness check alone cannot
            # establish that the original generation served real work.
            if swap == 0 and traffic.replies[who] <= int(listener is not None):
                missed.append("no ordinary reply from the initial process")
            begin = time.monotonic()
            traffic.expected = None
            result = await stop(server, who)
            stopped, gone = time.monotonic(), who
            if result != "Drained":
                missed.append(f"swap {swap}: the stop ended as {result}")
            who = "n" if who == "o" else "o"
            traffic.replacement = who
            traffic.replacing = listener is not None
            server = await start(who)
            traffic.replacing = False
            await asyncio.sleep(.2)
            # The old process has exited. What it sent may still be in the
            # clients' socket buffers, and a lost reply will never arrive.
            limit = time.monotonic() + 5
            while time.monotonic() < limit:
                if ran[gone] == traffic.replies[gone] and traffic.last_reply[who] > stopped:
                    break
                await asyncio.sleep(.01)
            if ran[gone] != traffic.replies[gone]:
                missed.append(f"swap {swap}: {gone} ran {ran[gone]} requests, clients have {traffic.replies[gone]} replies")
            traffic.expected = who
            gap = [moment for moment in traffic.connect_failures if moment >= begin]
            after = [moment for moment, by in traffic.answered if moment > stopped and by == who]
            first_ms = round((after[0] - stopped) * 1000, 1) if after else None
            rows.append({"server": name, "swap": swap, "to": {"o": "old", "n": "new"}[who], "stop_ms": round((stopped - begin) * 1000, 1),
                         "refused_for_ms": round(max(0, after[0] - gap[0]) * 1000, 1) if gap and after else 0,
                         "first_reply_ms": first_ms, "stop_result": result, "final_stop_result": ""})
            if listener:
                rows[-1].update(queued_reply=who, gap_connections=traffic.gap_connections)
            if not after:
                missed.append(f"swap {swap}: no ordinary replies from {who}")
            # Publish the last row only after all clients and the
            # final process have reported. Do not advance its baseline twice.
            if swap + 1 < swaps:
                previous = account(rows[-1], traffic, ran, previous)
                note(rows[-1])
        traffic.running = False
        await asyncio.wait_for(asyncio.gather(*clients), 15)
        result = await stop(server, who)
        if result != "Drained":
            missed.append(f"at the end: the stop ended as {result}")
        missed.extend("at the end: " + error for error in mismatches(ran, traffic))
        if listener:
            # An ordinary connect begun during handover can finish in gather.
            rows[-1]["gap_connections"] = traffic.gap_connections
            if traffic.connect_failures:
                missed.append(f"{len(traffic.connect_failures)} connection attempts failed")
        rows[-1]["final_stop_result"] = result
        account(rows[-1], traffic, ran, previous)
        note(rows[-1])
        missed += traffic.wrong[:5]
        note(f"{name}: {traffic.replies['o']} replies from the old build, {traffic.replies['n']} from the new")
        return rows, missed
    finally:
        for client in clients:
            client.cancel()
        if server and server.returncode is None:
            server.kill()
            await server.wait()


def pair(name, work, old=OLD, new=None, *, inherited=False):
    """Commands for the old and the new build. `new` may name altered sources."""
    if name == "Rattle":
        if inherited and old == OLD:
            old = RATTLE_ACTIVATION
        if new is not None:
            raise ValueError("The Rattle rollout builder uses the working tree for the new revision")
        if __package__:
            from .rattle import build as rattle_build
        else:
            from rattle import build as rattle_build
        return rattle_build.pair(work, old)
    source = revision(name, old, work / "archive")
    if inherited:
        with_listener(name, source)
    return {"o": build(name, work / "old", source, legacy=not inherited),
            "n": build(name, work / "new", new or ROOT / SOURCE[name])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--servers", nargs="+", default=list(SOURCE), choices=[*SOURCE, "Rattle"])
    parser.add_argument("--swaps", type=int, default=20)
    parser.add_argument("--inherited", action="store_true", help="hold one listening socket through every swap")
    parser.add_argument("--csv", default="rollout.csv")
    args = parser.parse_args()
    if args.swaps <= 0:
        parser.error("--swaps must be positive")
    rows, failed = [], False
    for name in args.servers:
        with tempfile.TemporaryDirectory() as tmp:
            commands = pair(name, Path(tmp), inherited=args.inherited)
            result, missed = asyncio.run(roll(name, commands, args.swaps, lambda row: print(row, flush=True),
                                              inherited=args.inherited))
        rows += result
        failed |= bool(missed)
        print(f"{name}: " + ("every limit held" if not missed else "missed limits\n  " + "\n  ".join(missed)), flush=True)
    with open(args.csv, "w", newline="") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    sys.exit(failed)
