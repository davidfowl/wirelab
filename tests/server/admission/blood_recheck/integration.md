[Idle input recheck](README.md) / [#191](https://github.com/davidfowl/wirelab/issues/191)

# What happened outside the one-worker probe?

The eight-worker example lost a busy follow-up in two builds. We have no worker events for the failed connections. A pause longer than the 100 ms idle floor can overlap a legitimate retirement. It cannot establish that retirement happened. The [#194 observer experiment](../blood_timing) shows how a separate schedule can distinguish the possible causes.

## Busy clients

Run `python -m tests.library.idle_slots blood` for the example or `python -u evidence/check-idle-slots.py blood` for the altered copies. The slow-close copy holds a retiring worker for 150 ms. It should still pass. The table records the first reported failure on each run. All intervals are milliseconds on the client. The tests shared the machine with builds.

| Revision | Listener | Client / follow-up | Reply to send | Send to failure | Between sends | Result |
|---|---|---:|---:|---:|---:|---|
| [09095db](https://github.com/davidfowl/wirelab/commit/09095db) | Blood | 6 / 16 | 122.68 | 0.14 | 123.28 | EOF |
| 09095db | Blood slow close | 4 / 32 | 148.18 | 147.73 | 310.17 | Reset |
| 09095db | Blood slow close, CPUs 2 and 3 | 4 / 12 | 103.96 | 164.24 | 268.68 | Reset |
| 09095db | C# in the three-language idle check | 2 / 36 | 165.19 | 0.03 | 170.30 | EOF |
| [04fe970](https://github.com/davidfowl/wirelab/commit/04fe970) | Blood after merging #188 | 2 / 7 | 141.12 | 254.75 | 480.64 | EOF |
| 04fe970 | Blood repeat | 6 / 35 | 93.25 | 3.50 | 151.35 | EOF |
| 04fe970 | C# repeat | 12 / 23 | 190.13 | 1.67 | 195.22 | EOF |
| 04fe970 | C# after the module run | 12 / 28 | 128.09 | 0.03 | 160.77 | EOF |

The 93.25 ms interval starts at the client, potentially after the worker has been idle for some time. Native Rattle completed this separate run, including all eight busy clients and a longest pause of 159.74 ms.

A separate 09095db Blood example run passed, including a 159.97 ms longest client pause. The silent groups waited 16 and 101 ms. All seven partial requests finished and the silent client saw EOF by 110.49 ms. The eight busy clients finished and their waiter took 1,013 ms. Only the silent checks require admission in less than a second.

Both full altered runs stopped at slow close after detecting the four preceding changes. Rerunning the last three entries of the same script with the same assertions passed slow close and rejected both remaining faults. Forgetting existing retirements closed three peers for one client. Leaking pollers left 352 extra descriptors after the connection loop. None of these results erases an earlier failure.

After the other module checks released their ports, the same 04fe970 Blood listener completed all eight busy clients with a longest pause of 45.44 ms. Native Rattle also completed, with a longest pause of 100.55 ms. C# again lost a follow-up. Builds continued on the shared host.

## Pressure

Run `python conformance/suite.py conformance/project.json --servers-only ".NET 11" Blood "Native Rattle"` with the [built adapters](../../../../CONTRIBUTING.md#server-checks-before-pushing). At 09095db the .NET and native Rattle profiles passed 3,908 cases each. Blood passed 3,898 outside pressure. In `pressure.progress` the runner released writer 1 first with resume then disconnect configured. It expected one queued connection readable and saw two. A single observation cannot distinguish overlapping ownership from successive replies. At 04fe970 the Blood-only repeat passed all 3,908, including all ten pressure cases. The server-only command excludes the client profiles.

[All eight gated schedules](merged.jsonl) reproduced on 04fe970, including the original omission and the reset after an empty sample. These private builds cannot explain the ungated failures.

## Which binaries?

Two independent full-workspace Blood builds at 09095db produced identical 533,064-byte examples. At 04fe970 the streaming response writer had changed. The ordinary binaries below exclude the pipe gates.

| Native Blood binary | SHA-256 |
|---|---|
| 09095db example | `b6e88470c8c18914c98292cb786bf7065b3b94fd06e2a700f934e6a2735d1c3b` |
| 04fe970 example | `bf241e023058f9d18408602cea403cfc585503f0a4e664ecf318464553341c68` |
| 04fe970 checks | `44c816a2900bca709340cc33520591bf38c99250da10373572f014486c0d52b9` |
| 04fe970 store | `f4b103647e6c471233cea5bda6e61864fb721a3392e4a9622c0f6bdb29c43e51` |

The [producer checks](../../segment_deadline) at 04fe970 passed 36 response writes, 36 late reads and 54 exchange outcomes. The separate Lean, TLC and five-definition IR checks passed their expected controls. A buffered GET does not exercise that producer.

The three-language run used a fresh .NET 11 build. The six cached native Rattle binaries from [#131](https://github.com/davidfowl/wirelab/issues/131) matched their verdicts, recorded artifact hashes and 60 checked source inputs. We reused the dependencies. This is a development run on a shared Linux host. No release qualification follows.

## Wider checks

At 09095db we attempted 93 of the 96 Python module invocations in `verify.sh`. The first pass completed 85. The remaining eight included the idle failure above, missing Lean outputs and a missing comparison executable. Restoring the comparison fixture and Lean dependencies allowed the stream, chunk, deadline, response, download and upload checks to pass separately. An intervening retry collided with port 18093. The final three client checks ran after the other modules exited.

The restored comparison executable matched a fresh build. The interoperability run still failed on [#139](https://github.com/davidfowl/wirelab/issues/139). Native Rattle returned 400 where the test expected 501. Both the busy-client failures and the mismatch remain visible. The separate security workstream owns `tests.library.cve_public`, `tests.library.response_injection` and `tests.fuzz.differential`. We skipped those three here. This was a selection of module checks and targeted reruns across revisions, with no full `verify.sh` verdict.

After merging [#190](https://github.com/davidfowl/wirelab/issues/190) at [ed18d49](https://github.com/davidfowl/wirelab/commit/ed18d49), the .NET 11 repeat passed all 3,908 selected server cases, eleven writer and lifecycle check modes and the separate 128-client idle run. The longest client pause was 364.52 ms. No extra descriptors remained after 6,400 waits and 2,560 connections. This repeat used a different build from the C# failures above. There is no causal attribution to the chunk change.
