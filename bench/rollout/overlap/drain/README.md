[Overlap](../) / [Operations #10](https://github.com/davidfowl/wirelab/issues/10) / [#463](https://github.com/davidfowl/wirelab/issues/463)

# Can the previous build take the port while three requests drain?

**Yes, with a gap in service.** RC4 stopped accepting, one connection
was refused, then RC3 bound the same port. RC3 answered the first GET
while RC4 still owed a POST reply and two 16 MiB responses. All three
clients got their complete replies on their original connections.
The gap was deliberate. This method cannot guarantee uninterrupted
acceptance. A supervisor that [keeps the listener open](../../#what-changes-when-the-supervisor-owns-the-port)
can preserve the backlog.

[The RC6 comparison](../../../../evidence/server_build/1b9c934e/drain/)
checked the same schedule in both directions against the held RC4
build. All six handoffs finished the original replies. Each still
had a gap in acceptance.

| [One run per pair](results.jsonl) | RC3 GET complete | RC4 writer 2 EOF | RC4 writer 1 EOF | RC4 drained |
|---|---:|---:|---:|---:|
| C# .NET 11 | 296.6 ms | 341.4 ms | 362.9 ms | 470.4 ms |
| Blood | 5.4 ms | 35.6 ms | 89.3 ms | 179.0 ms |
| Native Rattle | 15.2 ms | 54.3 ms | 79.7 ms | 176.6 ms |

All times start just before sending RC4 the stop command. They include
the refusal check and RC3 cold start. The GET time ends when the
client has read the reply. It cannot tell us how long the port was
unavailable. Keep the [portable shutdown budget](../../../../conformance/shutdown.py)
of five seconds plus one second for observation. These are individual
observations on a shared machine.

## What kept the requests in flight?

1. Withhold the four bytes of an upload after RC4 sends 100 Continue.
   Start two large replies and leave both readers paused after the
   headers. Check the body prefixes and the two Linux send queues.
2. Ask RC4 to stop. After the draining signal, require a refused
   connection before launching RC3. Make one new connection to the same
   address. Require a complete GET reply from RC3 before sending the
   withheld body to RC4. Both writers must still have queued bytes.
3. Send the body and check one complete echo, connection close and EOF.
   Resume writer 2 while writer 1 remains blocked. Check every byte, EOF
   and the producer's independent success report. Then resume writer 1
   with the same checks. Each writer and the upload have a queued
   successor GET. Require a drained report with zero successor dispatches.
4. Check that all three client socket identities have gone from RC4.
   Stop RC3 and check EOF on its idle GET connection. Restart each
   adapter in turn, require its new response and stop it cleanly.

The [driver](run.py) uses the [shutdown adapter contract](../../../../conformance/#graceful-shutdown-adapter).
All six writer reports matched the received bodies, 96 MiB in total.
The POST checks one echo on the wire. A client cannot infer the number
of committed business transactions from that response. See the
[separate application receipts](../../receipts/).

## What was still allocated?

The snapshots below were taken in succession after RC3 answered and
before RC4 received the body. Both writers had the same queued byte
count at that sample and before stop.

| Adapter | RC4 RSS | RC3 RSS | RC4 / RC3 threads | RC4 / RC3 open descriptors | Queued bytes per writer after GET |
|---|---:|---:|---:|---:|---:|
| C# | 73,428 KiB | 38,624 KiB | 19 / 16 | 55 / 54 | 3,719,250 |
| Blood | 37,100 KiB | 4,408 KiB | 8 / 8 | 14 / 9 | 3,751,936 |
| Native Rattle | 37,116 KiB | 4,104 KiB | 5 / 5 | 12 / 9 | 3,719,250 |

RSS includes shared pages. These samples cannot establish peak memory.
C# capped connections at three. Blood and Rattle used three workers
with more connection slots available. The [records](results.jsonl)
keep socket counts, including one other socket in C# after drain.
Only the live check compares socket identities. It cannot establish
when the kernel recovers every byte.

## What can a new implementation check?

The [Vigil scenario](../../../../spec/vigil/rebind_drain.vigil) captures a
dependency. The uploader needs the replacement's answer. Waiting for
the old process to drain before serving that GET creates a circular
wait. A second mutant reports drain with a writer outstanding.
Vigil catches both. Each [recording](../../../../spec/vigil/traces/rebind_drain.trace)
matches all 11 marks of a model execution. Marks index the observer's
order. The model has no grace clock. The driver checks elapsed times,
actual byte contents and socket outcomes.

Use any two commands implementing the control protocol. The launcher
accepts a native executable or a .NET DLL and appends `--shutdown`,
the port and grace in milliseconds. For these runs, verify the
[RC4](../../../../evidence/server_build/b0365fd0/) and
[RC3](../../../../evidence/server_build/36afed90/) archives first.
Use each first build's `Checks.dll`, `checks` or `handler_checks`
with its adjacent files. Restore native execute permission. Set
`current` to the RC4 adapter and `previous` to RC3. On Linux x86-64
with Python 3.12.14 and .NET 11.0.1 we ran

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m bench.rollout.overlap.drain.run \
  "$current" "$previous"
```

The 18 input files matched before and after on 30 December 2026.
Blood used identical binaries in separate processes. C# and Rattle
had different hashes. There was no proxy in this test.

To check the saved evidence without starting a server, run

```sh
python3 -B -m unittest bench.rollout.overlap.drain.test_replay
vigil/bin/vigil judge spec/vigil/rebind_drain.vigil spec/vigil/traces/rebind_drain.trace --unit ms
vigil/bin/vigil mutants spec/vigil/rebind_drain.vigil
```
