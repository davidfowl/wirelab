# Does the smaller line buffer survive compilation?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Motivation and JIT measurements](../) · [Native AOT trials](native/)

A partial line lives across reads. When a 256-byte prefix grows by one
byte, copying the wrong number of bytes can preserve the size, response
status and even the number of returned buffers while changing the field.
The experiment therefore checks the bytes, the lifetime of the rental
and the cost separately.

## From the DLL back to the spec

The [original check](../../../../../../../../verification/head_reads.py)
rejects the candidate at offset 139. Changing the rental changed a branch
distance. Updating an expected instruction list alone would also bless
any unrelated changes inside the new helper. We keep the shipping check
and use a separate [comparison](bridge.py) for this experiment.

1. Require stock to match the original listing. Match the candidate's
   first three methods against the same listing. Check the unchanged
   parts of ReadMore, including operands, every relocated branch and
   switch target, and the absence of new exception handlers.
2. Check the two replacements. One copies the already scanned run, the
   other stores a single byte. Check the destination offset and count
   update separately. No branch may enter either replacement partway.
3. Check [all 50 helper instructions](helper.py), including the five
   branches, the copy length, which lease is returned with clearing
   requested and the array that becomes the new owner. Extract the
   allocation threshold, both rent sizes and the line limit from IL.
4. [Lean](Append.lean) relates the physical prefix to the reversed byte
   list in [SplitLine](../../../../../../../../lean/SplitLine.lean).
   For either append path, if the prior prefix represents the reader
   state, the resulting prefix represents exactly its next content.
   The decoded capacity rule agrees with [Growth.rent](Growth.lean)
   for every natural number. Replay the existing head and EOF proofs
   with the candidate's own reader, graph and tables.

The Python matcher, .NET IL decoder, PDB local names and mapping of
these instructions to the modeled operations are trusted. This is a
structural check plus proofs of the modeled updates. It assumes the
usual exclusive leases, successful pool calls with sufficient capacity,
disjoint input, working span operations and valid count bounds. It
doesn't verify the GC, BCL, compiler or emitted machine instructions.

[Negative controls](test_bridge.py) edit the decoded operands and
branches. [Helper controls](test_helper.py) also perturb sizes, copy
direction, clearing and ownership. The [executed lease test](leases.py)
changes a private source build and observes the missing clear request.
The [field sweep](lines/) checks actual retained request contents at
every width through 8,192 in three layouts.

See the [commands and results](native/) for the complete reproduction.
