[Server RC6](../) / [Two blocked producers](https://github.com/davidfowl/wirelab/issues/500)

# Can both places be reused while the old readers are paused?

**Yes, in all four timeout runs.** Two fresh requests had to enter
together before either handler could finish. In four separate shutdown
runs both exchanges reported cancellation and the stop expired. All 16
producers saw a write fail and then saw both empty and one-byte writes
refused. Each returned normally. The original outcome still counted.

| Host | Last report after first request | Both replacements entered after last report | Exit after stop |
|---|---:|---:|---:|
| Blood | 2,020.0 ms | 26.0 ms | 303.2 ms |
| C# on .NET 11 | 2,119.8 ms | 12.6 ms | 358.3 ms |
| Native Rattle, streaming input | 2,036.1 ms | 1.4 ms | 303.3 ms |
| Native Rattle, buffered input | 2,050.2 ms | 5.2 ms | 302.4 ms |

[First observations](observations.jsonl) · [Limits and wire checks](../../../../tests/server/writer_pressure/#do-both-writers-give-up-their-places)
· [Vigil model](../../../../spec/vigil/producer_exit.vigil)

One attempt per case on private Linux loopback with two CPUs. The live
driver checked the chunk prefixes and connection endings. C# and Rattle
reset. Blood closed normally and the client could still read more than
3.7 million bytes per connection. Reusing a worker does not establish
that the kernel released the queued bytes. [#436](https://github.com/davidfowl/wirelab/issues/436)
remains open. The saved lengths alone cannot replay those wire checks.

The [original driver](https://github.com/davidfowl/wirelab/tree/c8893435bc6a4e1587c36ed7c576239c87a9dd83/tests/server/writer_pressure)
accepted every recording. The C# timer samples totals independently of
producer continuations. Offline controls also exercise counts arriving
first. Both producers must still report their own failure and retry
refusal before the driver proceeds. These observations leave general
callback lifetimes and sustained capacity open.

## Which binaries ran?

Both roots of each [archive](../archives.csv) matched the manifests.
We used the first root of [Blood](../blood.json) and [Rattle](../rattle.json)
and built a new test host against the retained [C# library](../dotnet.json)
with SDK 11.0.101 and runtime 11.0.1. The copied library matched byte for
byte. The host hash identifies this test build only. All inputs were
checked again after the runs.

With Vigil built and the verified first roots staged together under an
absolute `stage` path, the equivalent driver command is below. The capture
called each host separately so a failure would leave the others runnable.

```sh
dotnet build tests/server/writer_pressure/csharp -c Release \
  -p:Http11Path="$stage/tests/library/csharp/bin/Release/net11.0/Http11.dll" \
  --artifacts-path "$stage/artifacts" -o "$stage/host"
DOTNET_PROCESSOR_COUNT=2 python3 -B tools/netns.py taskset -c 0,1 \
  python3 -B -u -m tests.server.writer_pressure.producer \
  --blood "$stage/tests/library/blood/checks" --csharp "$stage/host/Producer.dll" \
  --rattle "$stage/src/rattle/bazel-bin/handler_checks"
```
