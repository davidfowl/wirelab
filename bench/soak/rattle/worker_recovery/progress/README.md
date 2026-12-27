# Where does a small GET wait during uploads?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Earlier worker reservation experiment](../keep_one/) ·
[Capture](capture.py) · [Replay](replay.py) · [Lean](Timeline.lean)

The [original comparison](../keep_one/) reported a higher worst-period
p99 with the guard that reserves a worker during idle cleanup. The
driver starts its GET clock **after** the task gets a turn. Six large
uploads share its event loop. A GET can already have waited longer than
its entire measured latency before its first write.

## Follow one request

Take the slowest GET from the [first ordinary chunked start](runs/1-ordinary/).
The marker `/echo?6-2` identifies period 2, wave 0, lane 2, all zero based.
The [client](runs/1-ordinary/chunks-client.csv) and
[server](runs/1-ordinary/chunks-server.txt) use the same Linux
CLOCK_MONOTONIC clock. Times are rounded only for display.

| From | To | Time (ms) | Included in the original GET clock |
|---|---|---:|---|
| Task created for scheduling | Client starts write | 111.2948 | No |
| Client starts write | Server dispatches handler | 2.2585 | Yes |
| Dispatch | Server enters response send | 0.0090 | Yes |
| Send entry | Client finishes reading response head | 5.6608 | Yes |
| Header read | Echo verified | 0.0111 | Yes |

The original clock recorded **7.9394 ms**. Including the time waiting
to start gives **119.2342 ms**. The first timed interval includes the
client write, loopback delivery, server scheduling and parsing. The
third includes sending, delivery, client scheduling and reading. Neither
isolates time in the kernel or a particular thread.

The worker can dispatch before the client's write returns. The client
can verify the reply before the worker timestamps a successful send.
Both orders occurred. Adding those two return intervals would count time
twice. [Lean](Timeline.lean) proves the sum for any ordered timestamps
accepted by the timing rule. It constructs two executions with identical
client observations and arbitrarily different time to dispatch. It does
not prove the timestamp locations, native code or scheduler.

## What happens if the GETs write first?

In the [original order](runs/) the driver creates six tasks that write
large bodies, then twenty steady GET tasks. In the [control](yielded/)
each of the six body writers yields one turn. The driver requires all
twenty GET writes to return before it resumes those uploads. Both use
the same [native diagnostic binary](sha256).

**All 2,880 GETs in the control spent more than half of their timed
interval after the server recorded a successful send and before the
client finished reading the response head.** Sending first shifted a
large wait inside the reported GET latency. We cannot infer an equivalent
change in server processing time from that latency.

| Driver order | Pool | Before write | Write to dispatch | Dispatch to send | After send return to header | Timed GET | Scheduled to verified |
|---|---|---:|---:|---:|---:|---:|---:|
| Uploads first | Ordinary | 31.291 | 0.726 | 0.0014 | 0.649 | 1.980 | 33.006 |
| Uploads first | Guard | 35.998 | 0.869 | 0.0014 | 1.053 | 2.989 | 38.929 |
| GETs first | Ordinary | 0.263 | 0.107 | 0.0014 | 36.472 | 36.654 | 37.008 |
| GETs first | Guard | 0.267 | 0.105 | 0.0013 | 36.490 | 37.046 | 37.405 |

Each cell is an independent median in ms over 1,440 steady GETs.
Do not add columns. The post-return interval is zero when the header
wins the race. It excludes any time in the server send call and can
include both loopback transport and the client waiting for a turn.
The headers here are read by the same event loop that writes the uploads.
[Moving the GETs into a separate process](#do-gets-run-under-the-same-load-in-separate-processes)
exposed a second problem with the workload.

## Did the guard pass the memory gates?

**No.** Leave the server unchanged. The guard reduced the final quiet
footprint, but quiet growth exceeded the original 10% limit in six of
eight starts in each series. Keeping the last worker available for
requests can defer reclaiming pages.

| Driver order | Pool | Quiet KiB | Peak KiB | Growth misses | Peak misses (+36 / +64 MiB) | CPU µs/reply | Worst-period p99 ms |
|---|---|---:|---:|---:|---:|---:|---:|
| Uploads first | Ordinary | 35,496 | 35,496 | 7 | 2 / 0 | 4,096 | 8.52 |
| Uploads first | Guard | 2,082 | 27,588 | 6 | 0 / 0 | 5,218 | 10.24 |
| GETs first | Ordinary | 34,592 | 34,592 | 7 | 1 / 0 | 4,625 | 103.82 |
| GETs first | Guard | 2,002 | 26,812 | 6 | 0 / 0 | 4,277 | 118.26 |

Medians across eight starts per row, except the miss counts. Each
period has 60 steady GETs, so its p99 is its maximum. The CPU measure
covers the server process per counted reply. Each start ran three
periods of three waves on eight workers with 32 MiB of shared body
credit. The smaller peak limit allows 32 MiB plus 512 KiB per worker
above startup. The original 64-worker ceiling allows 64 MiB. The
maximum quiet RSS of periods two and three must stay within 10% of
period one. All 10,368 counted replies passed, every period restored
the credit and no GET crossed two seconds. Both capture commands
returned 1 for the missed limits.

The [single-worker control](single.jsonl) ran 16 fresh processes using
the two earlier binaries without instrumentation. After a 4 MiB upload
the median RSS at least 800 ms after refund was 5,632 KiB ordinary and
5,606 KiB guarded. Median next-GET latency was 0.44 and 2.62 ms
respectively. After a small GET it was 0.86 and 3.48 ms. Four starts per
cell establish completion on the same socket. The guard cannot claim
cleanup with only one worker.

## Do GETs run under the same load in separate processes?

**Overlap with one upload is a weak test.** We moved the 20 GET sockets
to another process. The [first control](separate/) released the GETs
as soon as the six writers were queued. Of 2,880 GETs, 2,840 overlapped
an upload and 2,783 completed before the sixth writer even started.
Forty finished before the first writer started. We kept them all.

The [second control](late/) queued the release behind the six writers.
Both controls record a parent trigger just after the initial credit
check. The helper records receipt, task creation, write entry,
header read and verification on the same monotonic clock as the server.
For example, in [the first fixed wave](late/1-ordinary/fixed-windows.csv)
the parent waited 33.454 ms to release the helper. [GET 0](late/1-ordinary/fixed-client.csv)
took 3.849 ms from write entry and **39.929 ms** from the parent trigger.

Only **791 of 2,880** later GETs started while the upload driver was
still waiting for all six checksums. Some uploads could already have
completed by the time the helper got a turn.

The [held control](held/) withholds the last payload byte on each
upload. The fixed-length writer has one declared byte left to send.
The chunked writer also owes the end of the last data chunk and the
zero chunk. Both drain the prefix before releasing the helper. No
writer sends its last byte until all 20 GETs have been verified.
This measures progress with incomplete uploads. It changes the traffic
pattern by deliberately pausing the writers. The receipts and checksums
alone cannot tell us how many bytes the server had read at release.

| Release | Pool | Wait to release | Signal to receipt | Write to verified | Trigger to verified | Six outstanding |
|---|---|---:|---:|---:|---:|---:|
| Immediate | Ordinary | 0 | 0.079 | 0.972 | 2.373 | 0 |
| Immediate | Guard | 0 | 0.071 | 1.126 | 2.675 | 0 |
| Late | Ordinary | 23.065 | 0.374 | 2.089 | 27.760 | 400 |
| Late | Guard | 27.366 | 0.317 | 1.664 | 32.366 | 391 |
| Held | Ordinary | 21.276 | 0.141 | 0.657 | 24.344 | 1,440 |
| Held | Guard | 23.680 | 0.128 | 0.697 | 26.859 | 1,440 |

Times in ms are independent medians of 1,440 GETs per row. The last
column counts GET writes that began with six client uploads outstanding.
An upload interval starts just before the body writer runs and ends when
the client verifies the checksum. This says nothing about how many
workers were busy at once. The [checker](overlap.py) requires each of
the 54 intervals per start to end before or at dispatch of the matching
successor. It checks the credit probe bounds and rejects stale waves,
missing records and early release in the second control. [Lean](Timeline.lean)
proves that the parent clock includes the release wait under the checked
timestamp order and supplies a counterexample to inferring late load
from overlap alone. For every verified GET and held upload, the
`heldThrough` theorem puts dispatch and send entry inside the pause.
This assumes truthful timestamps and the stated final-byte behavior.
The test compares both serialized bodies with the unpaused format.

| Release | Pool | Quiet KiB | Peak KiB | Growth misses | Peak misses (+36 / +64 MiB) | CPU µs/reply | Worst-period p99 ms |
|---|---|---:|---:|---:|---:|---:|---:|
| Immediate | Ordinary | 28,644 | 28,644 | 8 | 0 / 0 | 3,250 | 12.13 |
| Immediate | Guard | 2,000 | 28,304 | 3 | 0 / 0 | 3,566 | 14.76 |
| Late | Ordinary | 32,180 | 32,180 | 8 | 1 / 0 | 2,804 | 8.70 |
| Late | Guard | 1,950 | 27,874 | 6 | 0 / 0 | 3,411 | 12.43 |
| Held | Ordinary | 36,082 | 36,082 | 4 | 2 / 0 | 3,016 | 4.46 |
| Held | Guard | 2,338 | 32,266 | 8 | 0 / 0 | 3,557 | 4.31 |

Medians and limits follow the earlier memory table. **All three new
series returned 1.** All 15,552 counted replies passed. No timed GET
took two seconds. The held control verified all 2,880 GETs during all
six pauses in their respective waves. Median final quiet RSS fell
with the guard. Its growth from a low first sample still exceeded
10% in every held start. Keep the guard experimental.

In the late series, the guard had a shorter median from write entry
and a longer median from the parent trigger. Keep both clocks. The
series ran in sequence on a shared host and include deliberate changes
to the arrival order. These data cannot establish a throughput ranking
or a causal effect of cleanup on latency.

The [helper](isolated.py) uses a Unix socket pair to receive the 20
existing descriptors once per period. The parent pauses reading on
those connections. The helper checks the same writers for three waves,
closes its copies and returns verified results. The parent retains the
final close. Each period still opens 29 HTTP connections. Server CPU
uses child resource usage measured before the helper is reaped. The
parent process clock excludes helper CPU. The window files record Linux
scheduler CPU and runnable wait deltas around the helper's GET work.
These coarse counters can stay at zero during a short wave and exclude
startup, handoff and result reporting.

## What could change the result?

Each series balances arm order and framing order across four pairs.
We ran the series in order, with uploads first, GETs first, immediate
signal, late signal and held final bytes. Host load may have
changed, and a brief Lean check overlapped the GETs-first series. The
four-CPU quota was shared. The guard comparison cannot establish that
cleanup caused the earlier latency increase. A worker choosing the
ordinary mode in this diagnostic still runs the clock and log code.

The [checker](replay.py) joins by start and echoed marker, verifies all
252 markers per start including 72 upload successors, and recomputes
the three latency statistics per period. Server log order is immaterial.
It reuses the [interval checks](../room/eight/refund/interval/replay.py)
for credit, order, process counts and both peak limits. The arm comes
from the driver's environment setting and directory name. The common
digest alone cannot distinguish the modes. Reviewer `progress_review`
independently recomputed the counts and timing comparisons from the
raw timestamps.

## Reproduce

Use the repository's pinned native Rattle toolchain on Linux x86-64.
The [idle](../idle_return/idle.patch), [guard](../keep_one/guard.patch)
and [trace](trace.patch) changes apply in that order to a temporary
tree. The trace records the target and three clock readings in one
write to stderr after a successful response send. The worker selects
the guarded timeout or the ordinary indefinite wait once at startup.
Both modes pay for instrumentation, including copying the marker.
The same executable serves both modes.

```bash
source env.sh
d=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery.progress
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
mkdir "$out/tree"
git archive c70989de src/rattle | tar -xC "$out/tree"
for file in idle_return/idle.patch keep_one/guard.patch progress/trace.patch; do
    (cd "$out/tree" && git apply "$OLDPWD/$d/$file")
done
(cd "$out/tree/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
app="$out/tree/src/rattle/bazel-bin/soak"
cmp "$app"{,.verdict}
ns=(taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py python -B -m)
"${ns[@]}" "$m.capture" "$out/runs" --trace "$app"
"${ns[@]}" "$m.capture" "$out/yielded" --trace "$app" --yield-uploads
"${ns[@]}" "$m.capture" "$out/separate" --trace "$app" --separate
"${ns[@]}" "$m.capture" "$out/late" --trace "$app" --late
"${ns[@]}" "$m.capture" "$out/held" --trace "$app" --held
```

Each mixed capture returns 1 on a missed threshold. Keep all outputs.
For the single-worker control use the ordinary and guarded binaries from
[the earlier build instructions](../keep_one/#reproduce), without the
trace patch. Point `ordinary` and `guard` to those executables, each
beside its matching verdict.

```bash
"${ns[@]}" "$m.capture" "$out/single.jsonl" --single "$ordinary" "$guard"
python -B -m "$m.replay" "$out/runs" "$out/yielded" --separate "$out/separate" \
    --late "$out/late" --held "$out/held" --single "$out/single.jsonl"
# Replay the archived observations and check the controls independently.
python -B -m "$m.replay"
python -B -m unittest "$m.test_progress" "$m.test_overlap"
lean "$d/progress/Timeline.lean"
```

The archived diagnostic used Rattle 3237c149, the audited action graph
from the same Rattle sources at 247cd6ed, cached lower dependencies,
and fresh outbound, HTTP library and soak actions through verdict and
publication. Each executable matched its verdict. The single-worker
builds match the published [digests](../keep_one/compare.py) from the
earlier source tree. This experiment cannot establish clean build
reproducibility or qualify a deployment.
