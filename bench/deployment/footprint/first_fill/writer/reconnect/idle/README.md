# Should an ordinary idle close throw?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Raw observations](trials.jsonl) · [Recount](report.py) · [Why measure turnover?](../)

**Keep the shipping reader.** Returning normally on idle EOF saved
215–230 allocated bytes per client replacement, but each paced GET
allocated 6–10 bytes more. With seven groups of 1,000 peers the
candidate beat both stock processes on end memory in **zero of six**
rounds. All 4,312,000 GETs passed across 36 ordinary and eight
diagnostic launches.

## Matched Native AOT runs

Each fresh process handled 98,000 GETs of the same 1 KiB value. Group
count changed the number of connections and the fraction of warmup and
final GETs. We compare builds within the same count. Each row below
summarizes six paired rounds covering all permutations of two separate
launches of the same stock binary and one candidate.

| Groups | Paced CPU | End PSS | Below both on end PSS | CPU including turnover | Empty PSS |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | −6.05% | −0.96% | 2/6 | −4.57% | +0.92% |
| 7 | −4.65% | +0.86% | 0/6 | −7.17% | +0.85% |

Percentages are medians of changes relative to the mean of the two
controls **in each round**. The [existing decision](../../../../conserve/Gates.lean)
requires no median CPU increase and less memory than both controls in
every round. Both workloads passed CPU and failed memory. The same
decision on CPU including turnover and memory after drain also failed
on memory. Lean agreed on all four paired decisions and all 3,960 wave
decisions. No cgroup throttling was recorded in the group windows.

CPU moved in both directions. With seven groups, CPU including turnover
fell in five rounds but rose 17.93% in one. Stock copies differed by
as much as 15.03% of their mean in that workload, and by up to 30.83%
with one group. The timings do not establish a speed advantage.

| Groups | Build | End / empty MiB | All server µs/GET | Paced server / client µs/GET | Paced GET/s | Last group p99 ms dispatch / exchange / scheduled |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Stock | 16.29 / 16.32 | 14.72 | 13.47 / 18.80 | 20,145 | 42.46 / 34.06 / 133.75 |
| 1 | Candidate | 15.19 / 15.92 | 13.72 | 12.61 / 17.75 | 20,149 | 22.82 / 31.07 / 72.62 |
| 1 | Stock repeat | 15.26 / 15.56 | 14.97 | 13.61 / 18.52 | 20,148 | 38.19 / 32.72 / 100.60 |
| 7 | Stock | 39.52 / 39.53 | 21.27 | 14.35 / 16.51 | 20,923 | 13.80 / 14.57 / 19.40 |
| 7 | Candidate | 39.81 / 39.81 | 21.44 | 14.67 / 17.12 | 21,131 | 13.56 / 15.06 / 21.33 |
| 7 | Stock repeat | 39.42 / 39.43 | 22.20 | 15.42 / 17.85 | 20,771 | 12.47 / 12.78 / 17.90 |

Each column is a median of six measurements. See [the clocks and
denominators](../#what-did-the-extra-connections-cost). The paced client
restarts its 50 ms wave clock per group. Short groups can report over
20,000 GET/s even with perfect pacing because the first wave starts at
time zero. These numbers do not measure saturation.

## How can less work at close cost more per GET?

| Groups | Build | Allocated per paced GET, B | Allocated between groups per peer, B | Allocated to last quiet sample, MiB |
| ---: | --- | ---: | ---: | ---: |
| 1 | Stock | 409.91 / 410.87 | — | 40.40 / 40.48 |
| 1 | Candidate | 419.65 / 417.64 | — | 41.29 / 41.12 |
| 7 | Stock | 412.21 / 411.98 | 4,209 / 4,217 | 59.97 / 60.02 |
| 7 | Candidate | 418.51 / 418.60 | 3,994 / 3,988 | 59.26 / 59.23 |

The slash separates two launch orders on diagnostic builds. Between
groups we subtract the previous end counter from the next warm counter
and divide by the number of replacements. This includes the last GET,
disconnect, new connection and warmup. It cannot isolate an exception
object. The final quiet sample precedes the last sweep and forced GC.
The collected empty heap ranged from 1.58 to 1.68 MiB across these probes.

The extra Boolean in the suspended method could affect its size.
The counters alone cannot confirm that explanation. A next experiment
could inspect those continuations and compare a version that decides
what to do with EOF in the caller without carrying a flag across a wait.

## Why try an ordinary return?

A listener using HTTP/1.1 persistence ([RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3))
often waits for a request that never arrives. In the [stock reader](https://github.com/davidfowl/wirelab/blob/90329ad4/src/csharp/Wire.cs#L60-L114),
a read into a nonempty buffer that returns zero bytes throws
`EndOfStreamException`. The [outer session](https://github.com/davidfowl/wirelab/blob/90329ad4/src/csharp/Application.cs#L28-L56)
catches that exception and closes silently. With seven groups this can
happen 7,000 times even when every GET succeeds.

The [private edit](edit.py) sends only the first wait of each exchange
to `FillCore(true)`. If the refill yields zero and no exchange is
active, it returns. The caller sees `end == 0` and exits through the
same cleanup. A buffered suffix still calls `Arrive` and proceeds.
The optional blank line retry and every required refill call a
synchronous wrapper passing false. A zero-byte readiness notification
still leads to a real read. An exception from the transport still
propagates to the original handlers.

| Bytes before the client closes | Reply for the new exchange | Metric |
| --- | --- | --- |
| None, including after a completed response | None | None |
| CRLF alone | None | TransportFailed |
| An incomplete request line | 400 | Rejected |
| Two complete GETs sent together | Two ordered 200 replies | Completed twice |

### What other servers taught us

- [Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1Connection.cs#L882-L898)
  distinguishes a pending request from a partially parsed line or headers.
  Its [early FIN test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/RequestTests.cs#L1266-L1294)
  is marked skipped because it races. We use a controlled stream to put
  the cut at a known byte as well as real TCP to check the replies.
- [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L3654-L3693)
  handles a zero result directly in the keepalive handler. It distinguishes
  that case from another wait for data. This motivated the ordinary exit.
- [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L2292-L2325)
  releases empty buffers after a short idle probe. Its [test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L8372-L8406)
  sends a second request after that interval. WireLab returns buffers
  when readiness suspends and checks every socket with a final GET,
  including after two quiet seconds in the last group.

These are source comparisons. We did not run upstream tests here.

## Why the reply alone is insufficient

[The controlled stream](checks/Program.cs) checks both the entire reply
sequence (normalizing Date) and every outcome counter. Stock and the
candidate each passed 16 schedules, with complete inputs or a pending
read at each byte. A [deliberate mistake](checks/run.py) allowed the
ordinary exit on the retry after an empty line and dropped the active
guard. All replies still matched. Four checks caught a change from
TransportFailed to Rejected. WireLab records arrival on the first byte,
so EOF after CRLF has an active exchange to settle.

The measured managed DLLs also passed [the parked read and concurrent
slot checks](consumers.py), including manual time, cancellation and
a deliberately undersized four-slot control. Codex reviewer
`allocation_review` independently recounted both JSON archives.
Reviewer `admission_gap_reviewer` checked the model and the separate
IL comparison, including the assumptions described below.

The two ordinary Native AOT executables each passed [535 TCP cuts](../../../checked/native/check.py).
Those cases include previous replies, pipelining and a leading blank
line. They verify the observed replies and eventual close. Only the
stream harness checks the metrics.

## What Lean establishes

[IdleEOF.lean](IdleEOF.lean) models the input remaining at the first wait
and the retry, a completed refill or an exception, and the exit observed
by the caller. For arbitrary buffered bytes, refill results and parser
continuations, the guarded and original decisions give the same reply,
metric and propagated failure under the same stop and token observations.
The blank-line counterexample is executable.

The [ordinary extractor](check.py) reports **two gaps** for this edit.
It sees only one conventional Fill before the request-line calls. It also
refuses the new FillCore call on a path that can read input. The stock
checks for HeadEOF and HeadPaths stay unchanged.

The [separate comparison](bridge.py) does the following on this specific
Release build.

1. Read the methods from the DLLs supplied to the native compiler.
   Check the required-read wrapper passes false, the first wait passes
   true, a positive result continues and a zero result leaves for the
   final return. The active guard must still lead to the throw.
2. Compare the rest of Session and the reader instruction by instruction
   with relocated branches, local slots, handler roots and exception
   regions. Compare resolved member names. The added method increments
   the ordinal of the compiler-generated cancellation callback and
   delegate cache. This renaming is explicitly allowed.
3. Reuse stock's head path graph for this checked substitution. Demand
   identical head inputs apart from the first wait flag, and take the
   EOF filters, line reader, parser and tables from the candidate.
   [Eight controls](test_bridge.py) change decoded instructions or
   destinations one at a time.

The separate replay passed EOFIL, HeadEOF and HeadPaths. All eight
alterations were caught. The Lean decision and IL comparison are separate. We trust the inspector,
the mapping from the compared branch to the model, exclusive ownership
and stable read cursors, cleanup, cancellation callbacks, head-phase
metric settlement, runtime async and native lowering. The model excludes
a latched application failure, arbitrary stream exceptions, changing
schedules and failure inside cleanup. An expired token means cancellation
was observed, independent of elapsed wall time. The benchmark narrows
the decision to these builds. The shipping verification path retains
its original requirements.

## Reproduce

For archive replay use the first block. Fresh builds need the repository
toolchain, .NET 11 Native AOT, Linux x64 and the pinned revisions. Build
the [IL inspector](../../../../../../../verification/inspect/) before
extracting. The capture here used the existing 1 KiB client from the
[parent experiment](../), SHA-256 recorded in each manifest.

```bash
source env.sh
q=bench/deployment/footprint/first_fill/writer/reconnect/idle
ed=bench.deployment.footprint.first_fill.writer.reconnect.idle
python -B -m "$ed.report"
python -B -m unittest "$ed.test_report"
lean -DwarningAsError=true "$q/IdleEOF.lean"
```

```bash
set -e
export DOTNET_PROCESSOR_COUNT=4
pair=$(mktemp -d)
bash "$q/build.sh" "$pair"
bash "$q/../../growth/client.sh" "$pair"
dotnet build verification/inspect -c Release
python -B -m "$ed.checks.run"
python -B -m "$ed.consumers" "$pair"
# Run alone on CPUs 0–4 with the repository port lock.
taskset -c 0-3 python -B -m "$ed.run" "$pair"
python -B -m "$ed.report" "$pair"
python -B -m "$ed.test_bridge" "$pair"
python -B -m "$ed.bridge" "$pair"
# Run this diagnostic separately. Expected exit 1 after both TCP replays.
python -B -m "$ed.check" "$pair"
```

### What reproduced in a clean export?

A second build with SDK 11.0.101 reproduced the four native
[`.text` sections](code.sha256) byte for byte and all five decoded
managed method bodies. Whole executables, build IDs and managed DLL
hashes differed between the two temporary build directories. The
section check excludes metadata and data sections. The recorded
measurements and proof replay remain bound to the first build.
To compare machine code on a new build, use a fresh output directory.

```bash
expected=$(realpath "$q/code.sha256")
(
    cd "$pair"
    for file in {stock,idle}/{Store,Probe}; do
        objcopy --dump-section ".text=$file.text" "$file" check-copy
    done
    sha256sum --check "$expected"
)
```
