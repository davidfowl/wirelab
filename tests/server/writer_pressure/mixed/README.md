[Writer pressure](../) · [Resource limits](https://github.com/davidfowl/wirelab/issues/4)

# Can a small upload finish while two downloads are paused?

Yes, with enough space for the current piece of each download. Previously,
lowering the Blood upload limit also lowered the amount of output that
could wait without a worker. With two slow clients, both workers could be
busy until a write timed out.

[Blood](../../../../src/blood/README.md#sizing-pending-responses) and
[native Rattle](../../../../src/rattle/README.md#sizing-pending-responses)
now let a listener choose a different allowance for pending responses.
This test gives each two workers and 131,090 bytes for waiting replies.
Each intermediate chunk costs 65,536 bytes plus seven for `10000\r\n`
and two for `\r\n` (RFC 9112 §7.1). A first or last piece can need more.
[C#](csharp/Program.cs) uses an asynchronous response writer and its
normal connection limit. It has no equivalent worker setting.

## What must happen?

1. Pause two 8 MiB responses after their heads. Pipeline another GET on
   each connection. Check that both server send queues contain bytes.
2. Reserve all four upload bytes with `Expect: 100-continue`. After 100,
   send one byte. A competing four-byte upload must receive 503 first,
   without an interim grant (RFC 9110 §10.1.1 and local overload policy).
3. Finish the upload and reuse that connection for a second four-byte POST.
   It must get 100 and succeed. Allow one second for steps 2 and 3 together.
4. Check both queues again. Resume and verify all 128 chunks per response,
   both terminating chunks, both pipelined replies and both EOFs. A fresh
   GET must succeed within one second (RFC 9112 §§7.1, 9.3).

In the controls, both native worker pools inherited four bytes for waiting
output. Neither returned a byte to the upload within one second. Both
downloads still had queued output. The driver stops those control processes
at that point. The 20-second write deadlines stay unchanged.

## What did we measure?

[Recorded observations](results.jsonl) on Linux loopback. Upload time
includes connection setup, driver scheduling and the memory sample.
CPU covers server threads during that same interval. PSS is proportional
set size in KiB, sampled after the refusal and after the recovery GET.

| Host | Upload sequence | Fresh GET | CPU | PSS held | PSS after |
| --- | ---: | ---: | ---: | ---: | ---: |
| Blood | 54.52 ms | 0.52 ms | 10.64 ms | 1,717 | 1,729 |
| Native Rattle | 43.16 ms | 0.51 ms | 0.65 ms | 5,572 | 5,580 |
| C# .NET 11 | 49.15 ms | 0.42 ms | 13.59 ms | 35,696 | 36,550 |

One cold sequence per host tests progress. The adapters differ in reporting,
runtime startup and scheduling. These numbers cannot rank implementations,
identify peak memory or show steady-state retention. Queue samples only
cover the instants observed. Each socket had at least 3,965,021 bytes queued
at both observations, outside process PSS.

[Vigil](../../../../spec/vigil/mixed_replies.vigil) checks order on each
successful trace. It models two worker slots and two fitting pieces. Only
the observed order applies to C#. The driver checks the clocks, socket
identities and bytes. Neither observes the internal byte counters.

## Reproduce on Linux

From the repo root, with the pinned tools and .NET 11, run

```sh
source env.sh
scripts/ci/vigil.sh
(cd tests/server/writer_pressure/mixed/blood && blood build -o mixed)
dotnet build tests/server/writer_pressure/mixed/csharp -c Release
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python -B -m tests.server.writer_pressure.mixed.run
```

The runner checks the Rattle executable against the adjacent verdict.
It prints one JSON record per host. A failure exits unsuccessfully.
The recorded run used the audited native Bazel actions with cached
dependencies and four logical processors configured for .NET.
