# Can a smaller Native AOT binary close the memory gap?

**Keep the default.** [#296](https://github.com/davidfowl/wirelab/issues/296)
asks whether C# can use less memory than four-worker nginx before
traffic and with 1,000 connections open. `OptimizationPreference=Size`
cut the executable from 2,564,832 to 2,474,208 bytes. It beat nginx
before traffic in six of six batches and after the timed replies in zero.

| Median of six launches | Default | Size | Default again | nginx ×4 |
|---|---:|---:|---:|---:|
| Ready PSS, MiB | 4.45 | 4.39 | 4.45 | 8.13 |
| 1,000 open, MiB | 18.21 | 16.53 | 17.15 | 8.74 |
| After drain, MiB | 18.23 | 16.55 | 17.19 | 8.74 |
| Paced server CPU, µs/GET | 22.04 | 16.82 | 18.76 | 27.33 |
| Client CPU, µs/GET | 24.61 | 20.81 | 23.92 | 27.68 |
| Paced GET/s | 20,109 | 20,131 | 20,098 | 20,115 |
| Dispatch p99, ms | 45.15 | 36.05 | 46.31 | 41.33 |
| Exchange p99, ms | 94.78 | 55.65 | 73.09 | 68.38 |
| Scheduled p99, ms | 235.07 | 126.90 | 171.27 | 204.31 |

The size build used less memory than both default launches in only
three of six batches at the last timed reply and after drain. The rule
requires all six at both points. Its median paired end gap against nginx
was 7,974.5 KiB. Anonymous pages alone accounted for 6,477 KiB.
The executables ran from tmpfs, so Linux counts their mappings under
shared memory (+1,468 KiB), separately from files (+12 KiB). These are
separate medians. PSS shares page costs across processes and excludes
kernel socket storage. The two size probes found 3.06–3.10 MiB of live
managed heap after collection with peers open, 1.62–1.67 MiB after
drain and 411–417 allocated bytes per timed GET. These probes cannot
attribute all anonymous pages in the ordinary runs.

Compared with the mean of both controls per batch, median paced CPU
fell 14.14%. **Total paced CPU rose 1.34%**, including a 126.74%
increase in batch five. Including setup and drain, the paired median
fell 10.51% and total CPU rose 0.89%. Both totals miss the limit.
The throughput and latency checks passed. Identical controls differed
by up to 74.57% on paced CPU and 151.53% on scheduled p99. Of 110 late
waves on the size build, 81 finished within 50 ms of actual release.
There is no reliable speed ranking here.

All 2,744,000 GETs passed across 24 ordinary launches and four separate
probes. Both C# hosts passed 535 EOF cases and 45 field and reuse GETs
each. Lean agreed with 2,688 wave decisions and the paired gates.
Vigil matched 2,660 adjacent pairs. These checks validate the accounting
within this run. They establish no minimum runtime footprint.

## Reproduce

The [build](build.py) exports [f6bc52f2](https://github.com/davidfowl/wirelab/commit/f6bc52f296b26f72d5aed3e9e9e2e5a3407ba695)
twice with .NET SDK 11.0.101 on Linux x64, invariant globalization and server GC.
It compares the application and library DLLs byte for byte within each pair,
normalizes build paths and requires the same native compiler arguments
apart from `--Os`. The library digest matches the [server suite](../../../../../../evidence/server_build/f6bc52f2/dotnet.json).
This checks the inputs. The compiler and runtime remain trusted.

In the [recording](trials.jsonl), `direct` and `copy` are the same default
binary. `shipping` means the size experiment here. All three use the
zero-byte reader and return idle buffers. See the [parent study](../)
for the timing definitions. The driver offered 20,000 GET/s with 1 KiB
replies. This does not measure peak capacity.

From the repository root with the [pinned tools](../../../../../../docs/guide.md)
and Vigil built, replay the saved data or use a fresh directory on
executable tmpfs. A fresh run needs the pinned nginx checkout, server
CPUs 0–3 and client CPU 4. The recorded run shared a four-CPU quota.

```bash
m=bench.deployment.footprint.idle.prompt.size
python -B -m "$m.report"
# Add --require-targets to exit 1 on a missed cost target.

export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d /dev/shm/size.XXXXXXXX)
python -B -m "$m.build" "$out"
bash bench/deployment/footprint/first_fill/writer/growth/client.sh "$out"
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/ref"
cp "$out/ref/objs/nginx" "$out/nginx"
python tools/netns.py taskset -c 0-3 python -B -m "$m.report" "$out" --capture
```

Where namespaces are unavailable, reserve the loopback ports and omit
`python tools/netns.py` as in this run. We reused the exact [client and
nginx binaries](../report.py) from the parent study. Local replay checks
the supplied files. Archived replay also pins the recording and the
[measured builds](builds.sha256).
