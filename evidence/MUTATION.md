# How many deliberate faults do the C# tests miss?

`python evidence/mutate.py FILE` changes one small thing in a C# source file, builds, and runs the tests. It repeats for every fault it can make: a flipped comparison, `&&` for `||`, a number raised by one, `true` for `false`, a removed call, a removed `throw`. A fault that no test notices is a missing test, or code that does nothing.

This is [#89](https://github.com/davidfowl/wirelab/issues/89). **It is not finished.** The numbers below use only the checks that need no socket. The suites that start servers have seen only a few of the survivors.

We also [remove named rules by hand](#altered-builds-in-three-languages), in C#, Blood and Rattle.

## First stage: checks with no socket

Fifteen checks, including the [simulation](../tests/library/csharp/SimulationChecks.cs) and both [seeded schedules](../tests/library/csharp/ScheduleChecks.cs). Run on 25 December 2026.

| File | Faults | Did not compile | Caught | Survived | Rows |
|---|---:|---:|---:|---:|---|
| `src/csharp/Server.cs` | 321 | 15 | 138 | 168 | [server-socket-free.csv](mutation/server-socket-free.csv) |
| `src/csharp/HttpRequestBody.cs` | 19 | 5 | 9 | 5 | [request-body-socket-free.csv](mutation/request-body-socket-free.csv) |
| `src/csharp/Application.cs` | 228 | 17 | 97 | 114 | [application-socket-free.csv](mutation/application-socket-free.csv) |

What caught the 138 in `Server.cs`: the simulation 64, the chunk line check 23, the handoff lifetime check 10, the request line check 9, the buffered schedule 8, and others 24. In `HttpRequestBody.cs` the streaming schedule caught 7 of the 9. In `Application.cs`, which writes responses, the buffered schedule caught 29 of the 97, the asynchronous response check 18, and the simulation, the read publication check and the response writer check 10 each. That run used sixteen checks, with the streaming schedule added.

The 168 survivors are **not** 168 missing tests. This stage never starts a listener, so all 21 faults in the listener code survive it. It never runs the client paths that share this file, and it does not include the conformance gate. By area: listener 21 of 22 survive, parser helpers 39 of 93, body reads 18 of 44, the request line 12 of 23, the request loop 78 of 139.

## Second stage: suites that start servers

`--again REPORT --sockets` retries the survivors with the framing test, the consumer, teardown and idle tests, the .NET 11 server gate and the deadline test. It takes about a minute per fault and needs the fixed ports to itself.

It was stopped after the first 25 or so survivors, to free the ports for other work. In that stretch the server gate and the teardown test caught most of the listener faults. Eleven survived both stages:

| Line | Fault | Reading |
|---|---|---|
| `idle.Take(slot, accepted);` | removed | **Missing test in the gate.** The idle watcher never learns of the connection. The idle slot test catches this, and the tool's socket list now includes it. |
| `socket.NoDelay = true;` | `false` | **No test.** A performance setting. |
| `if (k < 1) throw` in the field parser | `k <= 1`, `k < 2` | **Missing test.** A field name of one letter would be refused and nothing notices. |
| The hex digit bounds in `Count` | three faults | Probably dead code. Chunk sizes moved to another parser, and lengths are decimal. To confirm. |
| `stop.ThrowIfCancellationRequested();` | removed | Repeats a check made just before it. |
| `socket.Blocking = true`, the start of the discard window, clearing the rented buffer | three faults | No visible difference, or a hygiene setting no test can see. |

## What the blind faults taught us

- With equal time limits, a server with no handler timer passed every schedule, because the body timer was still running and cut the handler off at the same moment. The schedules now use four different limits and require each cut at its own.
- A fault can survive because the test is missing, because the code is unreachable, or because two different programs behave the same. Only the first is a gap. Sorting the survivors is the remaining work.

## Altered builds in three languages

The runs above make faults blindly. This part removes one named rule at a time, from C#, Blood and Rattle alike ([#124](https://github.com/davidfowl/wirelab/issues/124)). [altered.py](altered.py) holds every edit. It copies one library and its hello example, makes the edit in the copy and builds it. Then a public test or the [differential fuzzer](../tests/fuzz/README.md) must fail, for the reason listed. The unaltered copy of each language must pass.

**Rattle is built with rustc here, not with the native compiler.** Its altered builds carry no verdict.

| Rule | Alteration, C# / Blood / Rattle | Caught by |
|---|---|---|
| A line ends in CR LF | A bare LF ends a line. Same edit in all three, where the caller uses the line table | Edges: a bare LF before a request. CVE: 9 rows. Fuzzer |
| CR LF follows chunk data | Any two bytes are skipped. Same in all three | CVE: 4 rows. Fuzzer |
| `chunked` is the last coding, once | Codings after `chunked` are ignored. Same in all three | CVE: 3 rows. Fuzzer |
| No field line starts with a space or tab | The space is trimmed. Same in all three | CVE: a fold that hides a length. Fuzzer |
| A body ends at the empty line after the trailers | It ends at the last chunk size. Same in all three | CVE: 32 rows. Fuzzer |
| One `Transfer-Encoding` line | The check is off. C# and Rattle drop a flag, Blood drops the name from its table of single fields | CVE: `gzip`, then `chunked` on a second line, gets 501 and not 400. Fuzzer |
| No empty `Transfer-Encoding` element | The check is off. Same in all three | Edges: a comma after `chunked`. CVE: 1 row. Fuzzer |
| No chunk extension in a request | A well-formed extension is read and dropped, as our clients do. Same in all three | CVE: 11 rows. Fuzzer |
| No repeated `Content-Length` | C# and Rattle need two builds: the first value of `5, 6` counts, and a second line is accepted. Blood has one check: equal lengths are accepted, in a list or on two lines | Edges: two lengths in one field, or the same length on two lines. Fuzzer, run on the first C# and Rattle builds and the one Blood build |
| 431 for more than 100 field lines, in a head or a trailer section | 400 instead. C# has one function for a head and one for trailers, so two builds. Blood and Rattle read both with one function | Edges: 101 field lines. CVE: 101 trailer lines |
| 431 for a field section past 64 KiB, in a head or a trailer section | 400 instead. Split the same way | Edges: a head of 65,537 bytes. CVE: a trailer section of 65,537 bytes |
| A 505 says why in a short text | The body is empty. Same in all three | Edges: `HTTP/2.0` gets a short text. Fuzzer |
| No empty label in a host name | The check is off. Same in all three | Edges: `Host: .` |
| 414 for a request line past 8,192 bytes ([#133](https://github.com/davidfowl/wirelab/issues/133)) | 400 instead. C# and Rattle change the last line of the status function. Blood has two ways to a 414 there, so its call is removed | Edges: a request line of 8,193 bytes. Fuzzer |
| 501 when the method never ends (#133) | 414 instead. Same in all three | Edges: a method of 9,000 bytes |
| One set of credentials in a field ([#130](https://github.com/davidfowl/wirelab/issues/130)) | The check is off. C# calls it once for each of the two fields, and only the `Authorization` call is removed. Blood and Rattle have one call | Edges: two `Basic` values joined with a comma. Fuzzer |
| A quoted comma in credentials is data (#130) | Quotes are ignored. Same in all three | Edges: a `Digest` value with a quoted comma gets 400. Fuzzer |

"Edges" is [framing_edges.py](../tests/library/framing_edges.py), which stops at its first failure. "CVE" is [cve_public.py](../tests/library/cve_public.py), which lists every row that fails. The counts leave out rows that failed on a timeout, because a slow machine can cause one. For the fuzzer, the altered server must be the odd one out and the shortened input must break the rule that was removed.

[check-targets.py](check-targets.py) uses the same helper for eight more rules on `https` targets, the host a handler sees and the `Upgrade` line of a 426. It names each rule and the message its build must cause, for all three languages.

### What the altered builds taught us

- **No test of the public servers compared the text of a 505.** Only the protocol fixtures and the fuzzer did. The framing edge test now has a row for it, and one for `HEAD`.
- **The fuzzer alone does not reach every rule.** Its grammar makes no empty host label, no field section over the limit and no method of 8,192 bytes. The framing edge test catches those builds in all three languages.
- **One check had gone stale.** The altered C# build that keeps the connection after a refused request now sends three replies, not two, so `check-cve-public.py` stopped with an error on `main`. The build was still caught. The expected row is corrected.
- **A timeout is weak evidence.** The build in which a lone CR ends a line failed two of its three required rows only by waiting. It now has to fail on two rows with an extra reply.
- **The same edit is not always possible.** Without its `Content-Length` check, Blood still compares the two values, so `5, 6` stays refused. C# and Rattle have no second comparison, so their altered builds take the first value. Without the one-line rule for `Transfer-Encoding`, all three still join the lines into one list, so two `chunked` lines are refused anyway. A coding we do not know, then `chunked`, is what shows the missing rule.

### C# only

These rules have an altered C# build and none in Blood or Rattle ([#138](https://github.com/davidfowl/wirelab/issues/138)).

| Rule removed | Caught by |
|---|---|
| A lone CR does not end a line | CVE |
| A limit on the size of a trailer section, and on its number of lines (two builds) | CVE |
| A chunk extension is read before it is refused | CVE |
| `chunked` together with a length is refused | CVE |
| The connection closes after a refused request | CVE |
| A body cut short gets an error, also when the handler ignores it | CVE |
| No space inside `Content-Length` | Edges |
| A chunk size does not wrap at 32 bits | Edges |
| One empty line before a request is skipped, and only one (two builds) | Edges |
| One `Authorization` field | Edges |
| An HTTP/1.0 connection closes after its reply, and gets no 100 (two builds) | Edges |
| A field name of one letter is accepted | Edges |
| An error reply has no body | Edges |

#### Running them

`verify.sh` runs all four: `python evidence/check-fuzz.py`, `check-framing-edges.py`, `check-cve-public.py` and `check-targets.py`. The first three take a language and rule names to run only those, such as `python evidence/check-fuzz.py blood "accept a bare LF as a line end"`; `check-targets.py` takes a language only.

On 26 December 2026, on four CPUs shared with other work, they took 229 s, 142 s, 460 s and 196 s, about 17 minutes in all. They test 95 different alterations, some of them in more than one checker, in 144 runs. Some altered builds in the CVE test make the server wait, and each such row runs into its 5 second limit.

## Not done

- The second stage over all 168 survivors, and over the other C# files.
- `mutate.py` for Blood and Rattle. It only knows C#. The altered builds in the section above are chosen by hand.
- Sorting survivors into missing test, dead code and no difference.
