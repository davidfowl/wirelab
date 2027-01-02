[RC12](../../) · [Original incomplete run](../) · [Limits](../../../../../bench/soak/origin/#release-limits) · [Resource gate](https://github.com/davidfowl/wirelab/issues/4)

# Did reusing upload blocks fix the allocation miss?

**Yes for the two measured rates.** At 100 requests/s the C# process
allocated 31.14 KiB above payload per checked reply. The limit is 96 KiB.
[RC11](../../../d994cb7c/resources/) used 100.93 KiB on a different machine.
Each build has one complete observation per rate. The difference cannot
be attributed entirely to the code change.

## Ten minutes of mixed traffic

| Measurement | [100/s](half/score.json) | [200/s](mixed/score.json) | Limit |
|---|---:|---:|---:|
| Checked steady replies | 59,966 of 60,000 | 119,953 of 120,000 | ≥99% |
| Explicit 503s on steady uploads | 34 | 47 | ≤1% |
| Failed, skipped or unattempted steady offers | 0 | 0 | 0 |
| KiB allocated above payload per checked reply | 31.14 | 18.11 | 96 / 48 |
| Generator start lag p99, ms | 11.94 | 10.76 | reported separately |
| Worst 30-second window p99, ms | 22.20 | 22.57 | 100 |
| Largest upper bound on CPU seconds in a 30-second window | 40.93 | 41.47 | 90 |
| Largest page-table RSS snapshot, MiB | 149.93 | 147.30 | 176 |
| Largest reported VmHWM, MiB | 156.35 | 158.16 | 176 |
| Lifetime cgroup charge peak, MiB | 155.93 | 156.94 | 384 |
| Maximum waiting for accept | 7 | 12 | 56 |
| Open descriptors at peak | 81 | 82 | 448 |
| Time from cutoff to recovery, ms | 517.16 | 550.59 | 5,000 |

The request counts cover scheduled traffic through nginx. Separate upload
bursts, resets and stalled readers ran alongside it. The server's outcome
totals include those intentional interruptions. Both runs drained.
There were no listen drops, overflows or memory pressure events.

[Allocation](../../../../../bench/soak/origin/split/allocation.py) counts
managed bytes over time. For example, at 100/s we measured 19,494,291,576
allocated bytes and deducted 17,582,385,663 bytes of checked upload
payload, including burst traffic. Dividing by 59,966 checked steady
replies gives 31.14 KiB. Resident memory measures something different.

The [new observation rule](../../../../../bench/soak/origin/observer/#what-survives-an-observer-failure-during-steady-traffic)
was pinned before launch. Both runs recorded all 43 readings plus recovery.
Neither had a falling VmHWM. Both also pass the earlier monotonicity check.
A short process spike between readings can still escape observation.
The group peak covers the full lifetime of the dedicated cgroup.

## Did the waiting client get a reply?

[Yes](waiter/waiter.json). With all 64 slots occupied, the direct GET
finished 260.92 ms after dialing, including the 250 ms hold. From
release, the GET took 10.36 ms and the upload took 9.19 ms. The
deadline is one second. This check goes directly to the origin so nginx
cannot answer for it or enforce its lower admission limit.

## What failed in the upload waves?

**Two different checks matter.** All [20 waves](recovery/waves.json.gz)
finished on schedule. The slowest recovery took 45.28 ms against a
5,000 ms limit. The origin drained. The [guest exited 1](recovery/receipt).

1. At reading 9 the reported process peak fell from 137,768 to 137,684 KiB.
   The PID, start time and group stayed the same. The cgroup peak rose.
   The [wave observer](../../../97696b55/resources/check.py) still requires
   monotonic VmHWM, so the original replay rejected this record.
2. The validator stopped before checking [quiet growth](../../../97696b55/resources/level/repeat.py).
   Evaluating that formula separately on the unchanged readings gives
   **14.49%** against **10%**. The first ten waves peaked at 139,472 KiB
   at rest. The last ten peaked at 159,688 KiB in wave 13. This is
   6.12 MiB over the allowed second-half maximum.

At the end, quiet RSS was back down to 137,896 KiB. The absolute process
and group peaks remained inside budget. This record cannot establish a
leak or tell us how much memory the pool retained. Changing only the
peak accounting would leave the quiet growth miss.

## What did we accept?

On 2 January 2027 David accepted the observed resting memory behavior
for this RC12 private C# origin. The 14.49% comparison remains in the
record. Every wave restored capacity. The [longer local comparison](../../../../../bench/soak/origin/retention/)
showed no continuing rise in C# resting memory. [GC measurements](gc/)
also showed that much of the memory was reclaimable in one local
process. Neither local experiment measured the Azure heap.

Track further reductions in [#296](https://github.com/davidfowl/wirelab/issues/296).
The [resource gate](https://github.com/davidfowl/wirelab/issues/4)
still covers leaks, overload survival, hard ceilings and recovery.
The independent VmHWM failure remains for review. This decision
does not change the scorer, qualify another build or approve release.

## Reproduce the decisions

From the repository root, run the following offline.

```sh
python3 -B -m evidence.server_build.d51511ae.resources.azure.replay
```

Exit zero reproduces three successes and the rejection. The [replay](replay.py)
binds the load manifest, proxy, plan and guest receipt, checks the two saved
scores, and recomputes the waiter result and both wave findings. Agent
`rc12_azure_review` separately checked the original archives and measurements.
A release decision still needs reviewer approval.

## Trial record

Each run on 2 January 2027 used a fresh D4s v7 with four vCPUs, 512 MiB
for the origin, no swap, and a 96 MiB GC heap limit. The origin, nginx and
traffic driver shared the machine. These measurements do not qualify
[separate-host performance](https://github.com/davidfowl/wirelab/issues/9).

| Workload | Run | Checked cleanup |
|---|---|---|
| 100/s | [53298352986](https://github.com/davidfowl/wirelab/actions/runs/53298352986) | [Empty](https://github.com/davidfowl/wirelab/actions/runs/53298352986/job/165063409749) |
| 200/s | [53300345943](https://github.com/davidfowl/wirelab/actions/runs/53300345943) | [Empty](https://github.com/davidfowl/wirelab/actions/runs/53300345943/job/165069749594) |
| Waiter | [53302314084](https://github.com/davidfowl/wirelab/actions/runs/53302314084) | [Empty](https://github.com/davidfowl/wirelab/actions/runs/53302314084/job/165072529236) |
| Waves | [53303268663](https://github.com/davidfowl/wirelab/actions/runs/53303268663) | [Empty](https://github.com/davidfowl/wirelab/actions/runs/53303268663/job/165078983332) |

[Archive digests](archives.csv) cover the downloaded Actions ZIPs and
the original results.tgz files. [Input 18424282607](../../archives.csv)
has SHA-256 `c9e1e99f5d1e491fb73fd7af729dd64a90eabc03e5d1f37392ce401e260fc245`.
The nginx digest is `a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140`.
Traffic and wave logs here are compressed losslessly.

<details><summary>Historical dispatch command, one per workload</summary>

Paid launches require a separately approved batch. The four values
of `workload` were `half`, `mixed`, `waiter` and `recovery`, in order.

```bash
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main \
  -f mode=recovery -f workload="${workload:?}" \
  -f revision=d51511ae8699eb29d245fb567d4023be4c765568 \
  -f reviewed_sha=0cc6dc3365875db52e636f2a6ec1256f8db4732f -f provision=true
```

</details>
