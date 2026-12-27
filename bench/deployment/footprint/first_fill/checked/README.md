# Can we still check the first wait after inlining it?

**Yes, for the pinned .NET 11 Release IL with an extra trusted comparison.**
Keep the current library. The [experiment](../) saved about 104 allocated
bytes per GET but [missed the four-sender CPU gate](../paced/).
The [Native AOT replay](native/) matched both timed executables byte
for byte and ran these checks on the DLLs supplied to the native
compiler. Both servers passed 535 EOF cases each on the measured GET.
Native code generation remains trusted.

## Why did the original checks fail?

An idle peer sends no bytes and closes. The server should close silently.
A peer that sends `G` and closes has started a request. That earns a 400.
The first wait belongs outside the line reader that translates EOF into
an incomplete request. The same rule applies after an empty first line.

| Socket input before EOF | Where EOF arrives | Expected result |
| --- | --- | --- |
| Empty | Initial wait | Silent close |
| `\r` | Inside the first line | 400 and close |
| `\r\n` | Wait for the replacement line | Silent close |
| `\r\nG` | Inside the replacement line | 400 and close |

The [private edit](../edit.py) puts one wait directly in the caller.
An extractor looking for an awaited call to `Fill` now sees only the retry.
The caller gains a cancellation filter and direct calls to `Arrive`.
The [original extraction](../extract.py) still reports all three failures.
Accepting the new method names alone would miss a branch that skipped a read.

## What matches?

The [comparison](bridge.py) reads the two compiled methods with the
[existing inspector](../../../../../verification/inspect/). For this
compiler layout it replaces three instructions in the comparison model
with the 190 instructions emitted for the inlined read. It requires
the remaining 1,009 caller instructions to match after relocating
branches and typed locals. It checks both assemblies still have the
same standalone `Fill` for the retry.

* **Buffered input.** The early return from `Fill` becomes a branch to
  the first `RequestLine`. Returning from the caller here would lose
  the pipelined request. The other return becomes fallthrough.
* **Cancellation.** An inverted integer branch shares a `leave` with
  another path. Check both destinations and the protected region so
  the same cleanup runs. Compare every exception region, including
  the filter and finally that moved into the caller.
* **Later reads.** The two assemblies must give identical extracted
  head inputs except for the missing first call flag. Only after the
  comparison do we use the original graph and flag as the folded
  representation. The two enclosing EOF filters still use the
  candidate's actual bytes and relocated local numbers.

The [replay](prove.py) checks the existing `HeadEOF`, `EOFIL` and
`HeadPaths` theorems with that representation. It takes the line
reader, parser and lookup tables from the candidate.

## Why does one temporary need a proof?

The compiler reused integer slot 47 for the cancellation selector and
the length of a field name. On each switch between uses, forget the
previous value. Is there any path from there to a load without a store?

[Python](slot.py) proposes the points where a value may be needed.
[Lean](Slot.lean) checks all 1,199 instructions of the unfolded graph
and seven entries. Every read requires a value. An ordinary store
supplies one. An exception edge cannot assume a store completed.
Induction covers arbitrary finite paths, including loops. The theorem
checks this slot only. A separate forward pass checks definite writes
of all eleven inlined temporaries.

The [tests](test_bridge.py) changed branches, a local and exception
boundaries without changing instruction count. Removing the later
store from the graph failed Lean even after recomputing the proposed
points. Of five [altered source builds](controls.py), four failed the
instruction count check. Changing `pos < end` to `pos <= end` kept the
length and failed the branch comparison.

## What remains trusted?

The compiled method reader, the relocation and folding rules in Python,
and the extraction of control flow and exception edges. The graph treats
a leave as a direct successor plus possible cleanup edges. It does not
execute the CLR unwind algorithm. The enclosing type filter can run
before inlined cleanup. We assume type tests have no side effects,
cleanup succeeds and the runtime preserves awaited results and exceptions.
Scheduling, stack traces, GC, transport and code generation remain
outside this argument. The comparison is tied to these builds. A new
compiler layout needs review.

## Reproduce

Run the [parent build](../#repeat) through `build.sh` to populate
`$out`. Use .NET SDK 11.0.101, runtime 11.0.1 and Lean 4.19.0.
Keep revision caf0ee68 available to Git. The [paced archive](../paced/trials.jsonl)
records the exact JIT DLL hashes for this replay in its first row.

```bash
source env.sh
dotnet build verification/inspect -c Release --disable-build-servers
export WIRELAB_FIRST_FILL="$out"
m=bench.deployment.footprint.first_fill.checked
python -B -m "$m.bridge" "$out/stock/jit/Http11.dll" "$out/inline/jit/Http11.dll"
python -B -m unittest "$m.test_bridge"
python -B -m "$m.controls"
```

The controls build seven fresh Release assemblies in a temporary
directory. The replay requires their portable PDBs beside the DLLs.
Codex reviewer `admission_gap_reviewer` independently replayed the
comparison, ten tests and slot theorem at 4ad106d9 using the same
inspector and measured pair of DLLs. Lean reported `propext` and
`Quot.sound` for `Candidate.assigned`.
