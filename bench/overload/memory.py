"""With eight grants outstanding, cross the memory trigger using the listener's own RSS."""
import argparse
import json
from pathlib import Path
from select import select
import socket
import subprocess
from time import monotonic_ns, sleep

from conformance.run import equal, reply
from . import run, sample, vacancy
from .load import SECOND

# An intentionally tiny trigger isolates the memory branch on already-resident
# servers. This is neither a cgroup cap nor an attempt to exhaust memory.
MEMORY = 1 << 20
CPU = 4000


def trial(name, mode):
    artifacts = run.identity(name)
    record = dict(server=name, mode=mode, artifacts=artifacts, millicores=CPU, memory_bytes=MEMORY)
    with subprocess.Popen([*run.PROGRAMS[name], mode], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, bufsize=0) as proc:
        def expect(line):
            if not select([proc.stdout], [], [], 5)[0] or proc.stdout.readline() != line:
                raise ValueError("control acknowledgment failed")

        def publish():
            start = sample.read(proc.pid)
            sleep(run.INTERVAL / SECOND)
            end = sample.read(proc.pid)
            pair = sample.normalize(start, end, CPU, MEMORY, run.LIFETIME)
            if pair is None or pair[0] >= 600 or pair[1] != 1000:
                raise ValueError("could not isolate memory pressure")
            record.update(start=start, end=end, pressure=pair)
            line = b"pair %d %d\n" % pair
            proc.stdin.write(line)
            expect(line)
            return 503 if mode == "adaptive" else 200

        try:
            expect(b"ready\n")
            record["queue"] = vacancy.measure(run.PORT, after_grants=publish)
            record["all_finished_us"] = (monotonic_ns() - record["end"].time_ns) // 1000
            if record["all_finished_us"] >= run.LIFETIME // 1000:
                raise ValueError("sample may have expired during handover")
            record["waiter_status"] = 503 if mode == "adaptive" else 200
            sleep(run.LIFETIME / SECOND)
            with socket.create_connection(("127.0.0.1", run.PORT), 2) as peer, peer.makefile("rb") as reader:
                peer.sendall(vacancy.GET)
                peer.shutdown(socket.SHUT_WR)
                reply(reader, {"status": 200, "length": 2}, b"ok")
                equal(reader.read(1), b"", "post-expiry EOF")
            record["after_expiry"] = 200
            proc.stdin.close()
            if proc.wait(timeout=5) or proc.stdout.read() or run.identity(name) != artifacts:
                raise ValueError("bad shutdown or changed binary")
        finally:
            if proc.poll() is None:
                proc.kill()
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--servers", choices=run.PROGRAMS, nargs="+", default=run.DEFAULT_SERVERS)
    args = parser.parse_args()
    with args.output.open("x") as out:
        for order in (("fixed", "adaptive"), ("adaptive", "fixed")):
            for host in args.servers:
                for arm in order:
                    result = trial(host, arm)
                    out.write(json.dumps(result) + "\n")
                    out.flush()
                    print(host, arm, result["pressure"], result["waiter_status"], result["queue"]["service_upper_us"])
