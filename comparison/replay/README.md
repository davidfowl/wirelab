# Replaying other servers' wire tests

We replayed **1,639 requests** from the tests of Go, nginx, Kestrel, llhttp (Node's parser) and h11 against our C#, Blood and Rattle servers. The [results](RESULTS.md) compare each reply with the assertions in the upstream test source. We did not run any upstream server or test suite for this comparison.

Each case links to its upstream source. The [third-party notices](../../THIRD-PARTY-NOTICES.md) identify the revisions, adaptations and licenses.

| Path | What it is |
|---|---|
| [RESULTS.md](RESULTS.md) | What the runs showed, and what we did about each difference |
| [replay.py](replay.py) | The runner. One command per server. |
| [summary.py](summary.py) | Counts the verdicts, compares the three servers and checks that every difference has a reason |

| Suite | Cases | With the test's own bytes | What the upstream tests drive |
|---|---:|---:|---|
| [go](go/cases.json) | 202 | 133 | Go's `net/http` server, its request reader and its chunked reader |
| [nginx](nginx/README.md) | 383 | 211 | nginx, over a socket |
| [kestrel](kestrel/README.md) | 729 | 384 | Kestrel over an in-memory connection (531 cases), and its parsers alone (198) |
| [llhttp](llhttp/cases.json) | 262 | 164 | The parser inside Node's HTTP server |
| [h11](h11/cases.json) | 63 | 32 | A Python library that parses bytes and leaves I/O to its caller |

Each folder has `cases.json`, an `extract.py` that rebuilds it from the pinned source and `results/`. All but nginx have a `skipped.json` that says why each test we left out was left out. nginx's README lists its files. Kestrel, llhttp and h11 also have a `reasons.json`, which puts each differing case under one reason.

Without starting a server, `--self-test` checks the schema, request decoding, unique names and source links against [sources.lock](../../evidence/sources.lock). It also exercises the reply parser, comparison and send and receive loop over a local socket pair.

## Run it

From the repository root, with the example servers built as [tests/library/consumers.py](../../tests/library/consumers.py) expects:

```
python comparison/replay/replay.py --server csharp comparison/replay/go/cases.json
python comparison/replay/replay.py --server blood  comparison/replay/go/cases.json
python comparison/replay/replay.py --server rattle comparison/replay/go/cases.json
python comparison/replay/summary.py --reasons kestrel llhttp h11
```

Each command starts the server with `tests.interop.server`, sends every case on a fresh connection and stops the server. It writes `go/results/<server>.json` and `go/results/<server>.md`. The example servers use fixed ports 18096, 18097 and 18098. Run one command at a time, and pass `--port` if a port is taken.

Other ways to point it at a server:

```
python comparison/replay/replay.py --cmd "path/to/server {port}" --port 18123 --label mine CASES
python comparison/replay/replay.py --no-start --port 18123 --label mine CASES
python comparison/replay/replay.py --self-test comparison/replay/*/cases.json
```

With `--cmd`, `{port}` is replaced. If there is no placeholder the port is appended. `--only TEXT` replays the cases whose name contains the text. A suite takes a few minutes per server, because the runner waits one quiet second (`--idle`) after a reply before it decides the server kept the connection open, and five seconds (`--timeout`) when no reply comes.

The servers must serve `GET /` and `POST /echo`, as the example servers do.

## Case schema

A case file is a JSON list. Each case is an object:

| Key | Meaning |
|---|---|
| `name` | The upstream test name and sub-case. Unique in the file. |
| `source` | GitHub permalink to the file and lines at the pinned commit |
| `kind` | `framing`, `request-line`, `headers`, `host`, `expect`, `persistence`, `limits` or `other` |
| `request` | The exact bytes to send, as a JSON string |
| `requestBase64` | Used instead of `request` when the bytes are not valid UTF-8 |
| `requestParts` | Used instead when the request is very large: a list of `{"text": ...}`, `{"base64": ...}` and `{"repeat": "x", "count": N}` |
| `closeWrite` | Optional. The runner half-closes after the last byte, as the upstream test does. |
| `continueBody` | Optional. Bytes the runner sends after it sees `100 Continue`. `continueBodyBase64` also works. |
| `adapted` | Optional. Present when the bytes are not exactly the upstream test's. Says what changed. |
| `go` | What the upstream test asserts. The key is the suite's name, so an nginx file uses `nginx`. |

The expectation object holds only what the upstream test checks:

| Field | Meaning | Compared with |
|---|---|---|
| `status` | Status code of the first final reply | The first reply that is not 1xx |
| `statusFrom` | `handler` when the status comes from the upstream test's handler, not its server | Makes `status` not comparable |
| `rejected` | `true` when the upstream server refuses the request, `false` when it accepts it | See below |
| `closes` | Whether the server closes the connection | Whether we saw EOF or a reset before the quiet period ended |
| `served` | How many requests get a final reply | Count of final replies |
| `refused` | How many of those replies refuse the request | Count of final replies with a status in the list below |
| `interim` | 1xx codes before the first final reply. `[]` means the test asserts there are none. | The 1xx replies we saw |
| `connection` | Tokens of the `Connection` field in the first final reply. `[]` means absent. | The same, case ignored |
| `version` | HTTP version in the reply's status line | The same |
| `bodyError` | The upstream handler got an error reading the body. Not compared. | |
| `level` | `parser` when the upstream test calls a parser function, not a server | |
| `inferred` | Names of fields here that the upstream test does not assert directly | |
| `note` | One or two sentences on what the test asserts | |

The runner treats our server as having rejected a request when there is no reply, or the first final reply is 400, 408, 411, 413, 414, 417, 421, 431, 501 or 505. A 404 or 405 counts as accepted, because the request was parsed and routed. This is how a case can agree when Go's handler says 200 and our example server says 404 for the same `POST /`.

## Verdicts

For each case the runner compares every field it can.

- `agree`: at least one field was comparable and all of those match.
- `differ`: at least one field does not match. The table shows both values. A differ is a difference to explain. It may be a bug, a deliberate difference or a limit of the comparison.
- `unknown`: nothing was comparable. The reply is still recorded.

`closes` is not compared when the runner half-closed, because a server that closes after the client's EOF says little.

## What the Go cases are

133 cases carry bytes copied from Go's tests. `extract.py` reads the Go string literals from the source, applies the test's own helpers (`joinCRLF`, `writeMessage`, `reqBytes`, `fmt.Fprintf`) and fails if a fragment it expects is not in the cited lines. 69 more are marked `adapted`:

- 26 change the target to `/echo`. Go's tests post to `/` and its test handler reads the body. Our example servers read a body only at `/echo`.
- 7 add `Host: foo` to a parser test input that has no Host, so that a rejection is about the fault under test.
- 36 wrap chunked bodies from `internal/chunked_test.go` in a request. Go feeds those bytes to its chunked reader with no request around them.

The `adapted` text of each case says exactly what was changed.

Limits to keep in mind when reading results:

- 75 cases come from tests that call `ReadRequest` or the chunked reader directly (`level: parser`). Go's server uses the same code and answers 400 when it fails, but those tests assert no status. For these, `rejected` is the only comparable field, and 400 was not read from the test.
- Where `inferred` lists a field, the test asserts something close to it. For example a test that checks for `Connection: close` in the reply is recorded as `closes: true`.
- Several Go tests use an in-memory connection that ends when the bytes end. The runner keeps the connection open unless the case says `closeWrite`.
- 11 cases have nothing comparable and will always be `unknown`. Most are parser inputs with no Host field. They are kept so that the reply is on record.
- Go's tests that pause mid-request, change server settings or need a special handler are in `skipped.json`.

## What the llhttp cases are

llhttp's request tests are Markdown files. Each holds the input and the list of parser events it must produce. [extract.py](llhttp/extract.py) decodes the input the way [llhttp's own runner](https://github.com/nodejs/llhttp/blob/485eb19ecd469c37e40e3d5ae444415c7c4b2eae/test/md-test.ts#L153-L176) does and checks every recorded span against the decoded bytes. That covers all of `test/request/*.md` except 14 tests that pause the parser or tell it to skip a body.

- The test shows events, not a reply. An error before any message completes is recorded as `rejected: true`. Complete messages with no error are `rejected: false` with `served` and `refused` marked `inferred`.
- 164 cases carry the test's bytes. 98 are a second copy with `Host: localhost` added, because llhttp does not look at `Host` and ours refuse without it.
- 51 cases turn on one of llhttp's lenient modes. `llhttp.mode` names it. Node uses these modes only with `--insecure-http-parser` or the `insecureHTTPParser` option.
- 76 cases have nothing comparable. Most are the inputs without a `Host` that llhttp accepts, whose copies are compared. The rest stop inside a message.

## What the h11 cases are

[extract.py](h11/extract.py) reads the byte literals from h11's tests with Python's `ast` module and stops if a test function is neither used nor in `skipped.json`. h11 raises an error and writes no reply, so most cases compare only accepted or refused. 31 cases are adapted: 12 chunked bodies and 13 field lists are put behind a request head, 5 request objects are written out as bytes, and one endless header is cut at 64 KiB.

## How the three extractions were checked

We drew cases at random and compared the bytes and the expected outcome with the upstream test by hand: 31 from Kestrel, 22 from llhttp and 22 from h11. All matched. The same review found tests that `skipped.json` had described wrongly or not at all. Thirteen of those tests' inputs were added, and the Kestrel and h11 scripts now stop when a test is missing from both lists.

## Rebuild the cases

```
git submodule update --init --depth 1 -- comparison/sources/go
python comparison/replay/go/extract.py
python comparison/replay/replay.py --self-test comparison/replay/go/cases.json
```

`extract.py` reads the [pinned Go tree](https://github.com/golang/go/tree/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http) and rewrites `go/cases.json` and `go/skipped.json`. It accepts a path to another Go checkout as its argument.

The other suites work the same way, with the submodules `aspnetcore`, `llhttp` and `h11`. Every `extract.py` only reads files and takes another path to the upstream tree as its argument. The Kestrel, llhttp and h11 scripts take `--check` to compare with what is on disk.

## Add a suite

Put a `cases.json` in a new folder named after the upstream, with that name as the expectation key. Pin the upstream in `evidence/sources.lock`, run `--self-test` on the file, then replay it with the same commands.
