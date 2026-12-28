"""Interrupt and overlap requests on connections that a proxy shares.

Handlers record what they get. Every failure is counted, and a reply counts as
complete only if its framing says so. See run.py for requests split by a proxy."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import random
import shutil
import socket
import sys
import tempfile
import time

from comparison.proxies.run import (ATTACKS, HOST, OURS, PROXIES, SERVERS, checksum, chunks, exchange, prepare, running)

CLIENTS, SECONDS = 16, 6
IDLE_MS, IDLE_TRIALS = 300, 60


def request(method, target, body=b"", chunked=False):
    if method == "GET":
        framing, wire = b"", b""
    elif chunked:
        framing, wire = b"Transfer-Encoding: chunked\r\n", chunks(body, 4000)
    else:
        framing, wire = b"Content-Length: %d\r\n" % len(body), body
    return f"{method} {target} HTTP/1.1\r\n".encode() + HOST + framing + b"\r\n" + wire


def expected(method, target, body=b""):
    return f"{method} {target} {len(body)} {checksum(body)} -"


def attempt(port, data, method="GET", wait=10):
    """Status and content, or the reason there was no complete reply."""
    try:
        status, _, body = exchange(port, data, method.encode(), wait)
        return status, body
    except (OSError, EOFError) as error:
        return type(error).__name__, b""


def leave(port, data, read=0):
    """Send some bytes, read a little and go."""
    try:
        with socket.create_connection(("127.0.0.1", port), 5) as peer:
            peer.settimeout(5)
            peer.sendall(data)
            if read:
                peer.recv(read)
    except OSError:
        pass


def entries(backend):
    status, body = attempt(backend, request("GET", "/log"))
    if status != 200:
        raise RuntimeError(f"no log: {status}")
    return body.decode().splitlines()


def follow(port, tag):
    """Three later clients. Return what went wrong for them."""
    wrong = []
    for number in range(3):
        target = f"/after-{tag}-{number}"
        status, body = attempt(port, request("GET", target))
        if (status, body.decode()) != (200, expected("GET", target)):
            wrong.append(f"{status} {body[:40]}")
    return wrong


def cases(server, command, proxy, tools, only_endings=False):
    rows = []

    def row(case, limit_broken, detail):
        rows.append({"server": server, "proxy": proxy, "case": case,
                     "result": "BROKEN" if limit_broken else "held", "detail": detail})

    with running(server, command, proxy, tools) as (backend, port, _):
        body = bytes(i % 251 for i in range(60000))
        for chunked in (False, True):
            for turn in range(10):
                data = request("POST", "/cut", body, chunked)
                leave(port, data[:len(data) * (turn + 1) // 11])
            wrong = follow(port, "cut")
            time.sleep(.3)
            seen = [line for line in entries(backend) if "/cut" in line]
            row(f"client leaves an upload, {'chunked' if chunked else 'length'}", seen or wrong,
                f"handler saw {len(seen)} of 10, later clients failed {len(wrong)}")

        for target in ("/fail", "/fail-length"):
            got = Counter(attempt(port, request("GET", target), wait=2)[0] for _ in range(10))
            wrong = follow(port, "fail")
            row(f"handler fails, {'chunked' if target == '/fail' else 'length'}", got[200] or wrong,
                f"client got {dict(got)}, later clients failed {len(wrong)}")

        if only_endings:
            return rows

        for target in ("/large", "/stream"):
            # More than the server's 64 connections, so a lost one would show.
            for _ in range(80):
                leave(port, request("GET", target), read=1000)
            wrong = follow(port, "leave")
            row(f"client leaves a reply, {target[1:]}", wrong, f"80 left, later clients failed {len(wrong)}")

        entries(backend)
        for chunked in (False, True):
            got = Counter(attempt(port, request("POST", "/big", bytes(2 << 20), chunked), "POST")[0] for _ in range(5))
            wrong = follow(port, "big")
            seen = [line for line in entries(backend) if "/big" in line]
            row(f"upload over the limit, {'chunked' if chunked else 'length'}", seen or wrong or got[200],
                f"client got {dict(got)}, handler saw {len(seen)}, later clients failed {len(wrong)}")

    # Send each POST about when the server gives up on the idle connection.
    with running(server, command, proxy, tools, str(IDLE_MS)) as (backend, port, relay):
        got, fresh = {}, 0
        attempt(port, request("GET", "/warm"))
        for turn in range(IDLE_TRIALS):
            time.sleep((IDLE_MS - 12 + turn % 20) / 1000)
            before, target = relay.connections, f"/idle-{turn}"
            got[target] = attempt(port, request("POST", target, b"pay"), "POST")[0]
            fresh += relay.connections > before
        ran = Counter(line.split()[1] for line in entries(backend))
        twice = [target for target in got if ran[target] > 1]
        lost = [target for target, status in got.items() if status == 200 and ran[target] != 1]
        odd = [status for status in got.values() if status not in (200, 502, 503, "EOFError", "ConnectionResetError")]
        row("idle connection closes", twice or lost or odd or not 0 < fresh < IDLE_TRIALS,
            f"{IDLE_TRIALS} POSTs, {fresh} on a new connection, client got {dict(Counter(got.values()))}, ran twice {len(twice)}")

    with running(server, command, proxy, tools) as (backend, port, relay):
        until = time.monotonic() + SECONDS

        def client(number):
            chance, wanted, faults, sent = random.Random(number), {}, [], Counter()
            turn = 0
            while time.monotonic() < until:
                turn += 1
                target, kind = f"/c-{number}-{turn}", chance.random()
                if kind < .1:
                    leave(port, chance.choice(attacks), read=1)
                    sent["hidden"] += 1
                elif kind < .15:
                    data = request("POST", "/cut", chance.randbytes(20000), chance.random() < .5)
                    leave(port, data[:chance.randrange(1, len(data))])
                    sent["cut"] += 1
                elif kind < .2:
                    leave(port, request("GET", "/large"), read=1000)
                    sent["left"] += 1
                else:
                    method = chance.choice(("GET", "POST"))
                    content = chance.randbytes(chance.randrange(20000)) if method == "POST" else b""
                    line = expected(method, target, content)
                    status, body = attempt(port, request(method, target, content, chance.random() < .5), method)
                    wanted[target] = line
                    sent["ordinary"] += 1
                    if (status, body.decode()) != (200, line):
                        faults.append(f"{line}: {status} {body[:60]}")
            return wanted, faults, sent

        attacks = list(ATTACKS.values())
        with ThreadPoolExecutor(CLIENTS) as pool:
            parts = list(pool.map(client, range(CLIENTS)))
        time.sleep(.3)
        log = entries(backend)
        wanted = {target: line for part in parts for target, line in part[0].items()}
        faults = [fault for part in parts for fault in part[1]]
        sent = sum((part[2] for part in parts), Counter())
        ran = Counter(line for line in log if line.split()[1].startswith("/c-"))
        wrong = [target for target, line in wanted.items() if ran[line + " proxied"] != 1]
        bad = [line for line in log if line.endswith(" own") or "/cut" in line]
        split = sum("/hidden" in line and line.endswith(" proxied") for line in log)
        row("16 clients at once", faults or wrong or bad or relay.connections >= sent["ordinary"],
            f"{sent['ordinary']} ordinary, {sent['hidden']} hidden, {sent['cut']} cut uploads, {sent['left']} abandoned replies on "
            f"{relay.connections} connections, failed {len(faults)} {faults[:2] or ''}, not run once {len(wrong)}, wrongly run {len(bad)} {bad[:2] or ''}, split by the proxy {split}")
    return rows


def run_all(commands, tools, proxies=PROXIES, together=4, only_endings=False):
    with ThreadPoolExecutor(together) as pool:
        jobs = [pool.submit(cases, server, command, proxy, tools, only_endings) for server, command in commands.items() for proxy in proxies]
        return [row for job in jobs for row in job.result()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nginx", default=shutil.which("nginx"))
    parser.add_argument("--csv", default="interrupted.csv")
    parser.add_argument("--ours", action="store_true", help="only the proxies of this repository")
    args = parser.parse_args()
    proxies = tuple(OURS) if args.ours else PROXIES + tuple(OURS)
    with tempfile.TemporaryDirectory() as tmp:
        rows = run_all(SERVERS, prepare(args.nginx, Path(tmp), proxies), proxies)
    with open(args.csv, "w", newline="") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(*row.values(), sep=" | ")
    sys.exit(any(row["result"] == "BROKEN" for row in rows))
