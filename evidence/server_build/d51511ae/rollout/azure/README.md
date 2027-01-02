# RC12 promotion and rollback on systemd

**The managed rehearsal failed the memory observer.** All 144,000
scheduled requests checked out through nginx. We have a failed guest
receipt and no service trace, so this cannot qualify operations.

## What did the observer reject?

[Run 53313628095](https://github.com/davidfowl/wirelab/actions/runs/53313628095)
used a single D4s v7. Traffic ran for 720 seconds at 200 requests per
second. The schedule called for promotion at 30 seconds and rollback at
660. RC11 was the rehearsal partner on both sides of RC12. Its 100/s
allocation miss still needs a separate fallback decision.

- Replaying the [traffic](managed-rc12/service/traffic.json.gz) matched
  all 24 windows, attempts by generation and server outcomes. The
  [record](managed-rc12/service/report.json) shows three drains, both
  held uploads and restoration of 32 MiB of credit. The helper lost its
  acknowledgement on rollback as intended. Both worker retirement
  traces passed Vigil.
- At sample index 24, RC12's reported lifetime peak dropped from
  72,360 to 72,304 KiB. The process and cgroup identities matched.
  The cgroup peak rose from 42,536,960 to 42,586,112 bytes.
  [Linux describes VmHWM as inaccurate](https://man7.org/linux/man-pages/man5/proc_pid_status.5.html).
  The original observer and the service lifetime check reject the
  decrease. We cannot recover the actual process peak from these data.
- The [guest](managed-rc12/receipt) returned 1 and its cleanup returned
  0. This failure is separate from the quiet memory growth measured
  with repeated 4 MiB uploads in [the recovery trial](https://github.com/davidfowl/wirelab/issues/4#issuecomment-8308217787).

## Replay the failed record

Run from the checkout root. The first two commands **exit 1**. The
diagnostic checks the original failure and independently replays
traffic using the unmodified samples. Neither can replace a successful
service rehearsal.

```bash
source env.sh
base=evidence/server_build/d51511ae/rollout/azure
out="$base/managed-rc12/service"
python3 -B -m scripts.origin.rollout --rc12 --replay "$out"
PYTHONPATH=. python3 -B "$base/managed.py"
vigil/bin/vigil judge spec/vigil/worker_retirement.vigil "$out/switches.trace" --unit ms
```

## What happened with a full queue?

**[Run 53316014737](https://github.com/davidfowl/wirelab/actions/runs/53316014737)
also failed.** On the first RC11 service the primary and service
readings for the first held request gave 40,672 and 40,664 KiB.
The 8 KiB decrease occurred at the same process and group identity.
The group peak remained 11,137,024 bytes. The guest lifetime check
rejected this observation. The regular replay preserves the failed
capture. There is no queue trace to judge.

The [original record](queue-rc12/service/queue.json) still lets us check
the routing and queue outcomes. The fresh RC11 service filled 64 slots,
then answered all 1,024 direct requests in 145.01 ms from vacancy. These
requests bypassed nginx. The four nginx probes and the reserved upload
credit also reconciled. This does not qualify a production fallback.

Both commands below **exit 1** on the failed record. The second also
checks the underlying lifetime failure.

```bash
base=evidence/server_build/d51511ae/rollout/azure
python3 -B -m scripts.origin.queued_switch --rc12 --replay "$base/queue-rc12/service/queue.json"
PYTHONPATH=. python3 -B "$base/queued.py"
```

## Which inputs ran?

Controller `0cc6dc3365875db52e636f2a6ec1256f8db4732f`, one Standard_D4s_v7
at a time, .NET 11.0.1, nginx 1.31.12. Each command ran once, with the
first teardown verified before the second dispatch.

```bash
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main -f mode=rollout -f workload=managed-rc12 -f reviewed_sha=0cc6dc3365875db52e636f2a6ec1256f8db4732f -f provision=true
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main -f mode=rollout -f workload=queue-rc12 -f reviewed_sha=0cc6dc3365875db52e636f2a6ec1256f8db4732f -f provision=true
```

| Input | SHA-256 |
|---|---|
| [RC11 load archive](../../../d994cb7c/archives.csv) | `90610671d7a6725ff8dad18bafe33673db1eddc4dec5d4528f1e51a9478e111d` |
| [RC12 load archive](../../archives.csv) | `c9e1e99f5d1e491fb73fd7af729dd64a90eabc03e5d1f37392ce401e260fc245` |
| nginx | `a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140` |

[Managed](managed-rc12/actions.json) and [queue](queue-rc12/actions.json)
metadata summarize the Actions checks. `outer` is the downloaded ZIP
SHA-256 and `inner` the collected results.tgz SHA-256. Both matched.
The selected files under each service directory are byte-for-byte
copies from those bundles. The guest returned 1 and cleanup returned
0 in both. The [managed](https://github.com/davidfowl/wirelab/actions/runs/53313628095/job/165112423235)
and [queue](https://github.com/davidfowl/wirelab/actions/runs/53316014737/job/165115722119)
teardown jobs confirmed an empty resource group and removal of the lease.
