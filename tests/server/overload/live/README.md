[Pressure decisions](../) / [Overload policy](../../../../spec/OVERLOAD.md)

# Which request sees the new sample?

A host can change its mind about *future* requests after an upload gets
permission to proceed. It still owes the first client a response.

```mermaid
sequenceDiagram
    participant A as Uploader
    participant S as C# listener
    participant B as Second client
    A->>S: POST with Expect
    S-->>A: 100 Continue
    Note over S: Host reports memory 950 / 1000
    B->>S: POST with Expect
    S-->>B: 503 and close
    A->>S: Four body bytes
    S-->>A: 200 with those bytes
```

## Repeat the check

Run from the repository root. Build with .NET 11 first so that the
disposable control can restore from the same package cache offline.

```sh
source env.sh
(cd vigil && blood build -o bin/vigil)
dotnet build tests/server/overload/live/csharp -c Release
python tools/netns.py python -B tests/server/overload/live/check.py
vigil/bin/vigil judge spec/vigil/overload_listener.vigil \
  spec/vigil/traces/overload_csharp.trace --unit ms
```

The [driver](check.py) starts a [host](csharp/Program.cs) with two loopback
listeners sharing a publisher. The host echoes a command only after applying
it. The driver records acknowledged readings and replies, including the first
interim status. Use `--record /path/to/result.trace` to save a fresh recording.
Ticks give the order of observations. The synthetic clock changes only
sample age. Socket deadlines still use real time.

| Check | What would fail |
|---|---|
| [Vigil recording](../../../../spec/vigil/traces/overload_csharp.trace) | Withdrawing the first upload, sending Continue on the second, counting three GETs as fresh readings, staying closed after three cool intervals or letting a pipelined successor run during Drain. |
| Recovery | A second cool reading opens one interval early, or a warm reading leaves a partial streak intact. |
| Expiry | At 1,999 ms a GET is still refused. At 2,000 ms it succeeds, but two pending four-byte uploads still exhaust the eight-byte budget. A separate case has no reader during the gap. |
| Admission | Check 404 and 413 before pressure. Verify 503 before immediate or on-read Continue, count callbacks and overload outcomes, and check the next request on a reused connection. |
| Handoff | A granted CONNECT or Upgrade still echoes a byte while new handoffs get 503 in Drain and Refuse. |
| [Host cancellation](csharp/Pending.cs) | Returning a pending callback's slot or byte early, or failing to return either when it finishes. |

The driver also rebuilds the library with the drain-close assignment
removed. The [Vigil rule](../../../../spec/vigil/overload_listener.vigil)
must reject that run specifically for `closed`. The altered run must
match the ordinary trace except for the close header and the extra bytes.
A build failure or a timeout fails the test.

These are controlled readings. They establish neither a sampling rate nor
a performance benefit. The [race model](../../../../spec/vigil/overload.vigil)
covers simultaneous arrival and publication separately. This recording
does not establish which thread wins a real race.

## Which build did we check?

On Linux x86-64 with .NET SDK 11.0.101, we built the C# sources at
[2e9aeab3](https://github.com/davidfowl/wirelab/commit/2e9aeab3)
in Release mode. We reused the conformance library by building the host
with `-p:BuildProjectReferences=false` after the library build and checking
the resulting copies with `cmp`.

| Artifact | SHA-256 |
|---|---|
| Http11.dll in the example, store, public adapter and test host | `9cb17e6c0e9c84867aaa49b44462cefc4533c25c9b7ec58b4d8625e82e5390d8` |
| Listener.dll | `145ebae2c2a4b38ae83bb5cb1f3b99098756caf061669a5f9a434b83cc60291f` |
| [Recording](../../../../spec/vigil/traces/overload_csharp.trace) | `35c674ae68c2d54c8fb2e08df089355e428879d6b399015204bdd1cf41c6d3d8` |

All 3,908 server schedules passed on the fixed C# configuration.
The opt-in host passed the live checks above, including the extra
recovery probes. The altered library failed the closing rule. The
[scenario](../../../../spec/vigil/overload_listener.vigil) has one
scripted order and five mutants. Vigil checked 30 states per scenario
without reduction and caught all five.

Reviewer `pressure_independent` built 2e9aeab3 from a separate archive,
reproduced the recording byte for byte and caught the altered library.
They also pointed out that the recording leaves the second cool interval
unobserved. Changing only the test host's recovery count from three to
two still produced the same recording. The extra GET in `recovery` caught
the premature 200. The reviewer independently observed the expected
statuses on the correct build with a GET after every publication.
