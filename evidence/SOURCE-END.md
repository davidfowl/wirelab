# Failure after permission

The echo client has a local 16 MiB source cap. At the cap it must still
read once more to distinguish EOF from excess input. A successful POST
requires both a finished request and a complete 200 response. Withholding
output on local failure is our fixture policy. [RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1)
defines the last chunk and trailers. [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8)
distinguishes incomplete messages. [§9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
covers simultaneous transmission. The RFC does not mandate this cap or
this success policy.

## How a single extra byte changed the outcome

The peer sent 100, consumed every data chunk, and kept the connection
open. The old [C# client](../src/csharp/Upload.cs) stopped producing
chunks but waited for a response before checking the failed writer.
The peer never saw the end of the request. The old [Blood client](../src/blood/upload.blood)
closed its sending half, so the peer saw EOF. Its own receive operation
kept waiting. We stopped both after a five-second observation window,
before their longer network deadlines. [Old observations](source-before.log)

C# now observes producer failure during both response head and body reads.
It closes the one-shot transport, observes the outstanding read and
propagates the writer failure. Blood cancels the enclosing upload scope,
and [the poll loop](../src/blood/transport.blood) checks cancellation
when it wakes. The [native Rattle client](../src/rattle/src/client.rs) already
shut down both directions on writer failure. An input read blocked forever
before detecting EOF or an error remains a separate lifecycle concern.

## What was checked

* [Lean](../lean/SourceEnd.lean) models whole-block admission. For every
  list of application writes and byte budget, admitted content stays
  within the budget. Normal completion occurs exactly when all bytes fit.
  With enough fuel, decoding a complete stream recovers the entire body
  and ordered delimiter-safe trailer pairs across any read partition.
  Over budget, the stream emitted so far is a strict prefix lacking its
  terminator. No amount of fuel makes that parse complete.
  [Proof record](source-proof.log)
* [SourceEnd.tla](../tla/SourceEnd.tla) starts after a grant. It explores
  one and three unit limits with exactly the limit or one more unit.
  A draining peer can wait for the terminator, offer an early partial
  response, or offer a whole 200. An offered response need not be read
  before failure. Weak fairness of the combined work action excludes
  indefinite stuttering. Done has a self loop. No network timeouts are
  modeled. TLC checked 30 and 44 distinct states respectively, including
  progress and deadlock freedom. The two old behaviors deadlock in the
  abstraction. The early-publication and synthetic-terminator controls
  violate separate invariants. [Model record](source-model.log)
* [The runner](../tla/check-source-end.py) checks the terminal classes
  and replays them at the actual cap. [Socket tests](../tests/client/source_end_checks.py)
  use regular files and a peer that verifies every byte, the trailer
  sequence on success, and absence of the last chunk on failure. Only a
  complete input produces output. These checks exercise both POST modes
  of each client, for 24 exchanges.

The model abstracts over scheduling, bytes and buffering. Lean proves
the encoder policy and receiver semantics. Neither proves that every
compiled cancellation path terminates. No peer-side rollback is implied.

After building, run from the project root

```sh
source env.sh
RATTLE_EXE=src/rattle/bazel-bin/wire python tla/check-source-end.py --replay
bash verification/prove.sh
```

The TLC jar comes from `python tla/check.py`. To repeat the old stalls
apply [the reverse patch](source-old.patch) with `patch -p1` in a separate
copy, rebuild with `./demo.sh --build`, then run
`python -m tests.client.source_end_checks --old` there.

## Two C# call sites, two independent ways to lose the failure

The first wait reads a response head. The second pumps its body into a
private buffer. Changing either call to pass a null writer makes an error
in the sender invisible during that wait.

[The instruction reader](../verification/writer_path.py) resolves each read,
the corresponding generic WhileSending method and its awaiter in the
Release assembly. It rejects branches into the interior of the extracted
fragments. [Lean](../lean/WriterPath.lean) checks the bytes that load the
saved writer between the read and wrapper calls. This assumes a valid
incoming stack, field identity from reflection and correct execution of
the called methods. There is no proof of the Task scheduler, stream
disposal, exception handling or every path to the fragments.

[The control](check-writer.py) changes each argument independently and
recompiles. The original 21-byte fragment shrinks to 16 bytes. Lean
rejects the general claim and identifies the absent argument while the
other one still loads the saved field. With no final head, the first
mutation stalls. With only one byte missing from a 200 response body,
the second stalls. Both original calls close the incomplete request.
[Recorded control](source-writer.log) · [Walkthrough](../walkthrough.html) page 50

After a Release build of the application and inspector, run
`python evidence/check-writer.py` from the project root. It uses a
private build directory and the loopback peer on port 18091.
