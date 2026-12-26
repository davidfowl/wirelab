# Pay for what the handler uses, once

[Design discussion and source comparisons](https://github.com/davidfowl/wirelab/issues/242).
These .NET 11 experiments start **after validation**. They isolate three
decisions with synthetic inputs. They do not measure a server, change its
parser, or establish native Blood or Rattle performance.

## Proposed API boundaries

1. The protocol layer validates every field once, enforces limits and
   refusal timing, and owns framing, authority and connection decisions.
   Preserve ordered occurrences and distinguish absent from empty.
2. A synchronous callback can borrow a read-only head. Let callers keep
   the result of a lookup as a scoped view. Keep a small set of existing
   parser decisions directly accessible. Do not build a dictionary for
   every message. If the input spans recycled buffers, stage needed bytes
   in stable storage before lending a view.
3. Before suspension, copy a selected value, project several into a compact
   owner, or take an independent snapshot. Never let a pooled view escape.
   Existing handlers that retain whole messages keep the owned API. Keep
   streaming bodies separate and publish trailers only after completion.
4. A prepared reply can reuse immutable validated application fields. The
   writer still decides the status-specific rules, body suppression,
   framing, Date and connection state on each send. Application routing
   and fixture behavior stay outside the protocol layer.

Illustrative C# pseudocode for one known, single-valued application field.
The scoped API would enforce the lifetime. The ID would be registered
once at startup. A real API also needs ordered enumeration for duplicates.

```csharp
static Decision Select(scoped HeadView head)
{
    if (head.Path.SequenceEqual("/health"u8)) return Decision.Send(Health);
    if (!head.TryGetSingle(TraceId, out var trace)) return Decision.Reject();
    return Decision.ContinueWith(trace.Copy()); // only this value escapes
}
```

A synchronous handler can finish without a copy. A continuation owns
what it needs across awaits. Measure registration, dispatch, descriptor
storage and promotion before adding such a public API.

## What the probes found

Median process CPU in ns per operation on a shared Linux x64 machine.
Each sample is a batch average. All tables show six-round medians.
The repeats overlap other work. Small differences are inconclusive.

### Access a known field

[Lookup](Lookup.cs) starts with an existing array of 12-byte descriptors
and contiguous bytes. It tests the first occurrence of one known ID,
deliberately at the end. The projection traverses all descriptors once,
separately from validation. The other paths call a non-inlined search.
The cache is one local variable. No mode allocates in the timed loop.

| 32 fields | Scan every time | Save first lookup | Preselect |
|---|---:|---:|---:|
| No reads | 4 | 4 | 36 |
| One read | 34 | 36 | 35 |
| Eight reads | 252 | 44 | 43 |
| Eight reads, repeat | 165 | 37 | 42 |

Keep a view when using a field repeatedly. A dedicated slot can win for
small messages (four fields, one read, 7 vs 20 ns), but this includes
a call boundary and the benchmark does not price the parser or ID mapping.
The fixture only has nonempty hits. Never use length as an absence test
in production. Test misses, duplicates and empty fields before choosing an
index. [Samples](lookup.csv) and [repeat](lookup-repeat.csv).

### Keep data after the handler

[Retention](Retention.cs) keeps one or 32 fixed 16-byte values. In the
first three modes a full copy is made first. Direct projection instead
starts with borrowed bytes and known offsets. The common array of
retention handles is excluded. Live bytes are approximate heap deltas
after collection across 2,048 messages. CPU uses a 32-message ring.

| 8 KiB input | Allocated B | Live B | CPU ns |
|---|---:|---:|---:|
| Own block and slice one | 8,216 | 8,216 | 1,105 |
| Own block then copy one | 8,256 | 40 | 1,277 |
| Copy one directly | 40 | 40 | 21 |
| Own block and slice 32 | 8,216 | 8,216 | 1,102 |
| Own block then copy 32 separately | 9,496 | 1,280 | 1,871 |
| Own block then pack 32 | 8,752 | 536 | 1,895 |
| Pack 32 directly | 536 | 534 | 403 |

Avoid first owning everything if the selection is known. When the head
is already owned, slicing avoids extra copying but pins its lifetime.
With 1 KiB and 32 values, slicing vs direct packing was 405 vs 376 ns,
then 424 vs 433 ns. Memory still favored packing. Fixed sizes favor
direct packing. Variable lengths require additional metadata or passes.
[Samples](retention.csv) and [repeat](retention-repeat.csv).

### Reuse a response

[Replies](Replies.cs) checks complete bytes for both suffixes and checksums
during timing. All modes allocate zero managed bytes per timed operation.
For 32 fields the CPU medians were 164 ns assembling preencoded lines,
40 ns copying a prepared prefix into staging, and 24 ns sending the
prefix and suffix straight to a copying memory sink. With no application
fields they were 25, 22 and 16 ns. Preparation and storage are excluded.
Two spans in memory say nothing about the cost of extra socket writes,
partial writes or TLS. [Samples](replies.csv).

## Reproduce

From the repository root with SDK 11.0.101 and a writable .NET home,
run each file separately. Keep the CSV output outside the checkout.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 DOTNET_TieredCompilation=0
for name in Lookup Retention Replies; do
  dotnet run --file "bench/representations/layouts/$name.cs" -c Release
done
```

Lookup and Replies rotate order across six rounds of two million
operations. Retention reverses order with 131,072 saves per sample.
Its repeat used the same C# body in a net11.0 console project.
For each combination of inputs and mode, take the median of the six
CPU values. Compare allocation and live bytes separately. The next test
is a matched end-to-end run with mixed field positions, actual validation,
body consumption, output checks and retained objects under load.
