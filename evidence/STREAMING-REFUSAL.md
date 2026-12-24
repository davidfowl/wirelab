# A grant can end in a partial message

[HTTP/1.1 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
recommends monitoring the response while sending content and stopping when
the server signals an error and closes. [HTTP semantics §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
defines the expectation. For these one-shot POST commands we stop on 417
even if the peer leaves its socket open. Exit 1, empty stdout, no reuse
and no automatic retry are local policy. The RFC recommends retrying
without the expectation after 417. An unbuffered source can be impossible
to replay safely, so this CLI leaves that decision to the caller.

## Two independent ways to stall

[Before](streaming-before.log) · [Focused builds and results](streaming-refusal.log)
· [Reproduction](../tests/client/early_upload_checks.py)

For both upload and trailers, each of the three original senders timed
out in both schedules. The revised clients exited on refusal in all 12.

* Leave stdin open after six bytes. Send 103 and 100, read the first
  data chunk, then send a duplicate 100 and a 417. Waiting for stdin EOF
  before reading the response hangs. Even the test harness can hide this
  bug by closing stdin when collecting the output.
* Feed 8 MiB from a file. Read at least 64 KiB, send 417 and stop reading.
  The writer can block even with all its input available. The test checks
  process exit and output, without assuming a specific TCP queue depth.

The three and four second cutoffs distinguish schedules on this host.
They are neither latency targets nor liveness proofs. The [Duplex
model](DUPLEX.md) isolates a related queue dependency for fixed bodies.
It does not model stdin, trailers or these workers.

## What the proofs say

The [Rattle contract](../src/rattle/grant/src/lib.rt) decides whether to release
a writer. [Lean](../lean/GrantBridge.lean) compares that contract with
the modeled C# decision using extracted release instructions. The
[quota check](../lean/BudgetGateIL.lean) includes the loop test. These
claims end at authorization. A writer may have sent nothing, a prefix,
or the whole message when the refusal arrives. The [history replay](../tests/models/continue_model_checks.py)
checks a prefix of exactly one encoding for that race. Success still
requires the entire body.

[InterruptedUpload](../lean/InterruptedUpload.lean) and
[InterruptedTrailers.everyCut](../lean/InterruptedTrailers.lean) show
that no strict prefix of the corresponding canonical chunk stream
can decode successfully for any decoder fuel. A successful parse would
survive appending the missing suffix, leaving that suffix unconsumed.
But decoding the complete serialization with enough fuel leaves no bytes.
Trailer names must be nonempty and exclude colon, CR and LF. Values exclude
CR and LF. This is delimiter safety, with no proof of field policy, chunk
extensions, or equivalence to the three socket parsers. A failed parse
alone cannot distinguish needing more bytes from an error at EOF.

[Live cuts](../tests/streaming/interrupted_checks.py) half-close after each proper prefix
of two bodies following 100. Each server refused 16 plain and 48
trailer-bearing prefixes and echoed both complete controls. That gives
192 incomplete inputs and six complete ones.

## Remaining trust and lifecycle work

[C#](../src/csharp/Upload.cs) can abandon a pending console read and
[Rattle](../src/rattle/src/client.rs) can leave a reader thread blocked until
process exit. [Blood](../src/blood/upload.blood) uses Linux readiness
polling and task cancellation. Initial stdin reads can still block.
These are one-shot clients. A reusable library needs cancellable input,
worker cleanup, bounded shutdown and a defined replay contract. The proofs
do not verify scheduling, GC, JIT, standard libraries or TCP.

From the project root after building the native targets, run

```sh
source env.sh
export RATTLE_EXE=src/rattle/bazel-bin/wire
python -m tests.client.early_upload_checks
python -m tests.streaming.interrupted_checks
python -m tests.models.continue_model_checks
bash verification/prove.sh
```

For a checkout with the later [source failure fix](SOURCE-END.md), first apply [its reverse patch](source-old.patch). For the blocking control apply [this reverse change](streaming-serial.patch)
with `patch -p1` in a separate copy, rebuild the three clients there and
run `python -m tests.client.early_upload_checks --old` with the same environment.

## Can the next request lose its first byte?

[SegmentedTrailers](../lean/SegmentedTrailers.lean) tries parsing after each
read, stopping on first success. For any finite list of reads, including
empty reads, Lean proves that the payload, ordered trailer pairs and
remaining bytes match parsing the concatenated input with the same fuel.
This includes arbitrary malformed bytes. The complete serialization
theorem gives sufficient fuel and recovers the exact next-message suffix.
The strict-cut theorem covers all ways of splitting an interrupted message.

The negative control discards bytes already buffered beyond the first
message. It passes when the G of GET arrives separately and loses that G
when the same read contains the terminator and G. Lean checks both
outcomes. The reference receiver reparses the buffer. This theorem gives
no complexity guarantee or refinement of the native readers.

The socket regression sends a two-chunk body, repeated trailers and
a pipelined GET after a 100. Each server returned both expected bodies in
order across all 105 split positions, including empty end writes.
These 315 schedules vary application writes. TCP can coalesce or split them.

## Model replay

[UploadRace](../tla/README.md#what-happens-if-the-body-writer-cannot-finish)
adds separate controls for failure to read the refusal and waiting for
full transmission after stopping. [The recorded check](upload-race.log)
includes all sixteen TLC configurations, eight distinct normal status
observations checked in Lean, and twelve live replays. Those replays
repeat the two peer schedules above. They are not additional independent
wire cases.
