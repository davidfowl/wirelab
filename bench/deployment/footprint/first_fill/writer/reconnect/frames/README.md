# What does the first byte cost?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Previous Native AOT study](../idle/) · [Process memory breakdown](../../../../ledger/)

After a complete GET, most of the 1,000 connections were waiting
without an input array. After just the **G** of the next GET, the
stock .NET 11 server held **two 8 KiB arrays per connection**. One
receives the next read. The other keeps the unfinished line.

A [private change](scratch/edit.py) to the second rental saved **7.57 MiB**
across 1,000 short fragments. The saving went away at byte 257.
Keep the shipping reader. The change still needs a compiled proof
link and a reliable CPU comparison. It also leaves the common case
of complete requests on idle sockets largely untouched.

## When are the buffers actually gone?

The [shipping reader](https://github.com/davidfowl/wirelab/blob/90329ad4/src/csharp/Wire.cs#L60-L114)
returns its buffers when a zero-byte readiness wait suspends. A ready
socket moves on to a read with a destination. An idle slot alone does
not tell us which read is pending. We inspected the pending destination,
slot, exchange flag and distinct socket for every connection.

**The zero-retention check failed in two of ten idle snapshots.**
In one stock and one smaller-buffer launch, 998 peers had an empty
destination and two had a pending 8 KiB read each. All 10,000 idle
peers subsequently completed a GET on their original socket. This
doesn't establish why those reads were pending or how long they lasted.

An earlier pilot stopped at launch eight when the reader saw a nonempty
idle destination. A separate caller-only check saw it too. We excluded
the incomplete series and counted these reads separately in the fresh
series. [Replay](report.py) exits 1 on any such miss.

## Which memory did we save?

The [second series](scratch.jsonl) uses two orders, stock then scratch
and the reverse. Each row shows how much of request two arrived before
we stopped sending. The field widths include `X:` and omit CRLF. The
reader has already consumed the request line and Host in those cases.

| Pending bytes | Direct bytes per peer, stock → scratch | Stock PSS KiB | Scratch PSS KiB |
| --- | ---: | ---: | ---: |
| None | 0 for an empty wait, 8,216 for each miss | 42,500 / 42,710 | 40,740 / 43,396 |
| G | 16,432 → 8,496 | 53,246 / 54,752 | 52,766 / 50,076 |
| 256-byte field | 16,432 → 8,496 | 48,958 / 59,658 | 33,755 / 34,446 |
| 257-byte field | 16,432 → 16,432 | 41,888 / 42,718 | 47,713 / 41,032 |

Direct bytes include 24 bytes per array on this runtime. They count
nonempty arrays on Wire after two forced collections. The process
columns are Linux proportional set size **before** collection on the
same diagnostic hosts. The number of server GC heaps varied from
one to four. At 257 bytes even the direction of the PSS difference
reversed. The table cannot predict a production memory budget.

[nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L1650-L1759)
can copy an incomplete line into a larger header buffer. Its
[tests](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_header_buffers.t#L129-L156)
check the content survives. We read those sources. Our experiment
keeps the socket window fixed and grows only the saved prefix. It
requests 256 bytes for a short fragment and 8,192 for a longer one.
It copies just the valid prefix before returning the old lease with
clearing enabled. A line that fits the original input still uses
[the buffered path](https://github.com/davidfowl/wirelab/blob/90329ad4/src/csharp/Wire.cs#L149-L215).
The limit stays at 8,192 regardless of the pool bucket.

[Two requests per connection](scratch/lines/) checked all 8,191 legal
widths of that field in three read layouts, including the first request
after reuse and disposal. All 786,432 timed GETs also passed. Warm
allocation tied in all 48 pairs. CPU fell 11.32% in one order and rose
5.53% in the other. A smaller pool lease can leave new allocation unchanged.

### Does growth return the old lease?

A [diagnostic build](scratch/leases.py) uses the existing identity
tracker at just the split-line rent and both returns. It checks after
each two-request connection that no lease survives disposal and that
every return requested clearing. Of **32,256** returns across the
width sweep, **15,872** were replacements. The second request reused
the first request's capacity. In a separate altered build, omitting
only the replacement clear failed at the first growth, a one-byte
prefix of a 257-byte field. No array was missing at that point.
Counting outstanding leases alone would have missed the mistake.
The tracker always clears actual returns, even on the altered build.
Pool internals remain trusted.

## Why did returning normally at EOF cost more per GET?

The [earlier AOT study](../idle/#how-can-less-work-at-close-cost-more-per-get)
saw extra allocation even before peers closed. We checked two possible
implementations of the same idle-close rule from the [comparison with
Kestrel, nginx and Go](../idle/#what-other-servers-taught-us). An empty
read into a positive destination can end an idle session normally.
After a request starts, EOF still takes the existing exception path.

| Reader | Idle continuation | Additional frames after G | Extra allocated B/GET when first / field / both suspend |
| --- | ---: | --- | ---: |
| Stock | Fill 104 B | ReadMore and RequestLine, 96 B each | 0 / 0 / 0 |
| [Carry a flag](../idle/edit.py) | FillCore 112 B | Same | 8 / 8 / 16 |
| [Decide in Session](edit.py) | TryFill 104 B | Same plus Fill 64 B | 0 / 64 / 64 |

The [first series](frames.jsonl) measured objects still present after
collection. Each of the 1,000 chains also had Session (448 B),
RunSessionAsync (112 B) and Serve (160 B). There were 1,024 slot
continuations at 128 B each. The caller variant saved the eight bytes
at the first wait, then paid for a wrapper on a required refill.

The last column comes from [4,718,592 separate controlled GETs](fragment/)
with identical two-piece input and no idle EOF. The allocation deltas
match the frame sizes. These are JIT measurements. They support a
possible explanation for the AOT observation without measuring AOT
objects or establishing a speed ranking.

## What is proved?

* [Caller.lean](Caller.lean) derives the same modeled observations for
  the caller decision as stock, assuming the unread suffix is stable
  across the await. Treating cancellation as EOF fails the model.
* [Growth.lean](scratch/Growth.lean) proves the prefix followed by the
  appended bytes fits and is exact. One growth suffices. This assumes
  valid counts, disjoint leases, successful rents of at least the
  requested size and copying before return. Dropping the last copied
  byte fails at 256 → 257.
* [Compiled checks](compiled.py) pass on stock. Both EOF variants stop
  at HeadEOF and HeadPaths. The new rental changes the ReadMore listing
  at IL offset 139. The original check rejects it. These models alone
  cannot establish that the experimental DLLs implement the proofs.

The next step for the smaller rental is to connect both append sites
and the helper to the prefix proof, then run the paired CPU and
process-memory gates against two stock controls. No shipping files or release thresholds changed.

## Reproduce

Replay the two captures, their negative controls and the stream trials
from the repository root. The default report exits 1 for the recorded
idle misses. Use `--describe` to print them without enforcing that gate.

```bash
source env.sh
fr=bench/deployment/footprint/first_fill/writer/reconnect/frames
fm=bench.deployment.footprint.first_fill.writer.reconnect.frames
python -B -m "$fm.report" --describe
python -B -m unittest "$fm.test_report"
python -B -m "$fm.fragment.run" report "$fr/fragment/trials.csv"
python -B -m "$fm.scratch.lines.report"
lean -DwarningAsError=true "$fr/scratch/Growth.lean"
proof=$(mktemp -d)
cp "$fr/../idle/IdleEOF.lean" "$fr/Caller.lean" "$proof/"
(cd "$proof" && lean -DwarningAsError=true -o IdleEOF.olean IdleEOF.lean &&
 LEAN_PATH=. lean -DwarningAsError=true Caller.lean)
```

Fresh Linux x64 captures used SDK 11.0.101, runtime 11.0.1, four CPUs,
server GC and [90329ad4](https://github.com/davidfowl/wirelab/commit/90329ad4).
Each launch serves 1,000 peers on 1,024 slots. We pause 200 ms after
setup, require 1,000 established sockets before and after inspection,
and check both 1 KiB replies on each connection. All 56,000 GETs passed.
The [reader](Waits.cs) uses the matching runtime and private .NET
layouts. Use only the synthetic local store. Temporary dumps stay in
a private directory and are removed after inspection. The archives
contain aggregate counts and build hashes. Build paths can affect hashes.

```bash
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
work=$(mktemp -d)
bash "$fr/build.sh" "$work"
bash "$fr/scratch/build.sh" "$work"
python -B -m "$fm.consumers" "$work"
python -B -m "$fm.scratch.leases"
taskset -c 0-3 python -B -m "$fm.capture" "$work"
taskset -c 0-3 python -B -m "$fm.capture" "$work" --scratch
python -B -m "$fm.report" "$work" --describe
dotnet build verification/inspect -c Release
# Run these gates separately. Each returned 1 on the recorded experiment.
python -B -m "$fm.compiled" "$work"
python -B -m "$fm.report" "$work"
```

[Consumer checks](consumers.py) exercise the measured DLLs with
EOF schedules, deadline and cancellation cases, 16 concurrent handlers,
reuse and handover. The four-slot control must time out at four handlers.
See [fragment](fragment/) and [field widths](scratch/lines/) for fresh
stream runs with separate binaries.
