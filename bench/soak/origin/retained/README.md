[Small origin behind nginx](../) / [#487](https://github.com/davidfowl/wirelab/issues/487)

# Which requests did nginx see?

**All 1,472 steady attempts matched. All three workloads failed.**
The clients missed 328 of 1,800 scheduled starts. A lane still had
work outstanding on 170 of those turns. On the other 158 it was free
by the deadline but made its start decision too late.

| Origin | Checked | Refused | Busy skips | Late skips | Scheduled to checked p99 |
|---|---:|---:|---:|---:|---:|
| [C#](csharp.jsonl) | 403 | 3 | 121 | 73 | 690.49 ms |
| [Blood](blood.jsonl) | 523 | 1 | 39 | 37 | 318.90 ms |
| [Native Rattle](rattle.jsonl) | 542 | 0 | 10 | 48 | 192.77 ms |

The [previous Rattle run](../recovery/) counted 497 attempts and 495
log entries. The totals cannot explain the difference. This time the driver kept the access log
open through worker exit. The second line of each record includes the
final log and the expected origin port. [Replay](../continuous.py)
checks each offer ID, method, path, admission result, upstream address
and both statuses, in any completion order. Codex reviewer
`retained_check` independently reconstructed all 1,472 expected lines
from the schedules and matched them with no missing or duplicate IDs.

## What happened after a refusal?

The [driver](../proxied.py) now retires the connection on a checked
upload refusal. The next scheduled request on the same lane succeeded
in all four cases. C# refused offers 112, 113 and 114 and checked
132, 133 and 134. Blood refused 75 and checked 95. Rattle had no steady
refusal, so this run cannot explain the earlier two incomplete reads.
The log has no connection ID. The [offline test](../test_proxied.py)
checks the new dial and absence of a POST replay. The driver checks
body bytes. Neither establishes durable application effects.

**Why keep individual lines?** Moving a refusal from upload 17 to 37
on the same lane preserved every count in a [control](../test_continuous.py).
The original replay accepted it. The updated check rejects the wrong
status for offer 17. It also rejects replacing a missing line with a
duplicate even when the total stays the same.

## Replay without traffic

```sh
python3 -B -m unittest bench.soak.origin.test_attempts bench.soak.origin.test_continuous bench.soak.origin.test_proxied
python3 -B -m bench.soak.origin.continuous bench/soak/origin/retained/csharp.jsonl --rate 200
```

Expect exit 1 for each saved run, including Blood and Rattle. Exit 2
means the evidence could not be reconciled. The [driver exits](status.txt)
are separate. All three recovered within 1.18 seconds of scheduled cutoff
and returned the full 32 MiB of credit.

On 30 December 2026 the [driver at 6d984ff6](https://github.com/davidfowl/wirelab/commit/6d984ff6986b65c038c3324903c3e967ad34f559)
ran the [three-second command](../mixed/#repeat-one-window) once per
[earlier load app](../slots/SHA256SUMS). Hashes matched before and after.
Each app had 64 connection slots. Two nginx 1.31.12 workers, the driver
and the origin shared CPUs 0 and 1 on private loopback. These measurements
cannot rank implementations or qualify the four-vCPU origin. The Rattle
binary predates [#478](https://github.com/davidfowl/wirelab/issues/478).
