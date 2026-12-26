# When may the next Early Hints callback run?

A server sends two 103 heads on the first of two pipelined GETs.
[RFC 9110 §15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2)
allows multiple interim responses.
[RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2)
keeps them with the first request until its final response.
[WireLab's callback policy](../../../../spec/EARLY-HINTS.md) also requires
each write to finish before flushing and each flush to finish before
the callback runs. A completed flush tells us nothing about peer receipt.

From the repository root with the pinned .NET SDK and Lean installed, run

```sh
source env.sh
python -m tests.server.hints.commit.run
```

[The runner](run.py) builds five temporary copies of the
[server](../../../../src/csharp/Application.cs). [The stream](Program.cs.in)
checks the bytes at each write invocation, allowing a variable HTTP date.
The two links differ, as do the final bodies. Only the second final response
closes the connection.

In mask order from low bit to high bit, suspend write 1, flush 1, write 2
or flush 2. Unset bits complete synchronously. The stream releases queued
operations in arrival order after the current call stack returns. It drains
outstanding gates even if the server has already returned.

For example, mask 2 suspends only the first flush. The expected trace is

```text
2 w1 W1 f1 F1 c1 w2 W2 f2 F2 c2 end next done
```

Lowercase w and f mark invocation, uppercase marks completion, and c marks
callback entry. The last three events are the first final write, dispatch
of the queued GET and its final write. If the server ignores the flush task,
c1 can precede F1 even though the bytes and invocation order still match.

| Disposable build | Invocation order passes | Full traces rejected by Lean |
|---|---:|---:|
| Unchanged | 16/16 | 0/16 |
| Start flushing before awaiting the write | 16/16 | 12/16, either write suspended |
| Discard the flush task | 16/16 | 12/16, either flush suspended |
| Start flushing early only on hint 2 | 16/16 | 8/16, second write suspended |
| Discard only the second flush task | 16/16 | 8/16, second flush suspended |

The runner requires the exact rejected masks. When an affected operation
always completes synchronously, the change is invisible. The two edits
limited to hint 2 distinguish the first and second suspension bits for
each operation. Both GETs omit Expect, so after charging the second hint
the remaining budget is exactly two below the configured limit.

[Commit.callback](Commit.lean) proves the exact prefix before each callback
in any accepted trace with any hint count. The executable checks two hints.
The connection to C# depends on the observer, the compiler, inline task
continuations and the Lean runtime. This checks one successful exchange
shape with synchronous handlers and final writes. It does not prove the
compiled loop, buffer lifetime, cancellation, failure handling or scheduling
on a socket. See also the [library checks](../../../library/csharp/EarlyHintsChecks.cs).
