# Will the server invite an unsupported upload?

The client sends an HTTP/1.1 head with an unsupported coding followed by
chunked and waits for permission to send the body. The boundary is known.
Our direct server must refuse with a final 501 and close before inviting
an upload. [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1)
recommends 501 for a transfer coding the server does not understand.
[RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
allows an immediate final response based on the request head.
The project makes that early refusal mandatory for this case.

## The experiment

Run `source env.sh` and `bash verification/prove.sh` in the project root.
The script builds the independent .NET 11 server and a separate assembly
inspector. It starts each server on loopback port 18094 in turn and sends
only the request head. The [three mutations](check-admission.py) compile
in temporary directories. Each runs against the same input and must
produce the specified proof failure. The [log](caller-live.log) includes
the method digests and observed statuses. This experiment operates on
our own test server. Kestrel plays no role.

| Release build | First status | What Lean checked |
| --- | ---: | --- |
| Original | 501 | The argument, saved result and control flow checks all pass |
| Inverted unsupported flag | 100 | arguments fails even though the guard is present |
| Deleted status check | 100 | savedResult fails because the call result is discarded |
| Jump around the check | 100 | cut fails because the write has a second entry path |

All four builds have identical lookup snapshots for the coding transition,
body selector and decoder capability. A proof restricted to those methods
cannot distinguish these four behaviors. The last row also shows why
searching the assembly for a guard sequence is insufficient.

## What the compiler emitted

The [inspector](../verification/inspect/Program.cs) locates the async Session
state machine through reflection, reads MoveNext bytes and decodes
instruction boundaries. [The exporter](../verification/caller.py) locates
the decoder lookup by metadata token and the unique literal invitation
followed by Wire.Write. It records the arguments and the guard as raw
instruction bytes. It walks backwards from the call site to construct a
candidate set of instructions protected by the success branch. For
each included instruction it exports **all** normal predecessors,
including those outside the set. Branch offsets are relative to the
end of the instruction. Exception handlers and filters are additional
entry points. Async resumptions pass through the dispatch switch.

In the [recorded pre-trailer build](caller-live.log), offset 1418 calls Capability.Lookup. The short branch
at 1427 skips eight bytes and lands at 1437 if the saved status is zero.
The nonzero path constructs Rejection with the saved value and throws.
The invitation write is at 1881. The 33-instruction region leading to it
has a single incoming edge. In the bypass build the guard moved and
there are two incoming edges, 1409 → 1450 and 1440 → 1450.
After adding [trailer support](../spec/TRAILERS.md), the [new run](trailer-caller.log)
found the call at 1660, the branch at 1669, its target at 1679 and the
write at 2123. The proof and its three controls still held. Offsets are
observations of the pinned build, never source constants.

## What Lean establishes

[CallerIL](../lean/CallerIL.lean) uses a restricted instruction model.
It checks that the mode field is the one stored after selection, the
chain field matches the receiver of Finish, and the Boolean classification
is passed in the correct polarity. It matches the local save, reload,
branch displacement, constructor token and throw. An unsupported
instruction sequence fails the proof. It also checks that there is no
external jump into the interior of this sequence.

The theorem mustCross uses induction over paths. Every entry starts
outside the protected region. Any predecessor of a protected instruction
is itself protected or traverses the success edge. Consequently every
path to the identified invitation must cross the edge. The theorem
safeInvitation combines this fact with the [three lookup proofs](CODINGS.md)
for a single classified request with Transfer-Encoding present.
Reaching that write requires absent Content-Length and exactly one
chunked token, with no other coding. It does not require the server
to invite every eligible request.

## Trust boundary

The extractor, metadata resolution, completeness of the predecessor
lists, object and local identity, stable field values and table contents,
the CLR and its JIT remain trusted. The classifier must supply the
correct token sequence, length class, mode and unsupported flag.
The path model assumes that a traversal of the guard belongs to the
same classified request and follows the modeled local instruction
semantics. It does not prove async request identity, correct exception
handling, every way to write equivalent bytes, or eventual delivery
of the 501. The loopback observation supplies evidence about that
response. This check covers a slice of the C# caller. Blood and
Rattle still need their own implementation-level refinements.
