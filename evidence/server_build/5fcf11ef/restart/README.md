[RC9](../) · [Operations #10](https://github.com/davidfowl/wirelab/issues/10)

# What survived a restart or version change?

**The C# application passed the short checks. Keep operations open.**
All checks used verified [load archives](../archives.csv) and nginx
1.31.12 in private Linux loopback namespaces on 31 December 2026.

| Check | What the client saw | What the observer could confirm |
|---|---|---|
| [Bind a second copy](dotnet.json) | POST 1 completed with 200. | The challenger reported address in use and exited by SIGABRT. The original listener kept its inode. |
| [Kill the first process](dotnet.json) | POST 2 received 502 with no retry. | One byte was still withheld. nginx recorded one upstream attempt. |
| [Start RC9 again](dotnet.json) | POST 3 completed with 200. | A new listener served the same port with 32 MiB free. The process drained with three completions including two credit queries. |
| [RC6 to RC9](../forward/dotnet.json) and [RC9 to RC6](../rollback/dotnet.json) | All 112 uploads completed in each direction. | Both old nginx workers retired. Each run recorded 115 requests and returned all credit on the replacement. |

From confirmed exit to the observed 502 took 2.42 ms. The replacement
had full credit by 368.34 ms and the new POST was checked at 381.69 ms.
These times include observer scheduling. The supervisor waited for the
502 before restarting. This one run cannot establish an outage bound
or whether a handler performed a durable action.

## Can we tell where a 503 came from?

In the [capacity check](../interop/edge/dotnet.json) nginx held 56 uploads,
refused request 57 and admitted a GET after one release. In a separate
[counter check](../outcomes/refusals-dotnet.json), a local 503 counted
as zero overloads at the origin. Its 70 completions included 13 credit
queries. When eight unfinished uploads held 4 MiB each at the origin,
the origin counted one overload and 14 completions. A fresh request
succeeded after release in both cases. These totals were read at drain.

## What still needs evidence?

The version changes used two-byte uploads and the shared capacity
template. One new upload competed with 55 old ones. The old listener
stopped accepting while those uploads completed. We filled the replacement
again after drain. Outcome counters were off for compatibility with RC6.
Codex reviewer `review24` independently checked the archive identities and
all five summaries offline.

**RC6 is a rehearsal partner.** The next qualifying run needs an approved
fallback, the intended supervisor and sustained arrivals. Check the
original clients, application effects and both processes' resources
during overlap. Preserve the [earlier skipped offers](../../97696b55/rollout/).

## Replay the checks

The [restart driver](../../97696b55/restart/check.py) now accepts
`--records evidence/server_build/5fcf11ef` and
`--revision 5fcf11ef45df59f7a0766c916a72c66eeee419c3` in the
[loopback procedure](../../97696b55/restart/#how-is-the-result-checked).
Use the same inputs with the [refusal driver](../../97696b55/outcomes/refusals.py).
For [both version changes](../../#how-do-we-check-a-change-of-release),
use [RC6](../../1b9c934e/archives.csv) opposite RC9. We used CPUs 0–1
for restart and refusal checks and CPUs 3–4 for capacity and swaps.

The nine [restart marks](origin_restart.trace) and twelve marks per swap
check order only. Moving refill before drain failed in both directions.
The live drivers check bytes and routing. The replays cannot recover
the original access logs.

```sh
python3 -B -m unittest evidence.server_build.97696b55.restart.test_restart \
  evidence.server_build.test_edge bench.soak.origin.test_outcomes
records=evidence/server_build/5fcf11ef
vigil/bin/vigil judge spec/vigil/origin_restart.vigil "$records/restart/origin_restart.trace" --unit ms
for direction in forward rollback; do
  vigil/bin/vigil judge spec/vigil/edge_capacity.vigil "$records/$direction/dotnet.trace" --unit ms
done
```
