[Small origin behind nginx](../) · [Resource decision #4](https://github.com/davidfowl/wirelab/issues/4)

# Does memory keep growing after overload?

**A server can refund all upload credit and still occupy more memory.**
Credit authorizes new work. The runtime can keep previously allocated
pages for reuse. Check whether the server survives, how much memory it
uses, and whether the amount left at rest keeps rising under the same
workload.

## Three separate observations

1. **The .NET garbage collector.** The C# listener stages bytes in
   [blocks](../../../../src/csharp/BodyBlocks.cs) and can materialize a
   [private array](../../../../src/csharp/BodyBuffer.cs) for a handler.
   A 128 KiB staging block and a 4 MiB upload both fit on the large
   object heap. Dropping the last reference does not schedule an
   immediate collection. In a separate [instrumented RC12 process](https://github.com/davidfowl/wirelab/tree/21ab48768560c01c29f2b74999cdd0de308e36f6/evidence/server_build/d51511ae/resources/azure/gc),
   the shelves were empty at all 20 quiet readings. No GC completed
   between recovery and the next quiet reading. At the highest quiet
   RSS the last GC reported 47.51 MiB of large object heap fragmentation.
   A single forced collection after the test took the managed estimate
   from 32.77 to 0.42 MiB. RSS fell from 113.75 to 56.29 MiB within two
   seconds. This establishes reclaimability in that process. The Azure
   trial did not record the heap. Keep forced collections out of the
   server and the comparison below.
2. **Native allocation.** [Blood](../../../../src/blood/application.blood#L770-L775)
   reserves upload bytes with a semaphore and defers returning the
   permit unless the work moved elsewhere. [Native Rattle](../../../../src/rattle/src/lib.rs#L1173-L1199)
   refunds a reservation on drop and can carry it across worker waits.
   Neither uses the .NET large object heap. In an [earlier Rattle
   experiment](../../rattle/retention/LIVE.md), live handler bytes
   returned to zero while RSS stayed high. Releasing unused pages on
   all 64 workers changed that result. It suggests allocator retention,
   but does not identify the owner of pages in these RC12 runs.
3. **The Linux observer.** [VmHWM can go backwards](../observer/).
   This happened on all three stacks in the short runs. It explains
   why a lifetime check can reject a completed rehearsal. It cannot
   explain away actual growth in resident pages. The [Azure wave record](https://github.com/davidfowl/wirelab/issues/4#issuecomment-8308217787)
   independently missed its quiet growth check. Keep both failures.
   The local diagnostic counts decreases, retains every raw value and
   compares all readings to the absolute ceiling. A page-table walk
   gives a point-in-time reading and can miss a spike.

## What each wave exercises

[The same driver](../../../../evidence/server_build/97696b55/resources/check.py)
opens eight 4 MiB uploads, alternating fixed and chunked framing.
One byte remains outstanding on each. All 32 MiB of credit must be in
use. A ninth upload gets 503. Reset one client, observe exactly 4 MiB
refunded, then fill that space with a replacement. Complete and verify
all eight checksums. A fresh marker GET through nginx has to work both
under pressure and at recovery. The uploads go directly to the origin.

The [replay](replay.py) checks six stages, credit, the listener,
active TCP entries, socket descriptors, the queue and pending send
bytes. Rattle holds two descriptors for each live socket in this build.
We check the inode pairs, so closing just one descriptor cannot count
as recovery. The server must return to baseline sockets, regain all
credit, drain and report exactly one overload and one expected transport
failure per wave. Every other exchange must complete. A missing wave,
changed listener, ceiling breach or unexpected exit fails the check.

## What happened on RC12?

All six processes drained. In 480 waves the servers completed 3,840
admitted uploads, refused 480 excess uploads with 503, and recovered
from 480 intentional client resets. All 960 marker GETs completed.
Every quiet reading had the startup number of sockets and open files.
No process exceeded its observed memory allowance or crashed.

**Resting memory in the longer runs** is median page-table RSS in MiB
over ten consecutive waves. Peak is the largest reported process peak
or measured RSS. Each server ran for about 6½ minutes in this round.

| Server and raw capture | 1–10 | 21–30 | 51–60 | 81–90 | 111–120 | Peak / limit | Slowest recovery |
|---|---:|---:|---:|---:|---:|---:|---:|
| [C#](dotnet-120.json.gz) | 117.42 | 128.58 | 126.69 | 130.83 | 120.83 | 149.00 / 176.00 | 608 ms |
| [Blood](blood-120.json.gz) | 13.92 | 15.84 | 15.89 | 15.89 | 15.77 | 48.09 / 72.81 | 452 ms |
| [Native Rattle](rattle-120.json.gz) | 10.64 | 15.85 | 16.55 | 16.66 | 16.70 | 48.73 / 65.73 | 346 ms |

The [40-wave Rattle capture](rattle.json.gz) triggered the growth
warning. Its median rose 13.37% from waves 21–30 to 31–40. In a new
120-wave process the final median was 5.31% above waves 21–30. It
increased by only 40 KiB from waves 81–90 to 111–120. This looks like
slowing growth. Neither run excludes a slow leak. The corresponding
short-run changes were +0.46% for [Blood](blood.json.gz) and +3.01%
for [C#](dotnet.json.gz).

**Three other warnings remain.** The C# thread check flagged waves
26–28 in the short run and 100–103 in the long run. In the long
runs C# had 11 socket descriptors instead of 10 at full capacity
in wave 113. Rattle had four instead of two immediately after recovery
in wave 111, including two references to the same additional socket.
Both returned to baseline by the quiet check. The replay reports the
original counts and exits nonzero. Blood had no such misses.

**The socket counts were a fault in our driver, not a leak.** It asks
for the free credit on a short connection, closes it and counts the
server's sockets. The connection leaves the TCP table a few milliseconds
before the server closes its descriptor. We followed each such descriptor
on all three servers. In 18,000 queries the driver's rule accepted 425
that were still open. All were gone within 14 ms.
[The driver](../../../../evidence/server_build/97696b55/resources/check.py)
now waits up to one second for them. A socket that stays longer is
counted and [fails as before](../../../../evidence/server_build/97696b55/resources/level/test_repeat.py).
With constant polling on a busy machine, 200 waves per server gave these
wrong counts, of 1,200 each:

| | C# | Blood | Rattle |
|---|---:|---:|---:|
| Before | 120 | 81 | 8 |
| After | 0 | 0 | 0 |

The busy loops ended during the Rattle runs, so its row is not
comparable with the others. The machine had four CPUs, Xeon 2.30 GHz.
The records above keep their original counts.

## Which results need investigation?

The diagnostic always checks the process memory ceiling, including
startup and recovery. C# has 176 MiB. Each native origin has its startup
page-table RSS plus 64 MiB. Each quiet interval ends with a read of
`smaps_rollup`. The fast workload targets one wave every three seconds,
leaving **at least two seconds** quiet. Slower waves can put it behind
schedule. This workload does not substitute for the 30-second release
cadence. In particular, two seconds is too short to expect the C# pool
timer or thread retirement to run.

- Keep the first 20 waves and show the original comparison of their
  two ten-wave VmRSS maxima. A single peak can move either way with
  GC timing and worker selection.
- For this additional diagnostic, use median quiet page-table RSS in
  waves 21–30 as a fixed reference. Flag **any** later ten-wave block
  whose median exceeds it by more than 10%. The median reduces the
  impact of one reading. It can miss a small leak, a short spike or
  slow growth that starts before the reference block. A flag asks for
  investigation. It cannot establish the cause.
- Keep the [existing thread check](../../run.py) relative to the first
  quiet reading. The C# tolerance is four extra threads with three
  consecutive readings above that level required to flag it. On the fast
  schedule that can happen before the runtime retires workers.
- A process exit, missing response, wrong checksum, failed drain,
  retained descriptor, missing refund, incomplete sample or absolute
  ceiling breach fails independently. No late improvement cancels it.

This local workload exhausts the upload budget. It does not saturate all
64 connections, prove lifetime bounds, or exercise an isolated 512 MiB
cgroup. Qualification still needs the [deployment checks](../#release-limits),
including the cgroup peak, swap and memory events. Neither a forced GC
nor a worker-wide allocator flush is part of the workload.

## Reproduce

[RC12 load inputs](../../../../evidence/server_build/d51511ae/load/) came
from [Actions run 53197671485](https://github.com/davidfowl/wirelab/actions/runs/53197671485).
Use the left-hand `apps/` copy from each [load archive](../../../../evidence/server_build/d51511ae/archives.csv).
The driver checks every installed file, Rattle's native verdict and the
[pinned nginx hash](../../../../evidence/server_build/d51511ae/interop/SHA256SUMS).
The server binaries are from `d51511ae8699eb29d245fb567d4023be4c765568`.
The driver used the wave implementation at `0cc6dc3365875db52e636f2a6ec1256f8db4732f`.

Run the offline checks from the repository root. The unit tests verify
the diagnoses. Replaying the whole set exits nonzero because it includes
the flagged records.

```bash
python3 -B -m unittest bench.soak.origin.retention.test_replay
python3 -B -m bench.soak.origin.retention.replay bench/soak/origin/retention/*.json.gz
```

To record a fresh local check, use Linux x64 with network namespaces,
.NET 11.0.1 and nginx 1.31.12. Set `app` to the directory containing
`Probe.dll` or `soak`, and `proxy` to the nginx executable. Use a new
output file per process. The three local servers ran concurrently, one
per namespace, sharing the four-CPU quota. Do not rank speed from these
measurements.

```bash
source env.sh
# server is 'C#', Blood or Rattle. Use 40 or 120 waves.
python3 -B tools/netns.py python3 -B -m bench.soak.origin.retention.capture \
    "$server" "$app" "$proxy" "$output" --cadence 3 --waves "$waves"
python3 -B -m bench.soak.origin.retention.replay "$output"
```
