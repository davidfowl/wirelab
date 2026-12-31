[RC6](../) / [Operations #10](https://github.com/davidfowl/wirelab/issues/10) / [Handoff #498](https://github.com/davidfowl/wirelab/issues/498)

# Can the replacement answer while the old process drains?

**Yes in six direct handoffs. Each also refused a new connection.**
The replacement answered a GET on the same port while three clients
still needed the old process. All 18 received complete replies on their
original connections. A service that must keep accepting connections
needs a listener that stays open or an intermediary that can still
route to a ready instance.

| Draining → replacement | Library | Replacement GET, ms | Second reader EOF, ms | First reader EOF, ms | Drained, ms | RSS in KiB, draining / replacement |
|---|---|---:|---:|---:|---:|---:|
| [RC4 → RC6](into-rc6.jsonl) | C# | 220.7 | 294.9 | 317.5 | 420.7 | 73,228 / 38,644 |
| | Blood | 25.5 | 103.8 | 126.7 | 223.8 | 37,180 / 4,212 |
| | Native Rattle | 10.2 | 42.7 | 79.6 | 181.7 | 37,176 / 4,024 |
| [RC6 → RC4](out-of-rc6.jsonl) | C# | 236.8 | 311.1 | 351.0 | 456.7 | 73,368 / 38,688 |
| | Blood | 7.7 | 65.2 | 106.3 | 209.2 | 37,180 / 4,216 |
| | Native Rattle | 7.8 | 45.2 | 72.8 | 175.3 | 37,112 / 4,160 |

Times start at the stop command. The GET includes the refusal check,
cold launch and reply. We did not time the precise gap in acceptance.
The driver samples each process after that GET. RSS includes shared
pages and does not measure peak memory. Each direction ran once.

## Why answer before draining?

The uploader withholds its four bytes after 100 Continue until the
replacement answers. Waiting for drain before starting the replacement
would leave both sides waiting. The [driver](../../../../bench/rollout/overlap/drain/run.py)
also pauses two readers before stop. Both sends still had queued bytes
after the replacement GET. It then finishes the upload, reads writer 2
to EOF and checks its producer report before resuming reader 1.
The 12 large replies delivered 192 MiB. All six draining processes
reported zero successor dispatches. Both adapters restarted in each run.

The live check tracked the three accepted sockets through drain.
The saved counts cannot establish identity. C# retained one other
socket at the last sample. These checks use a POST echo. A complete
reply cannot establish a durable business effect.

[RC4](../../b0365fd0/) remains on hold. C# and native Rattle had
different executable hashes across the two builds. Blood ran identical
programs in separate processes. There was no nginx or production
supervisor in this check. Keep the [two-worker reload](../../../../bench/rollout/receipts/reload/workers/)
separate. Release still requires an approved fallback, the intended
routing path and checks of in-flight effects under pressure.

## Reproduce the handoffs

On 31 December 2026 we used [harness 4e250bfa](https://github.com/davidfowl/wirelab/tree/4e250bfab1a17eac9782ce326036e70a0bfa0047/bench/rollout/overlap/drain)
on private Linux x86-64 loopback, CPUs 0 and 1, Python 3.12.14 and
.NET 11.0.1 with `DOTNET_PROCESSOR_COUNT=2`. Verify both roots of each
[RC4](../../b0365fd0/) and [RC6](../archives.csv) candidate ZIP with
[download.verify](../../download.py). Stage the first builds in a
separate directory per revision. Compare [outputs](../../check.py)
to both sets of manifests before and after the run.

Use the [same-port command](../../../../bench/rollout/overlap/drain/#what-can-a-new-implementation-check)
once per library in each direction. The driver names the outgoing
adapter `current` and the replacement `previous` in both directions.
Add `server` to each emitted row, in order `dotnet`, `blood`, `rattle`.
Keep failures. The shutdown budget is five seconds plus one second
for observation.

Run the replay from the repository root. It checks both directions
against their adapter hashes and requires exactly the same 11 ordered
marks per handoff as the earlier trace. Vigil uses the original
scenario names. Its ticks represent order only. The live driver checks
timing, payloads and producer reports.

```sh
python3 -B -m unittest bench.rollout.overlap.drain.test_replay
vigil/bin/vigil judge spec/vigil/rebind_drain.vigil spec/vigil/traces/rebind_drain.trace --unit ms
vigil/bin/vigil mutants spec/vigil/rebind_drain.vigil
```
