"""The point at which both builders of #332 stop. Prints the first failure of
each part, and adds one line to a log so that failed runs can be counted.

    python gate.py KIT LOG -- ./server"""
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

QUIET = 1000


def profile(kit, name, command):
    done = subprocess.run([sys.executable, "-B", kit / "run.py", name, "--", *command], capture_output=True, text=True, timeout=300)
    rules = {c["id"]: c["rule"] for c in json.loads((kit / "cases.json").read_text())["cases"]}
    for line in done.stdout.splitlines():
        row = json.loads(line)
        if not row["passed"]:
            return f"{row['id']}: {row['error']}\n    rule: {rules[row['id']]}"
    return None if done.returncode == 0 else f"{name}: {done.stderr.strip()[-300:] or 'the server did not start'}"


def get(port, budget):
    with socket.create_connection(("127.0.0.1", port), budget) as peer:
        peer.settimeout(budget)
        peer.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        data = b""
        while piece := peer.recv(4096):
            data += piece
        return data.endswith(b"\r\n\r\nHello World!")


def quiet(command):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = subprocess.Popen([*command, str(port)], stdin=subprocess.DEVNULL)
    peers = []
    try:
        until = time.monotonic() + 20
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                if time.monotonic() > until or server.poll() is not None:
                    return "quiet: the server did not start"
                time.sleep(.05)
        for _ in range(QUIET):
            peer = socket.create_connection(("127.0.0.1", port), 5)
            peer.settimeout(5)
            peer.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
            data = b""
            while not data.endswith(b"Hello World!"):
                piece = peer.recv(4096)
                if not piece:
                    return f"quiet: connection {len(peers) + 1} was closed without its reply"
                data += piece
            peers.append(peer)
        for _ in range(3):
            if not get(port, 2):
                return f"quiet: no reply to a new client beside {QUIET} quiet ones"
        for i in (0, QUIET // 2, QUIET - 1):
            peers[i].sendall(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            if not peers[i].recv(4096).startswith(b"HTTP/1.1 200"):
                return "quiet: a quiet connection lost its next request"
        return None
    except OSError as error:
        return f"quiet: {type(error).__name__} after {len(peers)} quiet connections"
    finally:
        for peer in peers:
            peer.close()
        server.kill()
        server.wait()


def main():
    kit, log, command = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[4:]
    parts = {"server": lambda: profile(kit, "server", command), "storage": lambda: profile(kit, "storage", command),
             "quiet": lambda: quiet(command)}
    failed = {}
    for name, run in parts.items():
        problem = run()
        print(f"{name}: {'ok' if problem is None else 'FAIL ' + problem}")
        if problem:
            failed[name] = problem
    with log.open("a") as out:
        out.write(json.dumps(dict(at=round(time.time(), 1), failed=failed)) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
