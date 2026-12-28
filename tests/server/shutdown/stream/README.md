# Which side missed the shutdown deadline?

The .NET failure in [journal entry 122](../../../../docs/JOURNAL.md#122--a-zero-byte-read-and-a-failed-read)
recorded only that the observer crossed two seconds. We cannot recover its cause.
The [portable test](../../../../conformance/shutdown.py) still rejects both of the
deliberate overruns below. All times run from just before sending `stop`.

| [Recorded trials](results.jsonl) | What was visible by two seconds | Stop observed |
|---|---|---|
| Three runs on one CPU | EOF and a valid stop report, followed by successful restart | 1,014–1,024 ms |
| Three with one competing task on that CPU | Same outcome | 1,027–1,133 ms |
| Pause the host after draining | Neither stream EOF nor a readable control pipe, still silent at 2,102 ms | 2,124 ms |
| Pause the observer after EOF | EOF at 1,008 ms and the complete stop line queued by 1,014 ms | 2,101 ms |

The controls run on the same binary. The first suspends the child with
`SIGSTOP`, watches both descriptors through the cutoff and resumes the child.
The second checks the unread byte count with `FIONREAD` before sleeping.
The original reader then validates the exact line. No other message is due
before restart. This distinguishes two known delays without comparing process
clocks. The ordinary runs do neither intervention. One CPU competitor does
not reproduce the original mix of concurrent builds.

## Repeat on Linux

From the repository root with the pinned SDK and Python 3.12, run

```sh
export DOTNET_PROCESSOR_COUNT=4
dotnet build tests/library/csharp -c Release --disable-build-servers \
  -p:UseAppHost=false -p:SourceRevisionId="$(git rev-parse HEAD)" -p:PathMap="$PWD=/_/wirelab"
dll=tests/library/csharp/bin/Release/net11.0/Checks.dll
python -m tests.server.shutdown.stream.run "$dll"
python conformance/shutdown.py -- dotnet "$dll" --shutdown
```

The first command after the build runs three pairs in alternating order, then
both controls. Its exit status requires six passes and two specific failures.
The last command runs the ordinary 24 shutdown schedules without delays.
The [record](results.jsonl) used server and host sources at
[`d46d5621`](https://github.com/davidfowl/wirelab/tree/d46d5621), SDK 11.0.101,
runtime 11.0.1, Linux 6.18.64 x86-64 and CPU 0 for the paired trials and controls.
