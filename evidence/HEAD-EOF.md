# Can a parser promise that the peer will receive a 400?

Our [request head policy](../spec/STREAMING.md#an-incomplete-request-head)
distinguishes idle EOF, a partial head and a complete head. We compared
the same 50-byte GET on five local listeners. The client calls
`shutdown(SHUT_WR)` immediately after sending a prefix and continues
reading. There are 51 cuts, three schedules and three repeats per cut.
The serial case waits for a full 200 before sending the prefix. The
pipelined case puts the full first request and the prefix in one write.

## Incomplete prefixes only

Each row covers 49 proper nonempty prefixes with three trials apiece
per schedule. Counts show the number of 400 responses out of 147.
They are observations on this machine. They are not reliability estimates.

| Listener | Fresh | Pipelined | Serial |
|---|---:|---:|---:|
| Go 1.27.5 net/http | 147 | 138 | 138 |
| Kestrel .NET 11.0.1 comparison app | 9 | 8 | 124 |
| Direct C# .NET 11 | 147 | 147 | 147 |
| Direct Blood | 147 | 147 | 147 |
| Native Rattle | 147 | 147 | 147 |

On Go the nine silent cases in each reused schedule were cuts one to
three. The installed server loop reads ahead with `Peek(4)` before a
subsequent request and returns on error. The pinned [Go checkout](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L2304-L2325)
also probes four bytes. The [request parser](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/request.go#L1199-L1214)
distinguishes initial EOF from EOF after a line. The installed toolchain
and the checkout are separate sources.

In 139 incomplete pipelined trials the Kestrel comparison app produced
no first response. The peer cannot infer whether the parser reached the
second request. Even on a fresh socket, all three *complete* controls
with immediate shutdown had no reply. These observations cannot establish
what the parser accepted. The pinned [HTTP/1 reader](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1Connection.cs#L882-L897)
distinguishes pending, parsing the request line and parsing headers.
Its [transport completion callback](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1Connection.cs#L131-L136)
can abort output. This suggests a timing explanation. These counts alone
cannot establish the event ordering. We ran the installed .NET runtime
with the local comparison middleware. The source checkout was reviewed separately.

The direct listeners passed all 1,377 observations including idle and
complete controls. We check response status and the prior GET body
where applicable. The [separate exact EOF checks](../tests/server/head_eof_checks.py)
also check the 400 fields and absence of further bytes. A TCP reset,
cancellation or socket write failure can still prevent delivery. The
[compiled decision proof](../lean/HeadEOF.lean) ends before the actual
network effect. [RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8)
permits the server to send an error for incomplete requests. Differences
here are not evidence of vulnerabilities.

## Replay

Use the built project and free loopback ports 18090, 18092, 18094,
18095 and 18106. The runner opens only its own local listeners.

```sh
source env.sh
RATTLE_EXE=src/rattle/bazel-bin/wire python -u bench/eof/compare.py > ../scratch/observations.log
python bench/eof/summarize.py ../scratch/observations.log
python bench/eof/summarize.py
```

[Recorded results](../bench/eof/results.log) list cut positions in
ascending order from 0 to 50. The last command checks those saved data.

## Which parts of the compiled code should stay fixed?

A rerun against the current .NET 11 build broke an older EOF check. The compiler stored the exception and the rejection in local slots 35 and 36. Our decoder expected 33 and 34. None of those numbers has HTTP meaning.

The [extractor](../verification/eof_path.py) now binds each short local store to its actual slot after checking its type against method metadata. [Lean](../lean/EOFIL.lean) still checks the complete instruction patterns, including the branches, constants, calls and every matching reload. The `wrongReload` control changes just the operand of the load before `get_Status`. Reading the exception slot instead of the rejection slot fails recognition. A different instruction shape still needs review.

The [head check](check-head-eof.py) and [body check](check-eof.py) rebuild their Lean dependencies in a temporary directory. Run from the project root.

```sh
source env.sh
dotnet build verification/inspect -c Release
dotnet build src/csharp -c Release
python evidence/check-eof.py
python evidence/check-head-eof.py
```
