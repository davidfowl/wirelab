[Server RC11](../) · [Release limits](../../../../bench/soak/origin/#release-limits) · [RC10's results](../../b9923a21/resources/)

# Does the C# origin stay within its limits?

**All but one: it allocates 5.1% too much memory per reply at 100/s.** The
decision is open until the owner accepts that miss or asks for a fix.
RC10 missed the same limit by 3.8%. David accepted that for RC10, and
[that exception](../../b9923a21/resources/#resource-decision-for-the-private-origin)
does not cover later candidates.

We ran the [workflow](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/origin-recovery.yml) four
times on 1 January 2027, each on a fresh GitHub machine, with the limits,
the scorer and the default array pool as for RC10. The origin had four CPUs,
512 MiB, no swap and a 96 MiB managed heap to itself.

| Check | RC11 | RC10 | Limit |
|---|---:|---:|---:|
| [Ten minutes at 100/s](half/score.json), KiB allocated above payload per reply | **100.93** | **99.65** | 96 |
| [Ten minutes at 200/s](mixed/score.json), the same | 38.80 | 43.91 | 48 |
| Steady requests checked, 100/s and 200/s | 59,911 and 119,912 | 59,906 and 119,854 | 99% |
| Failed or skipped | 0 | 0 | 0 |
| Slowest 1% in the worst half minute, 100/s and 200/s | 26.3 and 22.8 ms | 38.1 and 38.2 ms | 100 ms |
| Peak process memory | 159.4 MiB | 159.0 MiB | 176 MiB |
| Most connections waiting to be accepted | 16 | 21 | 56 |
| [Client waiting behind 64 full slots](waiter.json), from dial with the 250 ms hold | 263 ms | 263 ms | 1,000 ms |
| [20 waves of 32 MiB](waves.json.gz), slowest recovery | 46.5 ms | 40.1 ms | 5,000 ms |
| Peak memory in those waves | 161.3 MiB | 146.8 MiB | 176 MiB |
| Growth of memory at rest across the waves | 3.5% | −0.5% | 10% |

The 89 and 88 steady requests that were not checked were uploads refused
with a 503 while the upload budget was full.

## What exactly missed?

In ten minutes at 100/s the process allocated 23,485,777,816 bytes, of
which 17,293,727,574 were checked upload payload. The rest is
302,559,298 bytes over the allowance. This counts what the collector had
to manage over time. Memory in use stayed below its limit throughout.

Both rates carry the same extra traffic: slow clients, stalled readers,
resets and bursts of uploads. At 100/s that cost is shared by half as many
checked replies, which is why only this rate misses. One run per rate on
different machines cannot tell whether RC11 allocates more than RC10.

## Where do the bytes come from?

**Mostly from uploads, and the overhead mostly from clients that reset.**
We ran the same traffic at 100/s for three minutes on the archived server
with a [sampler](allocation/StartupHook.cs) that .NET loads at startup.
[Its totals](allocation/types.json) by type and size are estimates.

| Allocated | Share | In the allowance? |
|---|---:|---|
| Bodies of the 4 MiB uploads | 78% | Yes, as payload |
| Blocks of 16 to 128 KiB that receive a body as it arrives | 12% | Only bodies of 64 KiB, a small part |
| Bodies of the 300,000 byte uploads | 3% | Yes, as payload |
| Everything else: requests, sockets, timers, text, the sampler | 7% | No |

The receiving blocks come from a pool, and in this traffic many were new.
Only 60,000 replies count in ten minutes, while 182,000 clients start a
request and reset it. Half of those send half of a 300,000 byte upload.
The server must take blocks for them, and no counted reply pays for it.

**What would a fix cost?** The miss is 5% of the overhead and the blocks are
about 60% of it, so the server would have to reuse roughly one more block
in ten. That changes how it owns upload memory, so it needs a new candidate
and every check again. We have since [made that change on main](../../../../bench/csharp/uploads/#does-the-next-burst-find-its-blocks),
after RC11. [A larger shared pool](../../b9923a21/resources/#should-we-keep-more-arrays-in-the-shared-pool)
did not help RC10.

The sampler opened a socket of its own, so the run failed the check that
the socket count returns to its start. The same traffic without it passed.

## What do these runs not show?

nginx and the clients shared the four CPUs with the origin. The delays
are no result for [separate hosts](../../../../bench/soak/origin/split/), which
[#9](https://github.com/davidfowl/wirelab/issues/9) still needs.

## Recompute the results

```sh
python3 -B -m evidence.server_build.d994cb7c.resources.replay
```

This applies [RC10's checks](../../b9923a21/resources/replay.py) to the saved
samples and runs no server. Exit 1 in its output is the measured miss, and
exit 3 means that every local check passed. [The archives](archives.csv)
name the four runs.
