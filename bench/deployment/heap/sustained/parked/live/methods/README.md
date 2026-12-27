# Which method keeps 448 bytes while the peer is idle?

**Session.** We followed .NET 11 runtime async continuations in the
[public store](https://github.com/davidfowl/wirelab/tree/5a9b73d4/comparison/boundary/csharp).
The [earlier graphs](../) showed the sizes. A second diagnostic can
also identify the suspended method and the caller that resumes next.

| Suspended method | Bytes each | Before, 1,000 peers | After, 1,000 peers | After disconnect, either build |
|---|---:|---:|---:|---:|
| Fill | 104 | 1,000 | 1,000 | 0 |
| RequestLine | 96 | 1,000 | 0 | 0 |
| Session | 448 | 1,000 | 1,000 | 0 |
| RunSessionAsync | 112 | 1,000 | 1,000 | 0 |
| Serve | 160 | 1,000 | 1,000 | 0 |
| ConnectionSlot | 128 | 1,024 | 1,024 | 1,024 |

The reader followed each link in table order. In the later build,
all 1,000 Fill objects pointed directly to distinct Session objects.
Each chain took **824 bytes**, down from 920, excluding the slot.
The listener keeps the 1,024 slot continuations even after peers leave.
Their 131,072 bytes are shared capacity. This accounting covers the
named continuation objects only. The objects they refer to have their
own costs.

Session accounts for 54% of the 824 bytes. The [earlier split](../../)
moved processing into another call and shrank the waiting state.
It also changed [first-group latency](../../native/) and the
[proof boundary](../../proof/). These graphs give us a reason to revisit
what the session saves across a wait. They cannot establish the cost
of another call on a busy connection.

## How the reader knows

The first attempt matched the exact CLR type name and missed the
derived layouts. The [reader](../../../../Reader/Continuations.cs) now
looks for the field declared by the runtime continuation base class.
It reads the diagnostic instruction pointer from the resume metadata,
resolves it with ClrMD and follows the Next reference. It rejects
two links to the same selected caller. Only the six known methods in
Http11.dll are named. An outside link can be absent or unrecognized.

The runtime layout is private. We compare the Linux runtime build ID
with the one in the dump before using its metadata. The diagnostic
depends on .NET 11.0.1, the JIT, the matching data access library and
the compiler's local function names. We checked the counts at each
size against the GC graph taken immediately before the heap dump.
The two snapshots are separate. Neither describes Native AOT.

## What did not repeat

The [eight captures](methods.jsonl) agree on the chains in both build
orders. They do **not** repeat every ownership observation from the
[previous two dumps](../owners.jsonl). No Wire input, split line or
output directly referenced an 8 KiB buffer. In each dump the ownership
reader left five to seven of those arrays unclassified. In the first
open sample after the change it found 1,003 socket objects and four
disposed, two more disposed than expected for 1,000 peers and one
listener. That sample fails the earlier socket check. All four closed
samples had 1,002 disposed and zero Wire objects.

A Rattle build was checking its standard library. Once that step
released memory, we repeated all [eight captures](repeat/methods.jsonl)
while the build continued. Every chain matched the first series.
All eight socket counts reconciled and all 8 KiB arrays were in the
observed pool. This was an uncontrolled change in host load. It
cannot explain the earlier discrepancies. The report prints them
separately. Count open descriptors at capture time before inferring
socket lifetime from managed fields.

## Replay and repeat

Replay the aggregates and controls from the repository root.

```bash
pkg=bench.deployment.heap.sustained.parked.live
python -B -m "$pkg.methods.report"
python -B -m unittest "$pkg.methods.test_methods" "$pkg.test_live"
```

The controls swap method names and redirect a caller link while
preserving the size histogram. Another changes the GC histogram
without changing the byte or object total. All must fail validation.

For eight new processes follow the [parent recipe](../#reproduce)
through building the two stores and collecting the first set of graphs.
Use the same private work directory, binaries, CPU set and tools.
Each fresh process serves 20,000 checked GETs after warmup, 160,000
per series. Both series together checked 320,000 GETs. The second pair reverses the order of the two
revisions. Raw process dumps stay in temporary private directories.
To repeat, preserve the first methods.jsonl outside the work directory
and run the same commands again. The capture refuses to overwrite it.

```bash
unshare --user --map-current-user --keep-caps --net python tools/netns.py \
  taskset -c 0-3 python -B -m "$pkg.methods.capture" "$work"
python -B -m "$pkg.methods.report" "$work"
```
