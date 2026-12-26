# Which bytes count toward a private upload allocation?

A fixed upload declares **16,385 bytes**. The first block holds 8,192
bytes. One more byte is available, but the listener has to choose storage
before copying it. The [policy](../../../../lean/BodyStorage.lean) permits
a private array above 8,192 bytes only when the staged prefix is at least
half the declared size. At this growth point the prefix is one byte short.

[BodyBuffer.Grow](../../../../src/csharp/BodyBuffer.cs) asks
`CanMaterialize(count, fixedLength)`. Passing `count + 1` instead still
passes [the helper proof](../../../../lean/BodyStorageIL.lean). The caller
has changed which question the helper answers.

## Reproduce #177

From the checkout root with the pinned .NET 11 SDK and Lean, run

```sh
source env.sh
dotnet build verification/inspect -c Release
dotnet build tests/library/csharp -c Release
python evidence/check-body-storage.py
python -m tests.server.admission.grow_call.controls
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll body-lifetime
```

[The check](../../../../evidence/check-body-storage.py) uses both compiled
methods from the selected Release DLL. [The controls](controls.py) build
seven private libraries. Each must pass the helper proof. The five Grow
changes below must fail the caller check. The Append change described
below must fail the allocation check.

| Change confined to Grow | What the caller check must distinguish |
| --- | --- |
| Count the incoming byte | `count + 1` instead of `count` |
| Read the tail's used length | Same instruction, different field token |
| Increase the declared length | Wrong second helper argument |
| Negate the result | Opposite branch to the rental path |
| Increase the private capacity | Correct decision, wrong allocation size |

[The allocation check](Boundary.cs) exercises the stock and first altered
DLLs with one span and with a split just before the first block fills.
Before calling Retain it examines ownership, capacity and content.
Reading Written at this point would itself combine multiple blocks.
Each DLL has 20 small checks including complete bodies and partial prefixes.
These are observations after appending byte 8,193.

| Declared | Stock | Count plus one |
| ---: | --- | --- |
| 8,193 | Private | Pooled, since the argument equals the declaration |
| 16,384 | Private | Private |
| 16,385 and 16,386 | Pooled | Private |
| 16,387 | Pooled | Pooled |

Retain must preserve the exact prefix, reuse an existing private array
and replace pooled staging storage. The test checks the actual 8,192-byte
rentals on this runtime. ArrayPool generally permits larger blocks.

Reviewer replay151 found a different escape at f9f2d2a. Changing Append
to call `Grow(Math.Min(fixedLength, MaxBlockBytes))` left the two proved
methods intact. A further test now appends 65,537 of 131,073 bytes. The
original still has a pooled 65,536-byte tail. The changed caller owns a
131,072-byte array and cannot finish the last byte. The test checks both
ownership at the split and the retained bytes after completion.

## Where the proof stops

[The inspector](Program.cs) resolves metadata references to known members
before replacing each token with a four-byte tag. The [decoder](DecodeGrow.lean)
matches the 49-byte prefix through the private return, including the two
short jumps to offset 27 and the jump to offset 49 on refusal. The inspector
checks the entire remaining instruction sequence against the expected rental
path. A changed compiler layout needs review.

[Grow.refines](Grow.lean) composes that prefix with the helper theorem for
all nonnegative counts and declarations through 16 MiB. It distinguishes
an attempt to grow an already owned body, a request to materialize the
declared capacity and entry to the rental path. Grow.control demonstrates
the count-plus-one counterexample with the same helper.

This is a small decoder for specific instructions. We trust reflection,
metadata resolution, the interpretation of those instructions, the pinned
rental suffix and the runtime. We assume single ownership and that count
already describes the staged prefix. The proof does not follow Append's
writes to count, execute the allocator, prove the copy implementation or
establish a process memory ceiling.
