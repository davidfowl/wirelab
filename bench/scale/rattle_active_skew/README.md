# Does a balanced listener keep working when the busy clients cluster?

The #370 store shares eight request workers among independent
watchers. A worker can only serve its room. With 1,000 warmed
connections keep the same 100 active through twenty waves, then
require a checked reply from every original connection. Compare
a single busy room with a spread of active peers across all rooms.
Expect fewer rooms to help when work clusters by giving a busy room
more workers. Test two, four and eight rooms with the same native
build, workload, eight workers and 1,024 places with 1,000 occupied.

Check membership before and after timed work. Report dispatch delay,
exchange time, process CPU and memory. Include the pinned stock and
Hyper stores. Keep every failure. This is a scheduling experiment
on the existing non-shipping build. It changes no server code.

The four-launch pilot is a setup check. It verified 8,000 timed
replies and rechecked all sockets. The Go driver's first comment
described the original benchmark. In this version only the selected
100 peers run a goroutine each during timed work. The main experiment
corrects that comment and keeps the same measurement logic.

## How we choose the busy clients

[The driver patch](driver.patch) applies to eaba1e51's
[active client](../active/main.go). Keep the check on each status
line, framing, payload and absence of announced close. After the
warmup the driver reports its 1,000 loopback source ports in index
order. The parent returns 100 distinct indices. The selected peers
run the same twenty waves as before, then all 1,000 exchange another
request. Reusing the original client objects checks even the 900
that did no timed work. There are no redials or retries.

[rooms.py](rooms.py) joins the server's own accepted loopback
socket inodes with Linux epoll target descriptors under its procfs
directory. A watch is identified by the listener token. The room
IDs are ranks of the live epoll descriptors. This requires readable
Linux fdinfo with the token layout used by #370 and IPv4 loopback
entries. Wait up to two seconds for a complete registration map.
Take a fresh snapshot afterwards and require the same index map.
One-shot interests can remain registered while a worker runs.
The samples do not prove continuous ownership, the number of
sleeping workers, or which worker handled each request.

[load.py](load.py) walks client indices using (317 × i + 73) modulo
1,000. In a concentrated run take the first 100 in the most populated
room. Break ties by room ID. In a spread run take an equal number
from each room with a difference of at most one. Eight rooms receive
13 each in the first four and 12 each in the rest. Stock has one
pool. Hyper has its own scheduler. For these references take the
first 100 stride indices. No Rattle ownership policy is attributed
to Hyper. The stride and workload are identical. Client ages and
individual active indices can differ across fresh processes.

[Partition.lean](Partition.lean) proves there are enough peers even
in the least occupied room given complete membership, equal slot
limits and 1,000 peers. Seven other rooms of 128 can hold at most
896 peers. At least 104 remain. It also checks the stride has no
repeats and the worker and slot sums stay fixed.

The same native adapter is used for every two-, four- and eight-room
launch. It runs four, two or one request workers per room respectively.
Keep the shared map and decoded budget, with 128 MiB aggregate pending
reply budget divided evenly. Each room adds a keeper. In #370 the
additional waiting and drain limits were 16 each **per room**. Those
aggregate staging allowances differ with room count. This test never
sends more than 1,000 connections and leaves 24 ordinary places spare.
It does not compare admission at saturation.

## Reproduce

Use the verified [#370 stock and guarded Rattle builds](../rattle_claim_expiry/)
and [pinned Hyper](../hyper/). The src/rattle trees in cf5c3db3 and
eaba1e51 both resolve to f5c4f60516c7589ed292d51d5754456cc0409ba3.
Verify the native publications against their verdicts. Use Go 1.27.5.
Build the client in a new directory. For the earlier pilot only, the
driver source and digest are at f5dc3ebb. Pilot samples are excluded
from the comparisons.

```bash
b=bench/scale/rattle_active_skew
m=bench.scale.rattle_active_skew
dir=$(mktemp -d)
git show eaba1e51:bench/scale/active/main.go > "$dir/main.go"
patch --fuzz=0 -p1 -d "$dir" < "$b/driver.patch"
(cd "$dir" && go build -trimpath -o active main.go)
python -B -m unittest "$m.test_skew" bench.scale.active.test_active
lean -DwarningAsError=true "$b/Partition.lean"
python -B -m "$m.trial" "$b/pilot.jsonl" --pilot
```

For new captures use fresh paths, an isolated Linux loopback and
the same binaries. This host denied network namespaces. We used
ephemeral ports and coordinated all timing and builds through a
shared lock.

```bash
export GOMAXPROCS=4 TOKIO_WORKER_THREADS=4
taskset -c 0-3 python -B -m "$m.trial" first.jsonl --capture "$BIN" "$dir/active" "$HYPER"
taskset -c 0-3 python -B -m "$m.trial" second.jsonl --reverse --capture "$BIN" "$dir/active" "$HYPER"
python -B -m "$m.report" first.jsonl second.jsonl
```

## A fixed partition can strand workers

In all 16 paired rounds four rooms were faster with the busy clients
spread out. Concentrating those clients on one room left just two
eligible workers. The median paired ratio for single over spread
was 0.738× for throughput, 1.744× for p99 exchange time and 1.004×
for server CPU per reply. Aggregate socket counts alone missed this.

Fewer rooms helped with concentration. Two rooms over eight won
12/16 at 1.240× the rate, but used 1.070× the CPU per reply. The
dispatch p99 ratio was 1.571× and the exchange p99 ratio was 0.912×.
Two rooms with concentrated work still won only 4/16 against Hyper
at 0.779× the rate. Four spread over Hyper split the wins 8/16 at
1.030× the rate and 1.090× the CPU per reply. The spread comparisons
against the references are exploratory. These short runs give no
stable lead. Sharing workers across rooms deserves a separate test
before choosing a default room count.

Each cell shows the median of eight launches in [forward](forward.jsonl)
and [reverse](reverse.jsonl) order, respectively. The rates above
use ratios within each round, then the median across both orders.
The independent reverse used the harness from a fresh b0b74c2c
archive with the same pinned client and server binaries. Together the runs checked
256,000 timed replies and 128,000 subsequent reuses across 128
launches. The pilot is separate.

| Layout | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Two single | 81,077 / 88,126 | 12.93 / 10.87 | 1.99 / 1.31 | 1.91 / 1.56 | 2,162 / 2,160 |
| Two spread | 81,466 / 106,325 | 13.57 / 10.65 | 1.41 / 0.97 | 1.88 / 1.35 | 2,160 / 2,160 |
| Four single | 78,847 / 79,603 | 12.02 / 9.91 | 1.26 / 1.47 | 2.01 / 2.66 | 2,284 / 2,280 |
| Four spread | 118,112 / 116,959 | 11.57 / 11.16 | 1.32 / 1.03 | 1.24 / 1.54 | 2,280 / 2,280 |
| Eight single | 66,920 / 75,239 | 12.20 / 10.93 | 1.51 / 0.88 | 2.67 / 1.81 | 2,472 / 2,472 |
| Eight spread | 76,227 / 112,671 | 13.76 / 12.03 | 1.36 / 1.24 | 2.23 / 1.22 | 2,476 / 2,472 |
| Stock Rattle | 73,184 / 91,726 | 14.52 / 12.28 | 1.46 / 1.20 | 2.60 / 1.53 | 2,038 / 2,034 |
| Hyper | 99,227 / 116,948 | 11.37 / 9.66 | 1.70 / 1.27 | 1.89 / 1.51 | 11,944 / 11,965 |

Dispatch runs from wave release to write start. Exchange runs from
write start through reply validation and includes client scheduling
and loopback. CPU is server process time. PSS is a sample after
timing with all connections still open. The client and server shared
four CPUs. We did not count wakeups or measure sustained traffic.

Replay the checked-in summaries with the following command.

```bash
python -B -m "$m.report" "$b/forward.jsonl" "$b/reverse.jsonl"
```

[Tests](test_skew.py) change the selected peers, endpoint map,
worker count, reply and reuse counts and round order. The replay
rejects those changes. A matching snapshot cannot detect a temporary
move between samples. The stored summaries cannot recover individual
wire timings. No admission, handoff or shutdown rule changes here.
