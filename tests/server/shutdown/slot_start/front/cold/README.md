# What does the first client of a fresh process pay?

**One private GET made the next client wait less. It took longer to get
there.** Keep the library's launch path unchanged. Warming up before a
handover is worth testing when the previous process can still serve
traffic. A supervisor that has already stopped the old process would
make queued clients pay the preparation cost.

## Which clock decides?

With 128 queued GETs and a reader on separate CPUs the first client's
median wait dropped from 99.78 to 5.63 ms. Counting from process launch,
the first target reply took 205.85 ms with preparation, up from 171.48.
These clocks answer different questions about the same requests.

| GETs | Reader CPUs | Send to reply, ms | Listen to last handler, ms | Spawn to reply, ms |
| ---: | --- | ---: | ---: | ---: |
| 1 | Shared | 87.26 → 1.11 | 76.28 → 0.45 | 156.71 → 195.55 |
| 1 | Separate | 93.01 → 1.09 | 84.23 → 0.56 | 170.81 → 212.29 |
| 128 | Shared | 96.44 → 6.50 | 143.27 → 54.98 | 168.16 → 218.29 |
| 128 | Separate | 99.78 → 5.63 | 142.01 → 49.56 | 171.48 → 205.85 |

Each cell shows the pooled median for direct startup then prepared
startup. In [540 fresh processes](first.jsonl) at
[c62244d5](https://github.com/davidfowl/wirelab/commit/c62244d5),
the client checked 23,220 target replies and 180 warmup replies.
Across 24 nonempty groups the send-to-reply interval and last handler
time improved in all 24. Spawn to reply improved in zero, regressed in
14 and was inconclusive in ten. At 128 GETs on separate CPUs the p95
client wait fell from 148.14 to 16.04 ms. The p95 from spawn rose from
239.87 to 381.46 ms.

### What did the process spend?

Medians with the reader on separate CPUs, including preparation.

| GETs | Server CPU, ms | Client CPU, ms | Allocated, KiB | RSS after drain, KiB |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 136.42 → 210.29 | 1.28 → 2.41 | 123 → 375 | 33,800 → 37,768 |
| 1 | 217.57 → 248.86 | 2.02 → 3.84 | 333 → 566 | 37,752 → 38,256 |
| 128 | 298.01 → 309.10 | 13.75 → 14.66 | 3,433 → 3,654 | 42,360 → 42,762 |

Even an empty target paid for the private GET. At full backlog the
server CPU comparison went each way once and was inconclusive in ten
of twelve groups across both placements. Managed allocation increased
in every group. This measures a single process start. It says little
about sustained CPU per request.

### Can a deployment hide that work?

[nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_process_cycle.c#L245-L265)
starts new workers before signalling graceful shutdown. Its
[reload test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/worker_channel.t#L65-L89)
observes the old worker shutting down.
[Caddy](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/caddy.go#L362-L375)
starts the replacement applications before retiring the old configuration.
These were source comparisons only. Neither supplies a first-reply budget.

This experiment offers the target socket **after** preparation. It
cannot show an uninterrupted swap. The [rollout test](../../../../../../bench/rollout/)
queues a request before the replacement starts. To test overlap there,
keep the old process serving until the private check completes. Measure
both generations' combined resources and count every unanswered request.
Keep [#234](https://github.com/davidfowl/wirelab/issues/234) open. These
measurements leave the repeated startup cost of the gate unchanged.

## What gets timed?

The [earlier comparison](../PLACEMENT.md) discards five warmups to
isolate the listener gate. Here we start one .NET 11 process per sample
and keep the first request. The same [program](Program.cs) borrows a
new loopback listener with 128 slots in both cases.

- **Direct** offers the socket to the client immediately after setup.
- **Prepared** first serves one checked GET on a private socket with
  the same handler. It drains the listener, waits for the client to
  verify EOF and disposes the socket before offering the target port.

The [driver](run.py) queues zero, one or 128 GETs before the host calls
`ListenGracefullyAsync`. The first connection uses a distinct Host.
The client checks the status, date, length, body and EOF of every reply.
The host checks the call count, exactly one front handler for a nonempty
queue, and a graceful drain. An empty queue exercises launch and immediate
stop. It cannot show that a client would have been served.

| Interval | What it includes |
| --- | --- |
| Spawn to offer | Process startup and preparation before advertising the target port |
| Send to reply | From just before the first GET send through receipt of the complete first reply, including queueing the other GETs |
| Listen to reply | Same end, measured from just before the public call, excluding the work of filling the queue |
| Listen to last handler | Dispatch progress for the entire queue |
| Spawn to reply | From before starting taskset and dotnet, including all of the above |

CPU includes process startup through the post-drain sample. Managed
allocation counts all bytes allocated before the resource reads. Resident
and peak bytes come from the process after drain, before JSON reporting.
Neither measures retained live objects. The client CPU interval runs
from before spawning through the last EOF acknowledgement. CPU can
exceed elapsed time on two cores. The server clock and Python monotonic
clock must agree on Linux. [Replay](replay.py) checks message ordering
without assuming that Listen returns before a handler runs.

## Repeat

Linux x86-64, .NET SDK 11.0.101, runtime 11.0.1, CPUs 0–4 available
with four CPUs of quota. The server uses CPUs 0 and 1. The client uses
either the same pair or CPUs 2 and 3. Other jobs can run on this host.

Each group compares one prepared batch with two direct batches on the
same placement. Each batch has five fresh processes per queue size.
The prepared batch goes first, middle and last on both placements, then
the entire sequence runs in reverse. That gives 540 processes. Count a
change only if the prepared median beats or trails both direct medians
by more than the distance between them. This [existing rule](../PLACEMENT.md)
checks variation between identical builds. It gives no confidence level.
Report pooled medians and nearest-rank p95 separately from those decisions.

From the repository root, replay the saved series first. The last three
commands run a new comparison. Use a quiet host and keep the two binaries
unchanged during the run.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
pkg=tests.server.shutdown.slot_start.front.cold
d=tests/server/shutdown/slot_start/front/cold
python -B -m unittest "$pkg.test_replay"
python -B -m "$pkg.replay" "$d/first.jsonl"

dotnet build "$d" -c Release
python -B -m "$pkg.run" > /tmp/cold.jsonl
python -B -m "$pkg.replay" /tmp/cold.jsonl
```

## What did another build reproduce?

Reviewer `cold_review` rebuilt [b12ac522](https://github.com/davidfowl/wirelab/commit/b12ac522)
from an archive on the same machine. All five original replay tests and
six fresh-process checks passed, one per queue size and startup mode
with shared CPUs. The reviewer reproduced the reported numbers from the
archive. Six launches do not independently establish the timing result.

The reviewer copied a trial under a new index and replay accepted it.
[A regression](test_replay.py) now rejects a repeated set of listener
timestamps on either socket. Both controls failed before the change.
All 540 targets and 180 private observations passed afterwards with the
same report. Replay checks that recorded hashes agree across rows.
It cannot authenticate the binaries from those strings.

Both rebuilt DLLs had different hashes. The timing run built the probe
as new files on c62244d5. The probe source first entered Git at b12ac522.
In a separate checkout we restored the same tracked files and new probe,
held the assembly revision and original Source Link document fixed and
mapped the source root back to the measurement path. Both DLLs and both
portable PDBs then matched exactly. Omitting the path map changed all
four files. Restoring it reproduced all four. Mapping paths with regenerated
Source Link data still gave four differences. For releases use the
[clean archive recipe](../../../../../../evidence/dotnet_build/) and
record the exact binaries before offering traffic.

The existing [startup controls](../../) passed on the library sources,
including no arrivals, a queued replacement and a held slot during
rollback. The [Lean checks](../../Gate.lean) and the startup, wave and
fanout [TLC checks](../model/) also passed with their negative controls.
They cover specific lifecycle decisions under the documented assumptions.
They give no timing guarantee or proof that a new generation can replace
the old one under load.
