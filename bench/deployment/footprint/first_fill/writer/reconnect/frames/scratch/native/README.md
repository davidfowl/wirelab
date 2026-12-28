# Why keep the current reader?

[Reproduce](commands.md) · [Connection samples](paused.jsonl) · [Paced trials](trials.jsonl) · [What the proof covers](../)

**The smaller buffer saved memory until it grew.** At 256 bytes the
experimental process used less memory than either stock launch in all
six rounds. At 257 it used more than both in all six. Ordinary GETs
also missed the memory gate. Keep the [shipping reader](https://github.com/davidfowl/wirelab/blob/90329ad4/src/csharp/Wire.cs#L169-L215).

## One more byte

Each of 1,000 persistent connections read a complete 1 KiB reply, then
sent the next GET in pieces. We paused at least 200 ms after sending
each piece to all clients. The X field starts after a complete request
line and Host. Its width includes `X:` and excludes CRLF. All peers
then completed that request and one more on the same socket. All
54,000 replies matched over 18 launches.

| Last piece sent | Stock MiB | Smaller buffer MiB | Stock repeat MiB | Paired change |
| --- | ---: | ---: | ---: | ---: |
| Warm, between requests | 8.22 | 8.18 | 8.23 | −0.28% |
| G | 20.15 | 16.47 | 20.68 | −19.13% |
| Through byte 256 of X | 20.78 | 16.88 | 21.34 | −19.76% |
| Through byte 257 of X | 20.90 | 25.77 | 21.43 | +22.26% |

These are medians of Linux proportional set size (PSS) for ordinary
Native AOT processes. Each paired percentage is the median of six
changes relative to the mean of the two controls **in that round**.
The same sockets passed through all four samples in order. The last
sample includes the effects of previous reads, rentals and returns.
It is a different workload from [starting at 257 bytes](../../#which-memory-did-we-save)
in a fresh JIT host. Earlier direct array counts can't tell us which
pages stayed resident here. TCP writes can coalesce. We check the
socket count at every pause and the replies, without observing the
instant each server task reaches its next read.

Across the two follow-up GETs per peer, server CPU cost a median
104.46, 96.30 and 101.97 µs per pair respectively. The paired change
ranged from −52.96% to +43.96%. This includes the pauses and work
during them. It does not establish a speed advantage.

## Is 257 always expensive?

We repeated the comparison in [26 more launches](followup.jsonl).
After the warmup, the client sent the exact same prefix through the
257-byte field in one write per socket. Again we withheld CRLF for at
least 200 ms. The 18 ordinary hosts verified another 54,000 GETs.
Median PSS was 25.17 / 25.12 / 25.20 MiB for stock, candidate and
repeat. The paired change was **+1.02%**, ranging from −4.55% to
+3.83%. The earlier 22.26% difference depended on how the field
arrived. Stock also used more memory on the direct send.

Eight diagnostic hosts repeated both layouts in forward and reverse
order. They verified another 24,000 GETs. The table shows managed
allocation from the warm pause to the 257-byte pause, in MiB.

| Prefix delivery | Stock | Smaller buffer |
| --- | ---: | ---: |
| Three writes | 16.456 / 16.486 | 16.732 / 16.733 |
| One write | 16.090 / 16.069 | 16.082 / 16.069 |

Every interval had two generation 0 collections, one generation 1 and
zero generation 2. The extra allocation on the stepped path was about
a quarter MiB across all peers. It cannot by itself account for the
whole process difference. The stepped run also includes two more
pauses and diagnostic samples. The counts do not establish which
resident pages came from pooling, GC or the allocator.

## What if requests arrive promptly?

We ran all six permutations of stock, candidate and the same stock
executable again, with one fresh process per launch. The workload
has 1,024 slots, 1,000 peers, 96 waves 50 ms apart, one warmup and
one final reuse GET per peer. The short requests need no line growth.
Throughput is paced. The per-launch exchange clock starts when a
sender begins the request. Scheduled latency also includes dispatch
and late starts. All CPU values below are process CPU per paced GET.

| Build | Server / client µs | End PSS MiB | GET/s | p99 dispatch / exchange / scheduled ms | Late waves |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stock | 12.39 / 15.83 | 15.21 | 20,141 | 32.18 / 18.72 / 84.52 | 18 / 576 |
| Smaller buffer | 12.90 / 17.29 | 15.28 | 20,145 | 26.34 / 28.33 / 105.39 | 27 / 576 |
| Stock repeat | 13.13 / 17.86 | 15.17 | 20,151 | 34.88 / 21.08 / 93.55 | 20 / 576 |

Each numeric column except late waves is a median of six launch
statistics. The p99s cannot be added. Fifteen of the candidate's
27 late waves took at most 50 ms from release to completion. Those
waves missed the deadline because their release was already late.
The worst candidate launch had a 120.34 ms exchange p99. Retain
those misses even though the paired CPU gate passed.

| Original gate | Paired CPU change | Paired PSS change | Lower PSS than both |
| --- | ---: | ---: | ---: |
| Paced CPU and end PSS | −1.31% | +0.21% | 0 / 6 |
| CPU including setup and PSS after drain | −0.92% | +1.79% | 1 / 6 |

CPU must have a median paired change ≤ 0. PSS must be strictly below
both stock launches every round. Lean and Python agreed on both sets
of decisions. The two stock launches differed by up to 14.48% of
their mean on paced CPU. The candidate's change ranged from −8.45%
to +10.99%. Neither a CPU win nor an absence of regressions follows.

Four **separate** diagnostic launches alternated order. Allocation
was 409.81 and 410.20 B per paced GET for stock, 412.56 and 410.38
for the candidate. After two forced collections with the sockets
open, managed data ranged from 3.03 to 3.05 MiB. Across all 22
launches the client verified 2,156,000 GETs including warmup and
reuse. Lean replayed 2,112 wave decisions. No throttled periods
were recorded in those windows.

## Checks and limits

[Clean builds](build.sh) at [90329ad4](https://github.com/davidfowl/wirelab/commit/90329ad4)
used SDK 11.0.101 and runtime 11.0.1, Linux x64, server GC and runtime
async. The build checks that each measured ordinary host's Native AOT
compiler used the same library bytes as the checked Release DLL.
Build IDs matched the detached symbols for stock
`ae23afa39f5b1745ac5c3d2a3afd1718b611f05c` and candidate
`4237a2ea306dcc1786e7810702dd3c5d19726edc`.

Each ordinary host passed [535 EOF schedules and 45 field and reuse GETs](check.py).
The stream sweep checks field contents. The loopback store checks
responses. These tests don't prove delivery under all schedules.
The [earlier idle misses](../../#when-are-the-buffers-actually-gone)
remain open. None of these measurements qualifies a release.
