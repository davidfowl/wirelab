[Admission policy](../../../spec/OVERLOAD.md) / [Paired comparison](../) / [#451](https://github.com/davidfowl/wirelab/issues/451)

# Should Rattle refuse new GETs under pressure?

**Keep fixed admission.** For the same 144,000 sustained offers, fixed
admission served 118,254 GETs and used 8.37 CPU seconds. Adaptive admission
served 1,453, refused 69,418 and used 13.12 CPU seconds. It spent 57% more
CPU with no clear reduction in peak RSS. Reconsider only if a different
policy or a materially more expensive handler saves resources while
preserving useful service and stable recovery in both orders.

## What happened under load?

Each row covers 15 seconds at 4,800 scheduled GETs/s. Skips are offers the
driver never sent. All attempts produced a checked 200 or 503. The p99s
include scheduling delay, connection setup and verification. A dash means
there were no successful requests.

| Round | Mode | 200 count | 200/s | 503 count | Skips | Reconnects | CPU s | Peak RSS MiB | All p99 ms | 200 p99 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | Fixed | 53,800 | 3,587 | 0 | 18,200 | 56 | 3.879 | 1.637 | 5.813 | 5.813 |
| 1 | Adaptive | 1,453 | 97 | 22,378 | 48,169 | 22,378 | 6.146 | 1.641 | 22.467 | 7.191 |
| 2 | Adaptive | 0 | 0 | 47,040 | 24,960 | 47,040 | 6.978 | 1.645 | 10.749 | — |
| 2 | Fixed | 64,454 | 4,297 | 0 | 7,546 | 64 | 4.491 | 1.645 | 5.166 | 5.166 |

At ordinary load adaptive served all 800 offers. Fixed served 722 and the
driver skipped 78. The generator shared the host with the server. Use
the [phase counts](results/phases.csv) to distinguish scheduling misses
from refusals. These runs cannot rank server capacity.

During sustained load, 147 of 150 adaptive [200 ms windows](results/windows.csv)
served zero GETs. Every valid adaptive CPU reading hit the top of the scale.
The only successes fell in three windows around a late sample that left two
readings unavailable. This is consistent with fallback to fixed limits.
Window totals cannot identify which reading governed an individual GET.
During planned publisher silence the adaptive trials served 13,505 GETs
combined. After publication resumed at the same load they served five.

## Did recovery last?

The first adaptive run served all 40 offers in each of four consecutive
windows after the load dropped. CPU pressure spiked again and the listener
refused 119 of the next 120 offers. Counting the first three clean windows
would have missed the relapse. Using the [stable recovery rule](../#did-service-come-back),
all four runs recovered within four seconds. In run order the times were
2.8, 2.6, 1.2 and 0.6 seconds. The [trial records](results/trials.json)
also retain the initial queue checks. All four passed both service and
total time limits.

## Did memory pressure interrupt uploads?

In a [separate check](results/memory.jsonl), eight uploads held all slots
while a ninth client queued. A 1 MiB denominator made actual RSS trigger
refusal while CPU stayed cool. All 32 uploads across four runs completed
before the reading expired. The queued GET received 200 in both fixed runs
and 503 in both adaptive runs. A fresh GET after expiry received 200 each
time. This checks the decision and lifetime of a reading. It cannot
establish memory savings or behavior at OS exhaustion.

| Round | Mode | Queue wait ms | Service upper bound ms | Total ms | Queued GET |
|---|---|---:|---:|---:|---:|
| 1 | Fixed | 206.843 | 67.276 | 274.703 | 200 |
| 1 | Adaptive | 200.320 | 1.451 | 202.068 | 503 |
| 2 | Adaptive | 202.422 | 10.237 | 213.090 | 503 |
| 2 | Fixed | 200.294 | 1.458 | 202.454 | 200 |

Service starts at the first attempt to release a slot. This bounds the
time after a vacancy without assuming the exact OS handoff time.

## What was held constant?

One [native adapter](../../../src/rattle/examples/overload.rs) used eight
workers, eight slots, the standard TCP backlog of 128, 1,000 requests per
connection, a 1 MiB individual upload limit and 8 MiB of shared credit.
Each trial started a fresh process. Both modes acknowledged the same
sampling protocol. Only the adaptive process attached a pressure publisher.

The [workload](../run.py) offered 200 GETs/s for warmup and ordinary load,
4,800/s for the burst and sustained load, another four seconds at 4,800/s
with the publisher first silent and then active, and four seconds at
200/s to observe recovery. The fixed and adaptive order reversed in round
two. All times include client scheduling where the [driver](../load.py)
measures from the scheduled offer. The generator skips work that is too
late. A skipped offer earns no successful response.

The CPU trigger used 200 millicores and the RSS trigger used 128 MiB.
At 160 millicores the listener starts closing after replies. At 190 it
refuses new work. With memory cool, three consecutive intervals at or below
120 millicores reopen it. Readings expire after 600 ms. These are
experiment settings on a shared four-CPU Linux host. They impose no OS
quota on the process. Compare modes on this build only.

## How to reproduce

The source is [367fe5cf](https://github.com/davidfowl/wirelab/tree/367fe5cfa5a0a8dc94498a2c8119a3e81a78a4ff).
Use the [repository toolchains](../../../docs/guide.md#toolchains), Linux
network namespaces and a quiet machine. Run from the repository root.

```sh
source env.sh
(cd src/rattle && bazel build --lockfile_mode=error --remote_download_outputs=all :overload)
out=$(mktemp -d)
python tools/netns.py python -Bu -m bench.overload.memory "$out/memory.jsonl" --servers rattle
python tools/netns.py python -Bu -m bench.overload.run "$out/raw.jsonl" --servers rattle
python -B -m bench.overload.report "$out/paired" --save "$out/raw.jsonl"
python -B -m bench.overload.report bench/overload/rattle/results
python -B -m unittest discover -s bench/overload -t .
```

The recorded run used Linux 6.18.64 x86-64 and Python 3.12.14.
We reused cached dependencies and the command lines from Bazel action
graph `711e98321c4d1d6f9a03f03eb9901036c5887d612d5514774e51a126b53a09bb`.
We compared the local dependency sources with the cached tree, then
rebuilt the current library through Interface, Bodies, Contracts, Theorem
and Typing. We substituted `overload` for `hello` in the example's Bodies,
Theorem, Verdict and Publish commands, using the same dependency list.
The compiler SHA-256 was
`f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`.
The driver compared the executable and its separate verdict before and
after every trial. This is a local benchmark build. A clean build and
independent release review remain separate.
