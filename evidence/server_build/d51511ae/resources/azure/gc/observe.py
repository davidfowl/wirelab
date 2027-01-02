"""Local diagnostic only. Run in a fresh directory with the verified binaries and observer."""
from pathlib import Path
import importlib
import json
import os
import resource
import asyncio
import time
import select

from bench.soak.origin import admission, proxied, CONNECTIONS, WORKERS
from bench.soak import run, paced

check = importlib.import_module("evidence.server_build.97696b55.resources.check")
d = Path(__file__).parent
run.SERVERS["C#"] = ["dotnet", str(d / "Probe.dll")]
os.environ.update(DOTNET_PROCESSOR_COUNT="4", DOTNET_GCHeapHardLimit=hex(run.HEAP_LIMIT),
                  DOTNET_STARTUP_HOOKS=str(d / "Observer.dll"), OBS_DIR=str(d))
resource.setrlimit(resource.RLIMIT_NOFILE, (512, 512))
for name in ("commands", "samples"):
    os.mkfifo(d / name, 0o600)
cmd = os.open(d / "commands", os.O_RDWR)
out = os.open(d / "samples", os.O_RDWR)
record = {"outcomes": {}, "waves": []}
with admission.origin_server("C#", WORKERS, run.BUDGET, connections=CONNECTIONS,
                             totals=record["outcomes"]) as (origin, pid):
    with proxied.recorded_edge(d / "nginx", origin, record) as (port, _, _):
        with (d / "data.csv").open("x") as f:
            print("point,cpus,gen2,total,committed,heap,frag,loh,loh_frag,pool,rented,returned,"
                  "allocated,gc_index,rss_kib,anon_kib,private_dirty_kib", file=f, flush=True)

            def sample(name):
                os.write(cmd, (name + "\n").encode())
                if not select.select([out], [], [], 5)[0]:
                    raise TimeoutError("No GC readings")
                line = os.read(out, 4096).decode().strip()
                assert line.split(",")[0] == name and len(line.split(",")) == 14, line
                smaps = dict((k, int(v.split()[0]))
                             for l in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines()[1:]
                             for k, v in [l.split(":")])
                print(line, smaps["Rss"], smaps["Anonymous"], smaps["Private_Dirty"],
                      file=f, flush=True, sep=",")
                print(name, line.split(",")[3:10], smaps["Rss"], flush=True)

            start = time.monotonic()
            for i in range(20):
                row = dict(samples=[], queries=0, finished=0, refusal=[])
                asyncio.run(asyncio.wait_for(check.wave(pid, origin, port, row, offset=i * 2),
                                             paced.EXCHANGE_TIMEOUT))
                record["waves"].append(row)
                assert row["finished"] == 8 and row["refusal"] == [503] and row["samples"][-1]["free"] == run.BUDGET
                sample(f"end{i+1}")
                time.sleep(max(0, start + (i+1)*30 - time.monotonic()))
                sample(f"quiet{i+1}")

            sample("collect")
            time.sleep(2)
            sample("after")
(d / "waves.json").write_text(json.dumps(record))
print(record["outcomes"], record["log_rows"])
