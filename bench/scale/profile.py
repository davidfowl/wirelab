"""Show where a server spends its CPU, for processors we do not own.

    [SIZE=BYTES] [CASE=browser] python3 -B -m bench.scale.profile NAME COMMAND PORT [ARGUMENT ...]

Stores 1 MiB or SIZE bytes, reads them over four connections, and prints user and system time,
page faults, how the kernel holds the content, and a profile if perf is there.
CASE=browser adds a browser's header lines to each request.
Compare two builds on one machine only.
"""
import http.client
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter

from bench.scale.run import HEADERS

LINES = dict(line.split(": ", 1) for line in HEADERS.get(os.environ.get("CASE"), "").splitlines())
SIZE = int(os.environ.get("SIZE", 1 << 20))
CONNECTIONS, REPLIES = 4, 1500 if SIZE > 1 << 16 else 25000


def spent(pid):
    fields = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
    tick = os.sysconf("SC_CLK_TCK")
    return int(fields[11]) / tick, int(fields[12]) / tick, int(fields[7])


def read(port):
    peer = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    room = bytearray(1 << 18)
    for _ in range(REPLIES):
        peer.request("GET", "/x", headers=LINES)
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


def own_code(data, binary):
    """Print where the time in the server's own code goes, by function and by instruction."""
    script = subprocess.run(["perf", "script", "-G", "-F", "ip,sym,symoff,dso", "-i", data],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
    # 55d0c3a41234 crate::function+0x1c (/path/to/binary)
    samples = [line.split(None, 1)[1].rsplit(" (", 1) for line in script.splitlines() if line.strip()]
    own = [place for place, file in samples if os.path.basename(file.rstrip(")")) == os.path.basename(binary)]
    print(f"{len(own)} of {len(samples)} samples in {os.path.basename(binary)}")
    for title, counted in (("functions", Counter(place.rsplit("+", 1)[0] for place in own)), ("instructions", Counter(own))):
        print(f"-- {title}, % of all samples")
        for place, count in counted.most_common(40):
            print(f"{100 * count / len(samples):6.2f}  {place}")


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
        if os.geteuid() == 0 and SIZE >= 64:  # a shorter one turns up by chance
            place(server.pid, body)
        load(port)
        before = spent(server.pid)
        load(port)
        user, system, faults = (b - a for a, b in zip(before, spent(server.pid)))
        count = REPLIES * CONNECTIONS / 1e6
        print(f"user {user / count:.1f} us, system {system / count:.1f} us, {faults / count / 1e6:.2f} faults for each reply")
        if shutil.which("perf"):
            data = f"/tmp/{name}.perf"
            record = subprocess.Popen(["perf", "record", "-q", "-e", "cpu-clock", "-g", "-o", data, "-p", str(server.pid)])
            time.sleep(1)
            load(port)
            record.send_signal(2)
            record.wait()
            subprocess.run(["perf", "report", "--stdio", "--no-children", "-g", "caller,0.5,callee,function,percent",
                            "--percent-limit", "3", "-i", data], stderr=subprocess.DEVNULL)
            own_code(data, command[0])
    finally:
        server.kill()
        server.wait()


if __name__ == "__main__":
    main()
