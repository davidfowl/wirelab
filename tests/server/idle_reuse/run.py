"""Correlate a client's second GET with the .NET listener's actual idle expiry (#137)."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import select
import socket
import sys
from tempfile import TemporaryDirectory
from time import monotonic_ns, sleep

from tests.interop import server
from tests.library.consumers import HELLO, response
from tests.library.deadlines import CONNECT_SECONDS, HEADER_SECONDS
from tests.server.idle_reuse.probe import build

GET = b"GET / HTTP/1.1\r\nHost: a\r\n\r\n"
SECOND = 10**9
MS = 10**6
OFFSETS = {"early": -2000, "passive": None, "late20": 20, "late60": 60, "late100": 100, "held": 20}


def wait_for(log, marker, seconds):
    until = monotonic_ns() + seconds * SECOND
    while marker not in log.read_text().splitlines():
        if monotonic_ns() >= until:
            raise TimeoutError(f"missing {marker}")
        sleep(.002)


def measure(peer, address, mode, log):
    peer.settimeout(CONNECT_SECONDS)
    started = monotonic_ns()
    peer.connect(address)
    port = peer.getsockname()[1]
    peer.settimeout(HEADER_SECONDS * 2)
    client = dict(start=started)
    with peer, peer.makefile("rb") as reader:
        peer.sendall(GET)
        fields = response(reader, 200, HELLO)
        client["first"] = monotonic_ns()
        assert "close" not in fields.get("Connection", "").lower()
        due = client["first"] + HEADER_SECONDS * SECOND
        if mode == "held":
            wait_for(log, f"hold {port}", 2 * HEADER_SECONDS)
        if mode != "passive":
            until = due + OFFSETS[mode] * MS
            select.select([peer], [], [], max(0, (until - monotonic_ns()) / SECOND))

        # A negative probe is a snapshot, never a reservation for another GET.
        outcome = "eof"
        try:
            if mode != "passive" and not select.select([peer], [], [], 0)[0]:
                client["attempt"] = monotonic_ns()
                peer.sendall(GET)
                client["sent"] = monotonic_ns()
            if peer.recv(1, socket.MSG_PEEK):
                assert "sent" in client, "unexpected response before reuse"
                response(reader, 200, HELLO)
                outcome = "reply"
            else:
                assert reader.read(1) == b""
        except ConnectionResetError:
            outcome = "reset"
        client["end"] = monotonic_ns()
    return dict(mode=mode, port=port, client=client, outcome=outcome)


def events(log, port):
    rows = []
    for line in log.read_text().splitlines():
        if line.startswith(f"reuse {port} "):
            _, _, at, event, value = line.split()
            rows.append((int(at), event, int(value)))
    return rows


def capture(app, folder):
    log = folder / "server.log"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        address = listener.getsockname()
    with ExitStack() as stack:
        peers = {name: stack.enter_context(socket.socket()) for name in OFFSETS}
        for peer in peers.values():
            peer.bind(("127.0.0.1", 0))
        held = peers["held"].getsockname()[1]
        env = dict(os.environ, REUSE_GATE_PORT=str(held))
        stack.enter_context(server(["dotnet", str(app), str(address[1])], address[1],
                                   env=env, stderr=stack.enter_context(log.open("x"))))
        with ThreadPoolExecutor(len(peers)) as pool:
            futures = [pool.submit(measure, peer, address, name, log) for name, peer in peers.items()]
            rows = [job.result() for job in futures]
        (folder / "clients.json").write_text(json.dumps(rows, indent=2) + "\n")
        until = monotonic_ns() + CONNECT_SECONDS * SECOND
        while any(not any(e == "released" for _, e, _ in events(log, r["port"])) for r in rows):
            if monotonic_ns() >= until:
                raise TimeoutError(f"missing release in {log}")
            sleep(.01)


def check(row, trace):
    mode, client, outcome = row["mode"], row["client"], row["outcome"]
    names = [e for _, e, _ in trace]
    assert names[0] == "accepted" and names[-2:] == ["disposing", "released"], names
    assert trace[0][2] == SECOND and trace[0][0] >= client["start"]
    assert [t for t, _, _ in trace] == sorted(t for t, _, _ in trace)
    arms = [(t, v) for t, e, v in trace if e == "arm"]
    assert all(v == HEADER_SECONDS * 1000 for _, v in arms)
    assert names[:6] == ["accepted", "arm", "armed", "dispatch", "arm", "armed"], names
    first = client["first"]
    assert trace[3][0] <= first <= client["end"]
    assert outcome in {"reply", "eof", "reset"}
    if "attempt" in client:
        assert mode != "passive"
        target = first + HEADER_SECONDS * SECOND + OFFSETS[mode] * MS
        assert target <= client["attempt"] <= client["end"], "wrong send window"
        if mode == "early":
            assert client["attempt"] < trace[4][0] + HEADER_SECONDS * SECOND, "missed predeadline control"
    if "sent" in client:
        assert client["attempt"] <= client["sent"] <= client["end"]
    if outcome == "reply":
        assert mode not in {"passive", "held"}
        assert names[6:] == ["dispatch", "arm", "armed", "shutdown", "sent_fin", "disposing", "released"], names
        assert client["attempt"] <= trace[6][0] <= client["end"] and "sent" in client
    else:
        assert mode != "early", "predeadline reuse failed"
        assert names[6:] == ["idle_expired", "exception"] + (["hold"] if mode == "held" else []) + [
            "disposing", "released"], names
        assert trace[6][0] <= client["end"], "client ended before idle cancellation"
        if mode == "passive":
            elapsed = (client["end"] - first) / SECOND
            assert outcome == "eof" and HEADER_SECONDS - .5 <= elapsed < HEADER_SECONDS * 1.35, elapsed
        elif mode == "held":
            assert trace[8][0] <= client["attempt"] <= trace[-2][0] and "sent" in client
            assert trace[-2][2] == len(GET) and outcome == "reset", "held control failed to reproduce reset"
        else:
            assert outcome == "eof", "unexpected reset in unheld trial"


def replay(folder):
    rows = json.loads((folder / "clients.json").read_text())
    assert [r["mode"] for r in rows] == list(OFFSETS)
    assert len({r["port"] for r in rows}) == len(OFFSETS)
    failed = []
    for row in rows:
        trace = events(folder / "server.log", row["port"])
        base = row["client"]["first"] + HEADER_SECONDS * SECOND
        def relative(t):
            return round((t - base) / MS, 3)

        print(row["mode"], row["outcome"],
              {k: relative(t) for k, t in row["client"].items() if k not in ("start", "first")},
              [(e, relative(t), v) for t, e, v in trace[4:]], flush=True)
        try:
            check(row, trace)
        except (AssertionError, KeyError, IndexError) as error:
            failed.append((row["mode"], repr(error)))
    if failed:
        raise AssertionError(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--keep", type=Path)
    action.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if not __debug__ or sys.platform != "linux":
        parser.error("run on Linux with assertions enabled")
    if args.keep:
        args.keep.mkdir()
        with TemporaryDirectory() as tmp:
            capture(build(Path(tmp)), args.keep)
    replay(args.keep or args.replay)
