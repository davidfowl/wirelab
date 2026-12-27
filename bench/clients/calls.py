"""Count system calls per request after a warmup, with strace. usage: calls.py [CLIENT ...]"""
import os
import re
import subprocess
import sys
import tempfile
import time

import run

WARM, COUNT = 5000, 2000


def calls(name, case, port, inline):
    env = dict(os.environ, **({"DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS": "1"} if inline else {}))
    with tempfile.NamedTemporaryFile("r") as report, subprocess.Popen(
            [*run.CLIENTS[name], port, case, str(WARM), str(COUNT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env) as client:
        try:
            assert client.stdout.readline() == "ready\n", "the warmup failed"
            trace = subprocess.Popen(["strace", "-f", "-c", "-o", report.name, "-p", str(client.pid)], stderr=subprocess.DEVNULL)
            time.sleep(0.7)  # strace attaches to every thread first
            client.stdin.write("\n")
            client.stdin.flush()
            assert client.stdout.readline() == "done\n", "a request failed"
            trace.send_signal(2)
            trace.wait(10)
        finally:
            client.kill()
        rows = [line.split() for line in report if re.match(r"\s*[\d.]+\s", line)]
    return {row[-1]: int(row[3]) / COUNT for row in rows if row[-1] != "total"}


if __name__ == "__main__":
    with run.start([str(run.HERE / "origin/origin")], run.CORES[2:4]) as origin:
        try:
            port = origin.stdout.readline().strip()
            for case in ("small", "post", "large"):
                for name in sys.argv[1:] or run.CLIENTS:
                    for inline in (False, True) if name in run.MANAGED else (False,):
                        found = sorted(calls(name, case, port, inline).items(), key=lambda item: -item[1])
                        print(case, name + (", inline" if inline else "") + ":", " ".join(f"{k} {v:.2f}" for k, v in found if v >= 0.05), flush=True)
        finally:
            origin.kill()
