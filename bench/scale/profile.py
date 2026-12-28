"""Show where a server spends its CPU on large replies, for processors we do not own.

    python3 -B -m bench.scale.profile NAME COMMAND PORT [ARGUMENT ...]

Stores 1 MiB, reads it over four connections, and prints user and system time,
page faults, how the kernel holds the content, and a profile if perf is there.
Compare two builds on one machine only.
"""
import http.client
import os
import shutil
import subprocess
import sys
import threading
import time

SIZE, CONNECTIONS, REPLIES = 1 << 20, 4, 1500


def spent(pid):
    fields = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
    tick = os.sysconf("SC_CLK_TCK")
    return int(fields[11]) / tick, int(fields[12]) / tick, int(fields[7])


def read(port):
    peer = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    room = bytearray(1 << 18)
    for _ in range(REPLIES):
        peer.request("GET", "/x")
        reply = peer.getresponse()
        while reply.readinto(room):
            pass


def load(port):
    threads = [threading.Thread(target=read, args=(port,)) for _ in range(CONNECTIONS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def place(pid, body):
    """Print the memory area that holds the content."""
    areas = open(f"/proc/{pid}/smaps").read().split("VmFlags:")
    with open(f"/proc/{pid}/mem", "rb", 0) as memory:
        for area in areas:
            lines = area.strip().split("\n")
            line = next((line for line in lines if " rw-p " in line), "")
            if not line or "[v" in line:
                continue
            low, high = (int(end, 16) for end in line.split()[0].split("-"))
            memory.seek(low)
            at = memory.read(high - low).find(body)
            if at >= 0:
                print(f"content at {low + at:#x} in {line}")
                print("  ", *(line for line in lines if line.startswith(("Rss", "AnonHuge", "KernelPage"))))


def main():
    sys.stdout.reconfigure(line_buffering=True)  # perf prints to the same place
    name, *command = sys.argv[1:]
    port, body = int(command[1]), os.urandom(SIZE)
    server = subprocess.Popen(command, stdout=subprocess.DEVNULL)
    try:
        time.sleep(2)
        peer = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        peer.request("PUT", "/x", body)
        peer.getresponse().read()
        peer.close()
        print(f"== {name}")
        if os.geteuid() == 0:
            place(server.pid, body)
        load(port)
        before = spent(server.pid)
        load(port)
        user, system, faults = (b - a for a, b in zip(before, spent(server.pid)))
        count = REPLIES * CONNECTIONS / 1e6
        print(f"user {user / count:.0f} us, system {system / count:.0f} us, {faults / count / 1e6:.2f} faults for each reply")
        if shutil.which("perf"):
            data = f"/tmp/{name}.perf"
            record = subprocess.Popen(["perf", "record", "-q", "-e", "cpu-clock", "-g", "-o", data, "-p", str(server.pid)])
            time.sleep(1)
            load(port)
            record.send_signal(2)
            record.wait()
            subprocess.run(["perf", "report", "--stdio", "--no-children", "-g", "caller,0.5,callee,function,percent",
                            "--percent-limit", "3", "-i", data], stderr=subprocess.DEVNULL)
    finally:
        server.kill()
        server.wait()


if __name__ == "__main__":
    main()
