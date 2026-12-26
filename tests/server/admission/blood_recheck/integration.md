[Idle input recheck](README.md) / [#191](https://github.com/davidfowl/http11/issues/191)

# What happened outside the one-worker probe?

The eight-worker example lost a busy follow-up in two builds. We have no worker events for either connection. A pause longer than the 100 ms idle floor can overlap a legitimate retirement. It cannot establish that retirement happened. [#194](https://github.com/davidfowl/http11/issues/194) tracks the missing evidence.

## Busy clients

Run `python -m tests.library.idle_slots blood` for the example or `python -u evidence/check-idle-slots.py blood` for the altered copies. The slow-close copy holds a retiring worker for 150 ms. It should still pass. The table records the first reported failure on each run. All intervals are milliseconds on the client. The tests shared the machine with builds.

| Revision | Listener | Client / follow-up | Reply to send | Send to failure | Between sends | Result |
|---|---|---:|---:|---:|---:|---|
| [a729e94](https://github.com/davidfowl/http11/commit/a729e94) | Blood | 6 / 16 | 122.68 | 0.14 | 123.28 | EOF |
| a729e94 | Blood slow close | 4 / 32 | 148.18 | 147.73 | 310.17 | Reset |
| a729e94 | Blood slow close, CPUs 2 and 3 | 4 / 12 | 103.96 | 164.24 | 268.68 | Reset |
| a729e94 | C# in the three-language idle check | 2 / 36 | 165.19 | 0.03 | 170.30 | EOF |
| [b6132cb](https://github.com/davidfowl/http11/commit/b6132cb) | Blood after merging #188 | 2 / 7 | 141.12 | 254.75 | 480.64 | EOF |
| b6132cb | Blood repeat | 6 / 35 | 93.25 | 3.50 | 151.35 | EOF |
| b6132cb | C# repeat | 12 / 23 | 190.13 | 1.67 | 195.22 | EOF |

The 93.25 ms interval starts at the client, potentially after the worker has been idle for some time. Native Rattle completed this separate run, including all eight busy clients and a longest pause of 159.74 ms.

A separate a729e94 Blood example run passed, including a 159.97 ms longest client pause. The silent groups waited 16 and 101 ms. All seven partial requests finished and the silent client saw EOF by 110.49 ms. The eight busy clients finished and their waiter took 1,013 ms. Only the silent checks require admission in less than a second.

Both full altered runs stopped at slow close after detecting the four preceding changes. Rerunning the last three entries of the same script with the same assertions passed slow close and rejected both remaining faults. Forgetting existing retirements closed three peers for one client. Leaking pollers left 352 extra descriptors after the connection loop. None of these results erases an earlier failure.

## Pressure

Run `python conformance/suite.py conformance/project.json --servers-only ".NET 11" Blood "Native Rattle"` with the [built adapters](../../../../CONTRIBUTING.md#server-checks-before-pushing). At a729e94 the .NET and native Rattle profiles passed 3,908 cases each. Blood passed 3,898 outside pressure. In `pressure.progress` the runner released writer 1 first with resume then disconnect configured. It expected one queued connection readable and saw two. A single observation cannot distinguish overlapping ownership from successive replies. At b6132cb the Blood-only repeat passed all 3,908, including all ten pressure cases. The server-only command excludes the client profiles.

[All eight gated schedules](merged.jsonl) reproduced on b6132cb, including the original omission and the reset after an empty sample. These private builds cannot explain the ungated failures.

## Which binaries?

Two independent full-workspace Blood builds at a729e94 produced identical 533,064-byte examples. At b6132cb the streaming response writer had changed. The ordinary binaries below exclude the pipe gates.

| Native Blood binary | SHA-256 |
|---|---|
| a729e94 example | `b6e88470c8c18914c98292cb786bf7065b3b94fd06e2a700f934e6a2735d1c3b` |
| b6132cb example | `bf241e023058f9d18408602cea403cfc585503f0a4e664ecf318464553341c68` |
| b6132cb checks | `44c816a2900bca709340cc33520591bf38c99250da10373572f014486c0d52b9` |
| b6132cb store | `f4b103647e6c471233cea5bda6e61864fb721a3392e4a9622c0f6bdb29c43e51` |

The [producer checks](../../segment_deadline) at b6132cb passed 36 response writes, 36 late reads and 54 exchange outcomes. The separate Lean, TLC and five-definition IR checks passed their expected controls. A buffered GET does not exercise that producer.

The three-language run used a fresh .NET 11 build. The six cached native Rattle binaries from [#131](https://github.com/davidfowl/http11/issues/131) matched their verdicts, recorded artifact hashes and 60 checked source inputs. We reused the dependencies. This is a development run on a shared Linux host. No release qualification follows.
