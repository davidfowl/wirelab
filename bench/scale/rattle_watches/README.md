# Can one TCP listener feed several independent Rattle watches?

For [#368](https://github.com/davidfowl/wirelab/issues/368) keep a
single kernel accept queue, server, handler map and decoded body limit.
Each call to Server::serve creates a separate room with its own epoll
set. Divide eight workers, 512 or 1,024 open connections and the 128 MiB
unsent reply ceiling exactly among rooms. RFC 9112 §9.3.2 requires
pipelined responses to stay ordered on each connection. Each socket
must stay in its original room. The local admission rule prefers
retiring the oldest eligible idle client when the listener is full.

Test warmed three-byte GETs over the same 100 and 1,000 connections
using all twenty waves. Require every reply on its original connection.
Separate client dispatch, exchange and total latency. Report CPU per
reply and process PSS as well as checked replies per second. Compare
one, two, four and eight watches with the original native adapter
and pinned Hyper. Recheck admission separately with full rooms.
Keep failures even when a rate improves.

## A full room is not a full listener

The [direct adapter](store.patch) had a shared Server and one queue.
Yet in [its first twelve launches](first.jsonl) all three multi-room
arms failed their first wave with 1,000 clients. At 100 clients eight
rooms also lost a socket. Only 344 peer registrations remained across
the four epoll sets after one 1,000-client warmup. A worker can be
serving a socket outside the set, so this is a sample of registrations,
not a census of open sockets. We interrupted the next warmup and kept
the entire first block. The driver reported EOF on all four failures.

[Room::admit](../../../src/rattle/src/room.rs#L760) can take a waiting
client when its room is full. It holds that client for local handover
while another room still has space. The [sibling trial](sibling.patch)
shares a count of vacant slots across rooms. A full room leaves the
peer in the common queue while there is a vacancy. It asks its keeper
to rearm the one-shot listener after 1 ms. The same condition blocks
a voluntary handover. Enter charges after the local slot is occupied,
leave refunds before freeing the slot. A handover directly transferring
the slot leaves the count unchanged. This is a snapshot. Arrival and
departure can race the later accept.

[Lean](Slots.lean) checks the partition arithmetic. [TLC](Spare.tla)
checks seven states for the two-room sample with one changing sibling
slot. Removing the global check allows displacement with a free sibling.
This excludes neither later changes nor waiting behind a stalled room.
The model assumes successful startup of every room and no teardown.

### First six rotating rounds

All 792,000 timed replies in [guarded.jsonl](guarded.jsonl) passed.
The original store is stock. The patched store with one room controls
for the extra accounting. Each number is a median across launches.

| 1,000 clients | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Stock | 74,265 | 12.35 | 13.26 | 16.80 | 2,012 |
| One | 69,826 | 13.61 | 10.24 | 14.31 | 2,018 |
| Two | 104,720 | 11.24 | 8.34 | 9.90 | 2,072 |
| Four | 117,775 | 11.01 | 9.57 | 10.36 | 2,184 |
| Eight | 119,376 | 11.54 | 10.15 | 10.78 | 2,358 |
| Hyper | 141,000 | 9.88 | 13.46 | 14.91 | 14,462 |

At 100 clients two rooms led Rattle with 120,506 GET/s against
103,047 stock and 142,100 Hyper. Each room adds a keeper. Eight rooms
leave one worker apiece. Four had lower CPU cost than eight at 1,000
clients and two cost less memory than four. The store mutex remains
shared across all callers. Client dispatch ends at write start and
exchange ends after verifying the body. The percentiles cannot be
added. PSS excludes kernel memory. No allocation rates are inferred.

[At capacity](full.jsonl) all 15 cases verified 512 surviving or new
connections. With one arrival, four rooms closed client 1 even though
client 0 had a 20 ms lead. Eight arrivals took 1,210 ms stock and
1,207 ms on one patched room, missing the one-second limit. Two, four
and eight rooms took 602, 301 and 151 ms and all chose the wrong set
of incumbents. Keep #368 open. No shipping changes.

## Reproduce

Use the [pinned scale tools](../README.md#replay-the-scale-comparisons)
and three separate archives of 441d535b with Rattle 3237c149. Leave
stock unchanged, apply store.patch to watches, and apply store.patch
then sibling.patch to sibling. In each archive build from src/rattle
with `bazel build --lockfile_mode=error :store`. Compare bazel-bin/store
with store.verdict and copy both under the arm name in BIN. These
captures reused the audited Bazel action graph (SHA-256 beginning
a89a22ce), unchanged component inputs and the pinned compiler. Fresh
native actions checked the library through typing, then the adapter
through theorem, verdict and publication. All publications matched.
The [driver](../active/main.go) used Go 1.27.5 and the [Hyper store](../hyper/)
used Hyper 1.13.1, Tokio 1.55.0 and rustc 1.99.0-nightly d453bdd8f
with the release lockfile. Binary digests are in trial.py.

From the repository root with TLC_JAR set, run the offline checks.
Direct and full return 1 for the retained misses.

```bash
source env.sh
m=bench.scale.rattle_watches
b=bench/scale/rattle_watches
python -B -m unittest "$m.test_trial" bench.scale.active.test_active
lean -DwarningAsError=true "$b/Slots.lean"
python -B -m "$m.model"
python -B -m "$m.trial" "$b/first.jsonl" --direct
python -B -m "$m.trial" "$b/guarded.jsonl"
python -B -m "$m.full" "$b/full.jsonl"
```

For live checks use a fresh destination, set GOMAXPROCS and
TOKIO_WORKER_THREADS to 4, and add `--capture "$BIN" "$ACTIVE" "$HYPER"`
to trial or `--capture "$BIN"` to full. Use CPUs 0–3 and 0–1 respectively
with taskset and tools/netns.py. This shared Linux host denied
namespaces, so captures used ephemeral ports and a host timing lock.
The pins require identical binaries. Keep measurements from other
builds separate. This is a short burst comparison only.

### Independent reverse

admission_model repeated all 72 launches with the same verified
binaries and independently recounted 792,000 checked replies. Replay
[reverse.jsonl](reverse.jsonl) with `--reverse`. At 1,000 clients eight
rooms reached 127,551 GET/s vs 75,521 stock and 104,325 Hyper. Eight
beat stock six times and Hyper four times out of six pairs. At 100
clients Hyper reached 133,945 vs eight's 110,351. The direction
against Hyper changed with order and the peer rate moved substantially.
Keep both runs and the failed full-listener gate.
