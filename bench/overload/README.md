[Benchmarks](../) / [Admission policy](../../spec/OVERLOAD.md) / [Resource gate #4](https://github.com/davidfowl/wirelab/issues/4)

# Can refusing a request cost more than serving it?

**Keep fixed admission as the default.** At a trial CPU budget of 0.2 core,
adaptive C# and Blood each spent more CPU than their fixed counterparts and delivered
zero successful GETs throughout both 15-second high-load intervals.
This happened in both orders. It also hurt at 200 scheduled GETs/s. Across
the four ordinary intervals the adaptive listeners served 321 of 1,600
offers. The fixed listeners served all 1,600.

[Native Rattle](rattle/) reached the same decision in a separate run.
Adaptive admission served 1,453 of 144,000 sustained offers and spent
57% more CPU than fixed admission. It also lost service again after four
clean recovery windows. The tables below cover C# and Blood.

These are small responses on loopback. Serving two bytes on a reused
connection can be cheaper than closing the connection and accepting
another one. A handler doing expensive work could give a different result.

The [.NET 11 follow-up](service/) tried waiting on an existing slot
instead of closing on CPU pressure. It restored useful service at the
cost of throughput and higher tail latency. Fixed admission remains the
default.

## What did 72,000 scheduled GETs per trial buy?

Eight clients offered 4,800 GETs/s in each sustained interval. Every
attempt ended in a checked 200 or 503. A skip was a scheduled GET the
driver never sent. The two p99 columns measure time from the scheduled
instant through verification, including waiting for the client to run,
connecting and reading EOF when required. A dash means no successful reply.

| Server | Round | Mode | 200/s | 503 count | Skips | Reconnects | CPU s | Peak RSS MiB | All p99 ms | 200 p99 ms |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Blood | 1 | Fixed | 4,571.9 | 0 | 3,421 | 64 | 3.06 | 2.96 | 3.44 | 3.44 |
| Blood | 1 | Adaptive | 0 | 65,957 | 6,043 | 65,957 | 4.15 | 2.97 | 5.32 | — |
| Blood | 2 | Adaptive | 0 | 62,738 | 9,262 | 62,738 | 4.18 | 2.97 | 7.28 | — |
| Blood | 2 | Fixed | 4,464.1 | 0 | 5,038 | 64 | 3.95 | 2.96 | 4.57 | 4.57 |
| C# | 1 | Fixed | 4,675.9 | 0 | 1,862 | 71 | 4.41 | 67.75 | 2.77 | 2.77 |
| C# | 1 | Adaptive | 0 | 55,782 | 16,218 | 55,782 | 9.80 | 60.22 | 8.08 | — |
| C# | 2 | Adaptive | 0 | 61,581 | 10,419 | 61,581 | 9.97 | 59.56 | 6.67 | — |
| C# | 2 | Fixed | 4,507.0 | 0 | 4,395 | 64 | 5.41 | 63.26 | 3.91 | 3.91 |

[Phase totals](results/phases.csv) · [Every 200 ms window](results/windows.csv) · [Build hashes, queue clocks and recovery](results/trials.json)

The [two-second pilot](https://github.com/davidfowl/wirelab/commit/4eca3fa5)
also had zero successes with feedback. Blood refused 9,418 and C# refused
8,904 of 9,600 offers each. Fixed admission served 8,429 and 9,443
respectively. We excluded the pilot from the table. A reviewer showed
that a delayed observer could publish several readings in quick succession
and an unfinished reply could count toward recovery. The
[corrected driver](https://github.com/davidfowl/wirelab/commit/d94fb9d8)
rejects compressed intervals and charges late replies.

## Why might a listener stay in Refuse?

```mermaid
flowchart LR
    A[CPU reaches refusal threshold] --> B[503 and close]
    B --> C[Next scheduled GET needs a new connection]
    C --> D[Accept, parse and close again]
    D --> E{Three cool readings?}
    E -->|No| B
    E -->|Yes| F[Allow reuse]
```

We ran a [separate control](connections.py) on fixed listeners. Each GET
received the same two bytes on success. Only the request for connection
closure varied. After warming up, each process ran reuse, close, close,
reuse. Each visit offered 4,800/s for two seconds, then 200/s for two
seconds, on fresh client lanes without a publisher. These totals combine
the two high-rate intervals per choice.

| Server | Requested reuse, successes | Requested close, successes | CPU µs per 200 with reuse | CPU µs per 200 with close |
|---|---:|---:|---:|---:|
| Blood | 19,073 | 18,398 | 26.8 | 61.0 |
| C# | 17,928 | 9,641 | 85.1 | 425.9 |

[All connection trials](results/connections.csv) include skipped offers.
Connection churn alone increased CPU per success here. This control changes
the request bytes and connection lifetime together. It cannot attribute
all of the extra CPU during refusal. Load generation and servers shared a
machine. We did not measure the capacity of a dedicated deployment.

## Did service come back?

| Phase in order | Seconds | Scheduled GETs/s | Fixed successes | Adaptive successes |
|---|---:|---:|---:|---:|
| Ordinary after two seconds of warmup | 2 | 200 | 1,600 | 321 |
| Burst | 2 | 4,800 | 36,060 | 936 |
| Sustained | 15 | 4,800 | 273,284 | 0 |
| Stop publishing, keep measuring | 2 | 4,800 | 37,486 | 30,044 |
| Publish again | 2 | 4,800 | 36,707 | 3,617 |
| Recovery | 4 | 200 | 3,180 | 1,001 |

Totals span both languages and rounds. All four adaptive trials resumed
useful work during publication loss. The last publication preceded silence
by one interval, so the 600 ms lifetime expired about 400 ms into silence.
No adaptive trial achieved stable recovery during the final four seconds.
Blood round one briefly reopened, then refused again.

We start the recovery clock at the scheduled drop in demand. Require three
consecutive 200 ms windows serving **every** scheduled GET without announcing
closure, followed by no further misses before observation ends. Charge
through the last checked reply of the qualifying prefix. Fixed Blood
registered 0.6 and 3.6 seconds, C# 0.6 and 1.8. A late driver can break
this criterion. A missing value means recovery was unconfirmed within the
observation period. It does not establish permanent starvation.

[Lean](../../lean/Overload.lean) proves reopening given enough consecutive
cool readings. It cannot guarantee those readings will arrive. A fair queue
can deliver a prompt refusal to every client. The next policy needs to
demonstrate successful service while overloaded, including when rejects
themselves keep CPU above the recovery threshold.

## What if all eight slots already belong to uploads?

The [queue observer](vacancy.py) waits for eight distinct 100 Continue
grants. A ninth client sends a GET. The observer checks for early replies,
waits about 200 ms, then finishes one upload. It verifies the GET before
releasing the remaining seven. All eight echoes and EOFs must match.

* The full clock starts **before connecting** the ninth client. The recorded
  queue interval starts after sending its GET. The service upper bound starts
  at the first attempt to send the final upload byte, following the
  [#303 convention](../../tests/server/admission/handover/window/). We assume
  uninterrupted ownership until that byte. We cannot observe the actual
  release or accept instant. This is a separate schedule from #303.
* A client sends FIN when its request is complete. In initial smoke checks
  leaving the first uploader's write side open, the service bound was
  102–105 ms for Blood and 126–332 ms for C#. The [staged close](../../spec/TEARDOWN.md)
  can wait for the client. With FIN the eight recorded pre-sampling bounds
  ranged from 0.548 to 59.629 ms. Keep this client behavior in comparisons.
* In [eight additional runs](results/memory.jsonl) we sampled while the
  uploads were held. A deliberately small 1 MiB RSS trigger and a four-core
  CPU denominator isolated the memory branch. All eight samples measured
  maximum memory pressure with CPU below the cool threshold. The four fixed
  waiters got 200, the four adaptive waiters got 503. All 64 uploads finished
  under the reading and every fresh GET after expiry got 200. The service
  bounds were 0.886–75.602 ms. A fast refusal counts only as a refusal.
  This exercises the branch on resident processes without exhausting memory.

## Reproduce or audit the run

Linux x86-64, kernel 6.18.64, four-CPU quota, Python 3.12.14, Blood 0.0.19
(5e13f0cd), .NET SDK 11.0.101 and runtime 11.0.1 with
`DOTNET_PROCESSOR_COUNT=2`. Blood was built in a reduced workspace containing
the library and host. These are successor benchmark builds. RC1, RC2 and
the original #303 measurements are unchanged. See the [native Rattle build and commands](rattle/#how-to-reproduce).

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
(cd bench/overload/blood && blood build -o listener)
dotnet build bench/overload/csharp -c Release --disable-build-servers
out=$(mktemp -d)
python tools/netns.py python -Bu -m bench.overload.run "$out/raw.jsonl"
python -B -m bench.overload.report "$out/paired" --save "$out/raw.jsonl"
python tools/netns.py python -Bu -m bench.overload.memory "$out/memory.jsonl"
python tools/netns.py python -Bu -m bench.overload.connections "$out/connections.csv"
python -B -m bench.overload.report bench/overload/results
python -B -m unittest discover -s bench/overload -t .
```

The [Blood](blood/main.blood) and [C#](csharp/Program.cs) hosts use eight slots, backlog
128, 1,000 requests per connection, 1 MiB per POST and 8 MiB shared body
credit. The fixed arm processes the same samples without attaching a
publisher. A GET serves `ok`. C# adds a Content-Type field. Compare modes
within each implementation. The driver reverses server and mode order
in round two and starts a new process for each trial.

* [Sampling](sample.py) uses the process CPU clock over actual wall time and
  approximate resident pages from Linux statm. The 200 millicore and 128 MiB
  denominators are experiment triggers, separate from OS quotas. RSS excludes
  kernel socket queues. Peak sampled RSS can miss transients. Reported CPU
  includes all server threads and excludes the driver. The [thresholds](../../spec/OVERLOAD.md)
  are 600, 800 and 950 thousandths with three cool intervals for reopening.
* Each row of windows.csv names the measured phase and the phase receiving
  the next publication. Counters are monotonic ns, process CPU ns and RSS
  bytes. Pressure is CPU and memory in thousandths. A null acknowledgment
  means publication was suppressed. Sampling more than 50 ms late invalidates
  that point and the next pair. One such delay occurred during fixed C#
  warmup in round two. The trial index starts at zero in file order.
* [Eight lanes](load.py) each allow one outstanding request. They skip an
  offer once a full lane interval late. Each new connection after the
  lane's first counts as a reconnect. There are no automatic retries.
  Outcomes belong to the scheduled window even if the reply arrives later.
  CPU belongs to actual measurement intervals. Percentiles use nearest rank
  across attempted requests. The [replay](report.py) checks counts, pressure
  inputs, pairs and recovery. It cannot reconstruct percentiles from individual
  latencies, which are summarized in memory.
