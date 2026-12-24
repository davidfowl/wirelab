[Tests](../README.md) / **HTTP/1.1 client fixtures**

# What does a client deliver?

[Build the three protocol fixtures](../../comparison/boundary#reproduce-the-run), then run these commands from the repository root. The tests own loopback port 18093. They start each client, check the requests it sends and write the responses directly.

```sh
source env.sh
export RATTLE_EXE=src/rattle/bazel-bin/wire
python -m tests.client.client_pipeline
python -m tests.client.sections
python -m tests.client.dispatch_checks
python -m tests.client.notice_checks
python -m tests.client.retry_checks
```

| Test | What a passing run checks |
| --- | --- |
| [Pipelines](client_pipeline.py) | Ordered final fields, exact body bytes, a 16-request window and closure during a response |
| [Response sections](sections.py) | Every nonempty incomplete prefix and every two-write cut of one 134-byte chunked reply, including three same-name trailers and an empty value |
| [Dispatch](dispatch_checks.py) | HEAD and GET association across two windows, hints and retries |
| [Informational responses](notice_checks.py) | Interim status codes, the local limit and connection closure |
| [Retries](retry_checks.py) | Which unanswered requests can be retried after a clean close and which partial replies must fail |

## Inspect the final fields

The buffered client fixtures in [C#](../../src/csharp/FixtureExchange.cs), [Blood](../../src/blood/exchange.blood) and [Rattle](../../src/rattle/src/client.rs) accept `pipeline-fields GET HEAD`. This selects the same request pipeline as `pipeline GET HEAD` and adds an ordered field block before each successful result. It is a test interface. The clients connect to the local test origin and request numbered paths.

For example, a GET with three content bytes produces the following record. Escapes show the exact delimiters.

```text
link:</a>; rel=first; title="a,b"\r\n
link:</b>; rel=last\r\n
x-label:red:blue\r\n
content-length:3\r\n
\r\n
200 3\n
abc
```

Names are lowercase. Only surrounding spaces and tabs are stripped from values. Each occurrence has its own line. After the empty line, read the status and byte count up to LF, then exactly that many body bytes. The next record starts immediately. A HEAD response has a body count of zero even when its fields include a nonzero Content-Length.

The `pipeline-fields` records expose the initial fields of the final response. The [103 and interrupted trailer control](../../spec/RESPONSE-FIELDS.md#what-did-the-clients-publish) checks the distinction. The [production replay](../../comparison/boundary#did-the-clients-get-the-same-fields) compares every occurrence with the captured wire bytes from seven servers.

## Preserve both field sections

Use `pipeline-sections GET GET` to include a **second** field block immediately after the initial block, before the status and length. Each block ends with its own empty line, including when no trailer was sent. For a chunked response with no content the fixture can return

```text
transfer-encoding:chunked\r\n
trailer:X-Note\r\n
x-note:start\r\n
\r\n
x-note:end\r\n
\r\n
200 0\n
```

The client publishes neither block until it accepts the complete response. [The production comparison](../../comparison/boundary#can-the-server-send-response-trailers) checks both blocks and the following GET. [The relay model](../../tla#can-a-relay-change-which-fields-arrive) also tests cases where an announced trailer never arrives.
