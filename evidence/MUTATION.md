# How many deliberate faults do the C# tests miss?

`python evidence/mutate.py FILE` changes one small thing in a C# source file, builds, and runs the tests. It repeats for every fault it can make: a flipped comparison, `&&` for `||`, a number raised by one, `true` for `false`, a removed call, a removed `throw`. A fault that no test notices is a missing test, or code that does nothing.

This is [#89](https://github.com/davidfowl/wirelab/issues/89). It covers `Server.cs`, `HttpRequestBody.cs` and `Application.cs`, which hold the connection loop, the request body and the response writer. Every survivor in them has a reason. The other C# files have not been tried.

We also [remove named rules by hand](#altered-builds-in-three-languages), in C#, Blood and Rattle.

## Results

Run on 26 December 2026. `Server.cs` and `HttpRequestBody.cs` are the source at [817c5c1](https://github.com/davidfowl/wirelab/tree/817c5c151105d0c7b69832fb8fc608558b0a1f0b/src/csharp), and `Application.cs` is the source at [5884d05](https://github.com/davidfowl/wirelab/tree/5884d0579a7fc6e4da0b1f078a3055500c4904d8/src/csharp). Line numbers in the reports refer to those commits, and lines added later were not tried. Rows for lines of `Application.cs` that did not change between the two commits were kept from a run on the older one.

| File | Faults | Did not compile | Caught | Survived | Rows |
|---|---:|---:|---:|---:|---|
| `src/csharp/Server.cs` | 440 | 19 | 343 | 78 | [stage 1](mutation/server-socket-free.csv), [stage 2](mutation/server-sockets.csv), [stage 3](mutation/server-slow.csv), [survivors](mutation/server-survivors.csv) |
| `src/csharp/HttpRequestBody.cs` | 19 | 5 | 14 | 0 | [stage 1](mutation/request-body-socket-free.csv) |
| `src/csharp/Application.cs` | 265 | 15 | 242 | 8 | [stage 1](mutation/application-socket-free.csv), [stage 2](mutation/application-sockets.csv), [survivors](mutation/application-survivors.csv) |

| Stage for `Server.cs` | Tried | Caught |
|---|---:|---:|
| 1. C# checks that call the library in process | 421 | 232 |
| 2. Fast public tests that start a server, then the [fuzzer](../tests/fuzz/README.md) | 189 | 102 |
| 3. The switch program, the fixture tests, the server gate, the idle slot and deadline tests | 30 | 9 |

In stage 1 the simulation caught 130 of the 232. In stage 2 [framing_edges.py](../tests/library/framing_edges.py) caught 76 of the 102. Stage 3 takes two to three minutes for each survivor. It ran on 30 of the 87 left after stage 2. For the other 57 we relied on reading the code.

In `Application.cs` stage 1 caught 183 faults and stage 2 caught 59. Stage 3 was not run on the last 8.

A failure counts only if it repeats and an unchanged copy then passes the same check twice. A check that runs out of time gets a third run with three times the limit. One fault in `Server.cs` and one in `HttpRequestBody.cs` were caught only that way, and the report says "(hung)". Both make a loop that never ends.

## Why 86 faults survive

Each row of [server-survivors.csv](mutation/server-survivors.csv) and [application-survivors.csv](mutation/application-survivors.csv) has a verdict and a reason. The verdicts come from reading the code. No proof backs them. All 8 in `Application.cs` behave the same. These are the 78 in `Server.cs`:

| Verdict | Faults | Meaning |
|---|---:|---|
| Same behaviour | 60 | The altered server does the same thing. 19 of them only skip a cached name, and the general path makes the same string. Others remove a check that runs again before anything is published |
| Fixture only | 10 | Only [the test fixture](../src/csharp/FixtureApplication.cs) reaches this code. The public API never does |
| Hygiene | 4 | A rented array goes back without being cleared, or does not go back after a refusal |
| Other test | 3 | A slot that fails to start, and the outcome when a stop wins a race. [The startup experiment](../tests/server/shutdown/slot_start/) and [check-stop-window.py](check-stop-window.py) look at them with their own builds. We did not run those on these faults |
| No test | 1 | `NoDelay` set to `false`. It is a performance setting |

The ten fixture rows are paths in the shipped library that only our tests use: a direct switch, an early final reply, and a body that is drained or copied to a stream. Removing them is a change to the server and is left for another commit.

## Tests added because of survivors

| Fault that survived | New check |
|---|---|
| A stop no longer ends the listener call with a cancellation | [listener-stop](../tests/library/csharp/ListenerStopChecks.cs) |
| A reply that ends at the close is read wrongly | [close-delimited](../tests/library/csharp/CloseDelimitedChecks.cs) |
| Bytes that arrive exactly at the body deadline reach a streaming handler | A case in the [simulation](../tests/library/csharp/SimulationChecks.cs) |
| A length or chunk of exactly 16 MiB, or one byte more | Edges and [chunk-line](../tests/library/csharp/ChunkLineChecks.cs) |
| `Content-Length: 0` followed by a second, different length | Edges |
| A request line past the limit gets the wrong status when it also has a bad byte | Edges |
| A method with no target | Edges |
| One `Proxy-Authorization` field, or two blanks around a parameter, is refused | Edges |
| A duplex reply with a 204, 205, 304 or 600 | [response-edges](../tests/library/csharp/ResponseEdgeChecks.cs) |
| The connection stays open after a refused `CONNECT` | response-edges |
| A 103 with exactly 100 fields or 65,536 bytes is refused | response-edges |
| A trailer named `x-` is accepted, or one of two trailers is declared twice | response-edges |
| A duplex reply outlives the upload deadline, or a late reply still leaves | response-edges |
| A borrowed handler has no time limit of its own | response-edges |

"Edges" is [framing_edges.py](../tests/library/framing_edges.py). It runs on all three servers, and they agreed on every new case. None of the new checks found a bug in a server.

## What the blind faults taught us

- With equal time limits, a server with no handler timer passed every schedule, because the body timer was still running and cut the handler off at the same moment. The schedules now use four different limits and require each cut at its own.
- A fault can survive because the test is missing, because the code is unreachable, or because two different programs behave the same. Only the first is a gap.
- Most framing faults that no in-process check noticed were caught by one public test. The two kinds of test cover each other.
- `python evidence/mutate.py` can keep rows for lines that did not change: `--resume --carry COMMIT`. `--minutes N` stops after a while, and `--resume` goes on from there.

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
| No repeated `Content-Length` | C# and Rattle need two builds: the first value of `5, 6` counts, and a second line is accepted. Blood drops the once-only check for a second line. Its decimal reader independently refuses a comma | Edges: two lengths in one field, or the same length on two lines. Fuzzer, run on the first C# and Rattle builds and the one Blood build |
| 431 for more than 100 field lines, in a head or a trailer section | 400 instead. C# has one function for a head and one for trailers, so two builds. Blood and Rattle read both with one function | Edges: 101 field lines. CVE: 101 trailer lines |
| 431 for a field section past 64 KiB, in a head or a trailer section | 400 instead. Split the same way | Edges: a head of 65,537 bytes. CVE: a trailer section of 65,537 bytes |
| A 505 says why in a short text | The body is empty. Same in all three | Edges: `HTTP/2.0` gets a short text. Fuzzer |
| No empty label in a host name | The check is off. Same in all three | Edges: `Host: .` |
| 414 for a request line past 8,192 bytes ([#133](https://github.com/davidfowl/wirelab/issues/133)) | 400 instead. C# and Rattle change the last line of the status function. Blood has two ways to a 414 there, so its call is removed | Edges: a request line of 8,193 bytes. Fuzzer |
| 501 when the method never ends (#133) | 414 instead. Same in all three | Edges: a method of 9,000 bytes |
| One set of credentials in a field ([#130](https://github.com/davidfowl/wirelab/issues/130)) | The check is off. C# calls it once for each of the two fields, and only the `Authorization` call is removed. Blood and Rattle have one call | Edges: two `Basic` values joined with a comma. Fuzzer |
| A quoted comma in credentials is data (#130) | Quotes are ignored. Same in all three | Edges: a `Digest` value with a quoted comma gets 400. Fuzzer |
| A lone CR does not end a line | CR and any other byte end the line, and that byte starts the next one. Same in all three | CVE: 2 rows |
| A trailer section holds at most 64 KiB | No limit on its size. Same in all three | CVE: a trailer section of 65,537 bytes is served |
| A trailer section holds at most 100 lines | No limit on its lines. C# and Blood lift it for trailers only. Rattle lifts it for a head too, which it reads with the same function | CVE: 101 trailer lines are served |
| A chunk extension is read before it is refused | The size line is cut at the first `;`. Same in all three | CVE: 14 rows in Blood and Rattle |
| `chunked` together with a length is refused | `chunked` erases a length that came before it. Same in all three | CVE: 2 rows |
| The connection closes after a refused request | It stays open. C# and Blood keep it after every refusal in the request loop. Rattle returns from many places, so only a refused buffered body keeps it | CVE: the bytes after a broken body get a reply of their own |
| A body cut short gets an error, also when the handler ignores it | The end of the stream ends the body, and the handler runs. In Blood and Rattle the edit does not reach a body cut in its chunk framing | CVE: an unused body cut short of its length, or inside a chunk |
| No space inside `Content-Length` | Spaces are dropped. Same in all three | Edges: `1 0` counts as 10 |
| A chunk size does not wrap at 32 bits | It wraps. Same in all three | Edges: `100000005` counts as 5 |
| One empty line before a request is skipped, and only one | Two builds: every empty line is skipped, or none. Same in all three | Edges: two empty lines, or one |
| One `Authorization` field | A second one is accepted, and each value is still checked. Same in all three | Edges: two `Authorization` fields |
| An HTTP/1.0 connection closes after its reply | It stays open. Same in all three | Edges: a request without `Host` gets no close in 5 s |
| An HTTP/1.0 client gets no 100 | `Expect` counts. Same in all three | Edges: two replies |
| A field name of one letter is accepted | It is refused. Same in all three | Edges: `X: 1` gets 400 |
| An error reply has no body | It has three bytes. Same in all three | Edges: a space inside `Content-Length` |

"Edges" is [framing_edges.py](../tests/library/framing_edges.py), which stops at its first failure. "CVE" is [cve_public.py](../tests/library/cve_public.py), which lists every row that fails. The counts leave out rows that failed on a timeout, because a slow machine can cause one. For the fuzzer, the altered server must be the odd one out and the shortened input must break the rule that was removed.

[check-targets.py](check-targets.py) uses the same helper for eight more rules on `https` targets, the host a handler sees and the `Upgrade` line of a 426. It names each rule and the message its build must cause, for all three languages.

### What the altered builds taught us

- **No test of the public servers compared the text of a 505.** Only the protocol fixtures and the fuzzer did. The framing edge test now has a row for it, and one for `HEAD`.
- **The fuzzer alone does not reach every rule.** Its grammar makes no empty host label, no field section over the limit and no method of 8,192 bytes. The framing edge test catches those builds in all three languages.
- **A control can miss the code that runs.** Blood gained two more ways to read a request body. Five controls still changed only the first, or no longer compiled, and nobody noticed because no scheduled run includes them. They now change every reader ([#363](https://github.com/davidfowl/wirelab/issues/363)).
- **One check had gone stale.** The altered C# build that keeps the connection after a refused request now sends three replies, not two, so `check-cve-public.py` stopped with an error on `main`. The build was still caught. The expected row is corrected.
- **A timeout is weak evidence.** The build in which a lone CR ends a line failed two of its three required rows only by waiting. It now has to fail on two rows with an extra reply.
- **A server that keeps a refused connection does different things in each language.** After a broken chunked body, C# sends three replies where Blood and Rattle send two, because each stops reading at another byte. After a refused head, Blood does not consume the bad line, so it refuses the same bytes until its limit of 100 requests. The test expects one reply and a close, so it catches all of them. The checker names the replies for each language ([#138](https://github.com/davidfowl/wirelab/issues/138)).
- **The same edit is not always possible.** Without its `Content-Length` check, Blood still compares the two values, so `5, 6` stays refused. C# and Rattle have no second comparison, so their altered builds take the first value. Without the one-line rule for `Transfer-Encoding`, all three still join the lines into one list, so two `chunked` lines are refused anyway. A coding we do not know, then `chunked`, is what shows the missing rule.

### Running them

`verify.sh` runs all four: `python evidence/check-fuzz.py`, `check-framing-edges.py`, `check-cve-public.py` and `check-targets.py`. The first three take a language and rule names to run only those, such as `python evidence/check-fuzz.py blood "accept a bare LF as a line end"`; `check-targets.py` takes a language only.

On 26 December 2026, on four CPUs shared with other work, they took 229 s, 142 s, 460 s and 196 s, about 17 minutes in all. They tested 95 different alterations, some of them in more than one checker, in 144 runs. The Blood and Rattle builds added since ([#138](https://github.com/davidfowl/wirelab/issues/138)) make that 125 alterations in 174 runs. The framing edge and CVE checkers were rerun in full and caught their 113. The other two did not change. Some altered builds in the CVE test make the server wait, and each such row runs into its 5 second limit.

## C17 progress on [#333](https://github.com/davidfowl/wirelab/issues/333)

At [cbc81449](https://github.com/davidfowl/wirelab/commit/cbc81449),
two runs of `python3 evidence/check-c17.py` each detected all 18 changes.
The [runner](check-c17.py) builds and runs each original observer before
linking it with one changed object. A timeout, a compiler error or a
different assertion fails the run. Use `--reader` for the 12 reader changes.

| Observer | Changes detected |
| --- | --- |
| Section scanner | Shorter line, section or field limits, lost suffix, wrong 501 or 414, refusal of a one-letter name |
| Request head and target | Refusal of a transfer parameter or authority form |
| Exchange | Refusal of a tunnel, handoff or reuse at a valid transition |
| Connection | Missing 505 text, refusal of an exact budget fit, excess capacity, missing grant, late body credit or early write timeout |

### What reached the socket?

At [09142570](https://github.com/davidfowl/wirelab/commit/09142570),
two runs of `python3 evidence/check-c17.py --sockets` each caught seven
changes with the unchanged [framing checks](../tests/library/framing_edges.py).
Run on loopback as part of `src/c/check.sh`. The original must pass every
selected row. Each changed listener must produce the exact expected
mismatch. Four changes also appear in the direct run, so the two runs
cover 21 distinct changes.

| Public row | Required result | Changed result |
| --- | --- | --- |
| Method of 9,000 bytes | 501 | 414 |
| Long target after an empty line | 414 | 400 |
| Request line of 8,193 bytes | 414 | 400 |
| One-letter field name | 200 | 400 |
| HTTP/2.0 GET | 505 with explanation | 505 with empty body |
| 101 fields or a 65,537-byte head, separate builds | 431 | 400 |

The first attempt paired the 8,193-byte line with the change to target
handling. It still passed. That line reaches the limit in the version,
after the target has ended. The longer target reaches it before the next
space. Keeping both rows guards the two paths that produce 414. Match
the input to the decision before counting a rule as covered. The rest
of the [shared table](#altered-builds-in-three-languages) remains open.

### Additional C17 socket checks

At [f296847e](https://github.com/davidfowl/wirelab/commit/f296847e),
two repeats of `python3 evidence/check-c17.py --sockets` each caught
nine builds across 11 cases. Refusing one leading empty line changed a
200 to 400. Adding three bytes to an empty error reply kept the status
but failed the body check. The two builds changing 431 to 400 now have
to fail both the head checks above and the corresponding
[public trailer cases](../tests/library/cve_public.py) for CVE-2023-46589.

Head and trailer checks share a scanner. They produce error replies through
different paths, so testing a head alone could miss a wrong trailer
response. Count each scanner change once. Including the 18 direct
controls and subtracting four overlaps gives 23 distinct changes.

### C17 Early Hints

Two additional [connection controls](check-c17.py) bring the total to
20 direct and 25 distinct changes. One restarts the write clock for the
final response after a hint. The other skips the charge for a suppressed
HTTP/1.0 hint. The [direct tests](../src/c/tests/test_connection.c) require
the original deadline and exactly one callback with a limit of one.

The first combined run caught the earlier write-deadline change at a
new hint assertion. The runner rejected that result because it no longer
demonstrated the original boundary. The original deadline check now runs
first. Keep the named assertion when adding overlapping checks.

### C17 listener capacity

Two runs of `python3 evidence/check-c17.py --sockets` caught all ten
changed listeners. The [isolation observer](../tests/library/isolation.py)
first required a waiter to stay queued behind 512 active uploads. The
runner then linked a temporary object with one more slot. Only
`OverCapacity` counts as detection. The observer checks every original
holder before reporting that the extra client was served. Together with
the direct checks, this brings the C count to 26 distinct changes.

### C17 short stream

The [short producer test](../src/c/tests/test_connection.c) commits one byte
of a promised three, then stops. Its successful send must advance to
staged shutdown. Returning failure immediately bypasses the drain. The
runner requires the assertion at `wl_written(&c, 6, 3)` to catch this
change. This makes 21 direct and ten socket changes with four overlaps,
or 27 distinct changes. The wire case alone passed three isolated repeats
on the older branch despite an earlier reset.

### C17 quoted commas and target decisions

At [6467306b](https://github.com/davidfowl/wirelab/commit/6467306b),
the unchanged framing observer caught a 400 for a valid quoted comma.
The [target observer](../tests/library/targets.py) caught two more changes.
One returned 400 for a cleartext HTTPS target instead of 421. The other
required a lowercase scheme and failed on the uppercase HTTP authority
row. Both changes still refuse HTTPS. These observations establish status
and case handling only. They do not exercise every change in the shared
target table.

The runner keeps the original executable separate from the changed one
so a later baseline check always runs against the original. The 21 direct
and 13 socket changes overlap in four places, giving 30 distinct builds.

## Not done

- The other C# files, among them the client, the switch and the duplex code.
- Lines of `Server.cs` changed since 817c5c1, such as the header selection of [#251](https://github.com/davidfowl/wirelab/issues/251).
- `mutate.py` for Blood and Rattle. It only knows C#. The altered builds in the section above are chosen by hand.
