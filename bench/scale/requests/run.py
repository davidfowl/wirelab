"""Measure requests on the existing HTTP/1.1 store applications."""
import argparse
import json
from pathlib import Path
import select
import subprocess
import tempfile
import time

from bench.library import process_clock
from bench.scale.active.run import ENGINES, plan, resident
from bench.scale.idle.run import launch

HERE = Path(__file__).parent
UPLOADS = {"64KiB": (64 << 10, 32), "1MiB": (1 << 20, 10), "16MiB": (16 << 20, 3)}
CASES = {name: (name, 0, 80) for name in ("short", "fields", "churn")}
CASES.update({f"{mode}-{label}": (mode, size, count)
              for label, (size, count) in UPLOADS.items() for mode in ("fixed", "chunked")})


def line(client, timeout):
    if not select.select([client.stdout], [], [], timeout)[0]:
        return ""
    return client.stdout.readline()


def capture(row, client_path, port, pids):
    mode, size, count = CASES[row["case"]]
    command = [client_path, str(port), mode, str(size), str(count)]
    clocks = [process_clock(pid) for pid in pids]
    row["before_kib"] = resident(pids)
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
        try:
            if line(client, 60) != "ready\n":
                return "warmup failed"
            row["warm_kib"] = resident(pids)
            samples = []
            deadline = time.monotonic() + 90
            before = sum(clock() for clock in clocks)
            client.stdin.write("go\n")
            client.stdin.flush()
            while not select.select([client.stdout], [], [], .010)[0]:
                if time.monotonic() > deadline:
                    return "timeout"
                samples.append(resident(pids))
            if client.stdout.readline() != "done\n":
                return "operation failed"
            spent = sum(clock() for clock in clocks) - before
            end = resident(pids)
            data = json.loads(client.stdout.readline())
            client.stdin.close()
            if client.wait(timeout=10) or len(data["samples"]) != count:
                return "incomplete"
            row.update(cpu_ns=spent, end_kib=end, sampled_kib=samples, **data)
            return "ok"
        finally:
            if client.poll() is None:
                client.kill()
                client.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--go-origin", type=Path, required=True)
    parser.add_argument("--nginx", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--start", type=int, default=1, help="first round to run, inclusive")
    parser.add_argument("--case", choices=CASES, action="append")
    parser.add_argument("--server", choices=ENGINES, action="append")
    args = parser.parse_args()
    if not __debug__ or not 1 <= args.start <= args.rounds:
        parser.error("requires assertions and valid round range")
    with tempfile.TemporaryDirectory() as folder:
        client = Path(folder) / "client"
        subprocess.run(["go", "build", "-o", client, HERE/"main.go", HERE/"wire.go"], check=True)
        for n, case, name in plan(args.rounds, args.server or ENGINES, args.case or CASES):
            if n < args.start:
                continue
            row = dict(round=n, case=case, server=name)
            with launch(name, 4, args.go_origin, args.nginx, upload_limit=16 << 20) as (port, pids):
                row["status"] = capture(row, client, port, pids)
            print(json.dumps(row, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
