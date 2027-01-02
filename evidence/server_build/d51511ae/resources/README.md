[RC12](../) · [Release limits](../../../../bench/soak/origin/#release-limits) · [Resource gate #4](https://github.com/davidfowl/wirelab/issues/4)

# Why was the first RC12 resource run incomplete?

[The subsequent Azure measurements](azure/) resolved the allocation
question and found a separate quiet memory miss. The first run below
remains incomplete.

**Original result.** [The first Azure trial](https://github.com/davidfowl/wirelab/actions/runs/53237308885)
completed ten minutes of traffic at 100 requests/s. The resource observer
stopped after two minutes. Its failure prevented the final allocation
reading, so we cannot compare RC12 with the 96 KiB limit per checked reply.
We stopped the batch here. No retry, 200/s, waiter or upload waves followed.

| From the original [traffic record](half/traffic.jsonl.gz) | Result |
|---|---:|
| Checked replies | 59,974 of 60,000 |
| Explicit upload refusals | 26 |
| Failed, skipped or unattempted | 0 |
| Worst 30-second window p99, scheduled start to checked reply | 21.13 ms |
| Most waiting for accept, across 1,440 observations | 12 |
| Maximum open descriptors | 80 |
| Listen drops and overflows | 0 |

All 20 windows met the traffic limits. The load generator, nginx and
origin shared one D4s v7. These timings cannot qualify the separate-host
service tiers. The origin had four CPUs, 512 MiB with no swap, a 96 MiB
managed heap and 64 connection slots.

## What ended the observation?

In the [last two raw readings](half/samples.jsonl#L11-L12) around 120 s,
Linux reported both VmRSS and VmHWM falling from 160,184 to 160,168 KiB.
The PID, process start time, listener and cgroup inode stayed the same.
The group peak stayed at 161,177,600 bytes. There were no pressure events
in the retained samples. We have 11 of 43 process readings. Neither peak
covers the full run.

A lifetime maximum cannot fall. [Linux documents the estimates as
inaccurate](https://man7.org/linux/man-pages/man5/proc_pid_status.5.html).
The [strict observer](../../../../bench/soak/origin/resources.py)
flushed reading 11, then rejected it. The [traffic driver](https://github.com/davidfowl/wirelab/blob/7745e3c33a9811511832918b616466c4e19dc573/bench/soak/origin/split/host.py#L165-L193)
learned of the failure when joining the observer after traffic. It left
the allocation counter at its opening reading and never recorded final
outcome totals or a confirmed drain. The [guest receipt](half/receipt)
records exit 1 and the [observer](half/exit.txt) exit 2. No score was produced.

For future shared-host runs, the [driver](../../../../bench/soak/origin/split/host.py)
takes one diagnostic allocation reading if traffic completes and the
observer fails on exit. It saves that reading separately and propagates
the original failure. This cannot recover the missing reading from this
trial. The [regression test](../../../../bench/soak/origin/split/test_local.py)
also covers a failed counter read.

## Reproduce the rejection

```bash
python3 -B -m evidence.server_build.d51511ae.resources.replay
```

Exit zero reproduces the failed observation. The [replay](replay.py)
checks the plan, the counter decrease and the traffic independently.
It reconciles the raw nginx log with each scheduled turn. Codex
`clock_review` independently replayed the original archive and verified
the application ZIP. The [machine](half/machine.txt), [plan](half/plan.json),
receipts and samples are unchanged. Traffic is compressed losslessly.
The collection archive also contains the guest log.

| Input or result | SHA-256 |
|---|---|
| [C# load app 18424282607](../archives.csv) | `c9e1e99f5d1e491fb73fd7af729dd64a90eabc03e5d1f37392ce401e260fc245` |
| nginx | `a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140` |
| [Actions ZIP 18440289526](https://github.com/davidfowl/wirelab/actions/runs/53237308885/artifacts/18440289526) | `232f486b3872f154297300612b811ee5bd4a06d06c6b508b7b226f6e7d10cf73` |
| [Collected results.tgz](https://github.com/davidfowl/wirelab/actions/runs/53237308885/job/164865523465) | `fb7fd99b39580dab935b040a2abee25f0c73c5e8bae0b4e8dd14b0ac0e33c88d` |

The [cleanup job](https://github.com/davidfowl/wirelab/actions/runs/53237308885/job/164869264009)
confirmed an empty group after removing the lease at 02:59 UTC, 2 January 2027.

<details><summary>Original dispatch, recorded for provenance only</summary>

This was the only paid attempt. A fresh run needs its own approval.

```bash
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main \
  -f mode=recovery -f workload=half \
  -f revision=d51511ae8699eb29d245fb567d4023be4c765568 \
  -f reviewed_sha=7745e3c33a9811511832918b616466c4e19dc573 -f provision=true
```

</details>
