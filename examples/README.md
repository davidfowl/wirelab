# Write a handler

Choose one example and run its command from the repository root. All three listen on loopback port 8080 by default. Pass another port as the first argument to the program.

| Language | Application | Library |
| --- | --- | --- |
| [C#](csharp) | [Program.cs](csharp/Program.cs) | [Http11](../src/csharp/Http11) |
| [Blood](blood) | [main.blood](blood/main.blood) | [wire](../src/blood/application.blood) |
| [Rattle or Rust](../src/rattle/examples) | [hello.rs](../src/rattle/examples/hello.rs) | [http11](../src/rattle/src/lib.rs) |

The Rattle example lives inside its Bazel module so it can depend on the library target directly.

```sh
curl --http1.1 http://127.0.0.1:8080/
curl --http1.1 -I http://127.0.0.1:8080/
curl --http1.1 --data-binary 'hello world' http://127.0.0.1:8080/echo
```

The handler receives a complete request with ordered fields, decoded body bytes and separate trailers. It selects a status, headers and body. The server writes the date, length and connection fields, suppresses the body for HEAD and owns connection reuse. Invalid response metadata produces a single 500 and closes the connection.

Supply one entry per field, in order. The buffered response API reserves `Date`, `Content-Length`, `Transfer-Encoding`, `Connection`, `Trailer`, `Upgrade`, `Keep-Alive`, `TE`, `Proxy-Connection`, `Host` and `Expect` regardless of case. Reserving Host and Expect is a local restriction shared with the request writer. The [field guide](../spec/RESPONSE-FIELDS.md) explains what fits and how the three writers preserve repeated entries.

For HEAD, return the same representation as GET. The library uses its length and suppresses the body. Supply an empty body for 204, 205 and 304. The [response writer guide](../spec/OUTBOUND.md) explains the differences.

The echo handler adds `X-Observed-Note: yes` when it receives a separate trailer named `x-note` with the exact value `end`. This lets the [comparison](../comparison/boundary) check what reached the application without reflecting user input. A header with the same name has no effect.

These examples buffer the request and response. Choose a body limit appropriate for the application's memory budget. The request ceiling is 16 MiB and the connection ceiling is 100 requests. The [fixture programs](../docs/guide.md) exercise streaming, handoff and clients separately. See the [consumer tests](../tests/library) for observable behavior.
