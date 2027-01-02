[Origin budgets](../) / [Review #512](https://github.com/davidfowl/wirelab/issues/512)

# Can a reported process peak fall?

**Yes. Keep the first rollout rejected.** In the RC10 generation of
[run 53109134967](https://github.com/davidfowl/wirelab/actions/runs/53109134967),
two consecutive samples had the same PID, start ticks and cgroup inode.
The kernel reported these values on Linux 7.0.0-1027-azure.

| RC10 reading | VmRSS (KiB) | VmHWM (KiB) | memory.peak (bytes) |
|---|---:|---:|---:|
| 21 | 74,996 | 74,996 | 45,056,000 |
| 22 | 73,124 | 74,416 | 45,068,288 |
| Change | −1,872 | **−580** | +12,288 |

CPU usage increased by 1,894,025 µs. Neither throttling counter
decreased. All four observed memory pressure counters were zero.
The process and group readings stayed below their respective 176 MiB
and 384 MiB ceilings. The unchanged replay stopped on
`lifetime counter decreased`. That result cannot establish compliance.

[Run 53112318994](https://github.com/davidfowl/wirelab/actions/runs/53112318994)
passed replay with RC10 observed maxima of 75,100 KiB and 45,355,008 bytes.
Both rehearsals used one Standard_D4s_v7, four CPUs, nginx and 720 seconds
at 200 offers/s. The [intervening change](https://github.com/davidfowl/wirelab/compare/17dc623b...9896414d)
only affected cleanup and its tests. The first teardown failed. The second
reported an empty group after lease removal. These are existing observations,
not two qualifying service trials.

## What the observer sees

1. [limits.inspect](../limits.py) checks start time, cgroup path and inode
   before and after reading the counters. [Rollout sampling](../../../../evidence/server_build/b9923a21/rollout/samples.py)
   checks the selected leaf and checks identity again after walking file
   descriptors. These checks detect visible changes. They cannot exclude
   a move away and back between reads.
2. Linux documents [VmHWM and VmRSS as inaccurate](https://man7.org/linux/man-pages/man5/proc_pid_status.5.html).
   The [kernel describes asynchronous RSS accounting](https://docs.kernel.org/filesystems/proc.html).
   A page-table walk with `smaps_rollup` gives a better RSS snapshot,
   costs time and can miss the entire interval between observations.
   No archived snapshot establishes the exact lifetime RSS peak.
3. [memory.peak](https://docs.kernel.org/admin-guide/cgroup-v2.html)
   records the cgroup's highest charge, including descendants. We read it
   through a fresh descriptor in a dedicated leaf created for one generation.
   Retain membership, limits, events, current charge and peak. Charged pages
   and process mappings count shared pages differently. The group peak
   cannot replace the process ceiling.
4. [resources.validate](../resources.py) rejects a decreasing HWM on
   these records. The [RC12 rule below](#what-survives-an-observer-failure-during-steady-traffic)
   applies only to fresh, explicitly marked plans. It never changes an
   archived verdict.

## Reproduce without Azure

On Linux 6.18.64 with Python 3.12.14 a child paused before touching a
32 MiB private mapping, while resident and after unmapping it. A first
exploratory check saw HWM fall 140 KiB. The version below reads both
status fields together and checks the child's start time. Five fresh
children all showed a drop. This isolates the behavior from HTTP, .NET
and the rollout. It does not identify the precise cause on Azure.

| Children | Rollup RSS, idle → resident → released (KiB) | VmHWM, resident → released (KiB) |
|---|---|---|
| 1–4 | 6,516 → 39,312 → 6,544 | 39,312 → 39,168 |
| 5 | 6,512 → 39,308 → 6,540 | 39,308 → 39,168 |

```bash
for i in 1 2 3 4 5; do python3 -B -m bench.soak.origin.observer.snapshot || exit; done
python3 -B -m unittest bench.soak.origin.test_limits bench.soak.origin.test_resources \
  bench.soak.origin.test_memory_observer evidence.server_build.b9923a21.rollout.test_samples \
  bench.soak.origin.split.test_calibration bench.soak.origin.split.test_driver bench.soak.origin.split.test_host
```

The [synthetic controls](../test_memory_observer.py) separate gauge drops
from decreasing peaks, test both ceilings at and one unit above the limit
before recovery, and replace process or group identity within and between
reads. The live diagnostic has no required drop size or pass criterion.

## Replay the original ZIPs

Use a checkout containing the [review script](review.py) and the complete
history of both candidates. The baseline for this investigation was
`9896414db2b47db44d8e55ba693f270f177418b0`. The two rollout harnesses
were that revision and `17dc623b2c3d27b1de9788cca6ca2543c72ca5c8`
for the earlier rejection. The original validators are identical.

```bash
export BUNDLE=$(mktemp -d)
for id in 18321566346 18345561612 18388774816 18390774970; do
  gh api "repos/davidfowl/wirelab/actions/artifacts/$id/zip" > "$BUNDLE/$id.zip" 2>/dev/null || exit 1
done
python3 -B -m bench.soak.origin.observer.review "$BUNDLE"
```

Here the CLI's storage redirect was denied. The GitHub connector downloaded
each original ZIP by ID. Check the four archive hashes before replay.
The script also checks the inner result hashes against the collection
logs, both receipts, uncompressed traffic hashes and both application
manifests. Exit zero means both outcomes reproduced, including the rejection.

| Actions ZIP | SHA-256 | Expiry UTC |
|---|---|---|
| 18388774816 failed rollout | `724c2923c3f25dcbfdb5368dad7247429929630a5017a61f53f5d409985899df` | 2027-01-15 08:06 |
| 18390774970 later rollout | `5f5ffb1039256ddfb3ce6a34ae7d42d3cef97fd3ec9cfa7362fbaac29366e200` | 2027-01-15 08:37 |
| 18321566346 RC9 | `e9156a8b7b58dbf283080b8f78bba94b632deb5767b23646350259e86d640442` | 2027-01-30 10:01 |
| 18345561612 RC10 writer | `8def3630f027d09c3993e1ec4a4dd894ecd1081064c460335f6e4262fdc6f736` | 2027-01-30 16:49 |
| 18392689831 [RSS diagnostic](https://github.com/davidfowl/wirelab/actions/runs/53116992928) | `ead72c2338df0599a601d123db2788300095a207bab954853fb039d708981da2` | 2027-01-15 09:23 |
| 18416831969 [failed strict run](https://github.com/davidfowl/wirelab/actions/runs/53174723635) | `414bd9ac362e2a815fad3e15d652c7db600f468a5321d931dd86c64c22cceafe` | 2027-01-15 17:58 |

## Restore the six files privately

**The first result expires on January 15 at 08:06 UTC.** Before then
have a reviewer approve a private destination for all six original ZIPs,
including the failures. The local restore below tests the copy procedure.
It does not extend GitHub retention. Keep guest output and the archive
out of Git, public storage, Actions logs and issue attachments.

Add the two later ZIPs to the four above using the same download method.
Use an empty private directory outside the checkout for `$private`.
Run in Bash with GNU tar. The fixed order, permissions and timestamps
make the wrapper reproducible without modifying the ZIPs.

```bash
set -euo pipefail
umask 077
files=(18321566346.zip 18345561612.zip 18388774816.zip 18390774970.zip 18392689831.zip 18416831969.zip)
python3 -B -m bench.soak.origin.observer.review --restore "${BUNDLE:?}"
archive="${private:?}/rc10-evidence.tar"
test ! -e "$archive"
tar --format=ustar --mtime=@0 --owner=0 --group=0 --numeric-owner --mode=0600 \
  -cf "$archive" -C "$BUNDLE" "${files[@]}"
```

After copying to the approved destination, retrieve the file into a
fresh directory. Set `archive` to that copy. Check the digest **before**
unpacking. Replay from a checkout with both candidate histories.

```bash
set -euo pipefail
umask 077
digest=ba464af1a43b78ff992e4a7692d1d15d15e63aa422f2f5d6e420d5d1c074736d
echo "$digest  ${archive:?}" | sha256sum --check
restored=$(mktemp -d)
tar -xf "$archive" -C "$restored"
python3 -B -m bench.soak.origin.observer.review --restore "$restored"
python3 -B -m unittest bench.soak.origin.observer.test_review
```

On January 1 the **8,755,200-byte** local archive restored six identical
ZIPs into an empty directory. Codex reviewer `clock_review` matched all
six original digests to Actions and checked the four receipts. Both
application manifests matched. The first rollout still failed the lifetime
counter guard. Both later rollouts replayed and the three diagnostic
summaries matched. The strict receipt recorded exit 1 at ThreadSanitizer
startup with no library. This checks the archived failure without rerunning
the native suite. See [#523](https://github.com/davidfowl/wirelab/issues/523).

An offline copy cannot replace an expired Actions ID in a live workflow.
Review and pin the retrieval change separately. A new build must earn
new evidence.

[Candidate, strict verification and separate-host plan](trials.md)

## How much does a page-table snapshot cost?

[The direct Linux check](local.py) starts the archived RC9, RC10 writer and
a fresh RC9 one at a time. It verifies each archive and staged application
before and after, then checks graceful drain. Each process serves ten batches
on 20 lanes. Each lane offers ten triples per batch, an echo, a 16,385-byte
download and a 65,536-byte upload alternating fixed length and chunked.
Read the status counters and time `smaps_rollup` at idle and between batches.

```bash
source env.sh
DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000 \
  python3 -B -m bench.soak.origin.observer.local "$BUNDLE"
```

[Local readings](local.json) on Linux 6.18.64 and .NET 11.0.1, using the
[archive IDs and hashes above](#replay-the-original-zips). Each row accounts
for 6,000 offers. An initial smoke test stopped at a 503 before Continue.
The counted test kept all refusals separate without retrying them.

| Process | Checked replies | 503 chunked / fixed | Largest sampled RSS (KiB) | Largest difference from VmRSS (KiB) | Slowest read (ms) |
|---|---:|---:|---:|---:|---:|
| First RC9 | 5,882 | 118 / 0 | 54,816 | 8 | 3.38 |
| RC10 writer | 5,890 | 108 / 2 | 51,484 | 28 | 2.91 |
| Fresh RC9 | 5,909 | 85 / 6 | 51,296 | 24 | 2.70 |

The 33 reads took 57.42 ms in total, averaging 1.74 ms. This measures
wall time for the extra file read. The two sources are sampled sequentially.
The difference can include real changes. This shared host had no dedicated
origin leaf, no nginx, no scheduled arrivals and no overlapping generations.
The numbers qualify neither performance nor production memory.

The [optional Azure recording](../../../../scripts/azure/#rollout-rss-diagnostics)
uses the same reader inside each existing rollout sample. Its cost counts
against the actual switch schedule. Keep those trials separate from
uninstrumented runs.

## What survives an observer failure during steady traffic?

In [RC12's 100/s run](../../../../evidence/server_build/d51511ae/resources/)
reading 11 showed a falling VmHWM. Traffic continued for eight more
minutes without a resource record. A later observation cannot recover
those missing data.

**Decision for #4, 2 January 2027.** For RC12 on one host at 100 or
200 requests/s, the [planner](../split/host.py) now writes
`rss_policy: rc12-sampled-rss-v1` before traffic. The plan digest binds
the readings and traffic to that choice. A fall in Linux’s estimated
VmHWM alone is diagnostic. The limits stay the same.

| Measurement | Required for a complete observation |
|---|---|
| Process | All 43 scheduled readings and the closing reading after recovery must include a timed, positive `smaps_rollup` RSS. Every snapshot and every reported VmHWM must be at most 176 MiB. VmRSS cannot exceed VmHWM in the same status read. |
| Group | The dedicated cgroup’s lifetime peak must stay at or below 384 MiB. A decreasing peak, pressure event or change in identity still invalidates the record. |
| Cost | Page-table walks count against the existing sampling deadlines. CPU counters must still increase or stay level. |

For example, 160,184 → 160,168 KiB records a 16 KiB decrease.
180,225 → 180,209 KiB also records a 16 KiB decrease and **fails**
because the first reading exceeded 180,224 KiB. The [joined replay](../trial.py)
retains the last raw value, the largest reported HWM, the largest
page-table RSS and all decreases in order. It never changes a sample.
The resource-only CLI cannot check recovery. Use
`python3 -B -m evidence.server_build.trial --replay` with the original
plan, traffic, samples and selected archive.

A brief process spike between snapshots could go unreported by Linux.
The cgroup still bounds its own lifetime charge. Neither measure proves
the exact lifetime process RSS. The cost on D4s v7 remains unmeasured.
Plans without this policy, other candidates, rollouts and separate-host
trials retain their existing checks. A clean shared-host observation
still cannot qualify a separate-host service tier.

[Simulated capture](../test_resources.py) covers repeated decreases,
including the fall at reading 11. [Joined replay](../split/test_local.py)
checks the closing reading, missing coverage and one-KiB overruns.
