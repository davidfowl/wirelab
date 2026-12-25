# Request cases read from nginx-tests

[cases.json](cases.json) holds 211 raw requests taken from nginx's own Perl test suite, with what each test asserts about nginx's reply. They are the input for replaying the same bytes against the C#, Blood and Rattle servers ([#76](https://github.com/davidfowl/http11/issues/76)). The file also holds 172 adapted copies, so it has 383 entries. The [shared runner](../README.md) reads it as it is.

## What was and was not done

- The cases were read from [nginx-tests](https://github.com/nginx/nginx-tests/tree/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b) at the pinned commit `a4a6bbd1163ea0dc833ef5d22dcbe635c505833b`.
- nginx was not built or run. No nginx test was run. The `nginx` field of a case is what the test source says nginx should do, not something we observed.
- Our three servers were not run. The replay had not been run when this directory landed. There are no results here yet.
- The nginx version at the pinned nginx commit `52f869bc2629281372a8cf5756881d467afec23b` is 1.31.12, read from `src/core/nginx.h`. Every version gate in the cited tests is at or below that, so the gated expectations apply. Each gated case records the gate in `nginx.since`.

[extract.py](extract.py) built the file. The requests are written out in it by hand, following each test's Perl. For each case it checks that the test's name and its quoted Perl argument appear in the cited lines, and stops if one does not. That ties each case to its lines. It does not run Perl, so a mistake in how a helper was read would not be caught. To rebuild:

```
git submodule update --init --depth 1 -- comparison/sources/nginx-tests
python comparison/replay/nginx/extract.py
```

## Replay it

Not done yet. When the test ports are free, from the repository root, one server at a time:

```
python comparison/replay/replay.py --server csharp comparison/replay/nginx/cases.json
python comparison/replay/replay.py --server blood  comparison/replay/nginx/cases.json
python comparison/replay/replay.py --server rattle comparison/replay/nginx/cases.json
```

The runner sends the `request` of every entry and compares the reply with the `nginx` object. It ignores the other fields described below. Two things decide how much a run can say:

- **Targets.** Our example servers serve `GET /` and `POST /echo`. Most nginx tests use other paths.
- **Line endings.** 108 of the 211 requests end their lines with a bare LF. See [below](#how-the-helpers-expand).

So each case whose target or line endings can be changed without touching what the test is about has a second entry named `<name> [adapted: ...]`. Its `request` holds the changed bytes and its `adapted` text says what changed. Its `nginx` object is the original's. 105 copies change only the line endings, 62 only the target and 5 both. `--only "[adapted"` replays just the copies.

## Check the file

```
python comparison/replay/nginx/check_cases.py
```

It needs no network and starts nothing. It checks the field names and types, that each request decodes to bytes, that names are unique, that every permalink is pinned to the commit in [sources.lock](../../../evidence/sources.lock), that `lineEndings` matches the bytes, that each CRLF form is the request with only bare LFs changed, that `requestAdapted` differs from `request` only in the request target, and that each adapted copy holds exactly the bytes and expectation its original gives. If `comparison/sources/nginx-tests` is checked out at the pin it also checks that the cited line ranges exist. It does not check that the bytes match the Perl source.

The runner's own `--self-test` also passes on this file. It prints a note for each field the runner does not use.

```
python comparison/replay/replay.py --self-test comparison/replay/nginx/cases.json
```

## Fields

The runner's schema is in [the folder above](../README.md#case-schema). The 211 original entries carry more:

| Field | Meaning |
|---|---|
| `name` | Test file, a colon and the test's own name. A line number is added where a file uses one name twice. |
| `source` | Permalink to the assertion at the pinned commit. |
| `helper` | Permalink to the local helper that builds the request, when the test uses one. |
| `request` | The exact bytes the test sends, as a JSON string. Used only when every byte is ASCII. |
| `requestBase64` | The same, base64, when any byte is above 0x7F. Two cases. |
| `version` | Version of the request: `1.0` or `1.1` when the first request line carries it. Otherwise the token under test (`1.2`, `2.0`, `0.9` for no version, `invalid`, `none`). |
| `kind` | One of `framing`, `request-line`, `headers`, `host`, `expect`, `persistence`, `limits`, `other`. |
| `path_neutral` | `true` when the request target is not what the test is about. Absent otherwise. |
| `requestAdapted` | Present with `path_neutral`. The same bytes with each target rewritten to `/`, or to `/echo` for POST. Nothing else changes, including the method: several nginx tests send GET with a body. |
| `lineEndings` | `lf`, `crlf`, `mixed` or `none`, computed from `request`. |
| `requestCrlf`, `requestAdaptedCrlf` | Not from nginx-tests. The request with each bare LF turned into CRLF. Present for all 108 `lf` cases and for two of the three `mixed` cases, where the bare LF is an accident of how the test builds a header. |
| `nginx` | What the test asserts. See the next table. |

An adapted copy carries only `name`, `source`, `kind`, `request`, `adapted` and `nginx`.

The first eight `nginx` fields are the runner's and are compared. The rest are ours and are only recorded.

| `nginx` field | Meaning |
|---|---|
| `status` | Status the test asserts. |
| `statusFrom` | `handler` is the runner's word for a status the upstream server did not choose. Here it means the test's configuration produced it (`return 204`, a static file, a proxied location). The runner then compares only accepted or refused. |
| `rejected` | `true` when the asserted status is one the runner counts as a refusal (400, 413, 501 here). `false` when nginx serves the request. Absent for the three 405 cases and where the test does not show it. |
| `closes` | `true`: the test passes only if nginx closes the connection. `false`: the reply says the connection stays open. Absent: not shown by the test. |
| `served` | Number of final replies on the connection that the assertion needs. |
| `interim` | `[100]` or `[]`: the test asserts a `100` interim reply is or is not sent. |
| `inferred` | Fields above that follow from how the test reads the reply, not from an assertion of their own. `closes` is always here. |
| `note` | One or two sentences, including each directive the expectation depends on. |
| `not_status` | The test asserts this status does not appear. |
| `todo`, `wanted_status` | The test wants this status but marks it TODO with no version, so nginx is expected not to send it. Two cases, both 417. They carry no `status`. |
| `since` | nginx version from which the test expects this. |
| `parser` | `control-api` for cases from `control_api.t`. See below. |
| `host` | The normalised host the test expects nginx to derive. |
| `body_echo` | The test asserts the reply body contains the request body. |
| `header_dropped` | The test asserts an upstream did not see the header. |
| `dynamic_port` | The request holds a port the test picks at run time. The value written here is the first choice. |

## How the helpers expand

All line numbers are in [lib/Test/Nginx.pm](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/lib/Test/Nginx.pm) at the pin.

- `http($request)` ([L863-L870](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/lib/Test/Nginx.pm#L863-L870)) writes the string as it is ([L907-L908](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/lib/Test/Nginx.pm#L907-L908)) and then reads until end of stream under an 8 second alarm ([L929-L953](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/lib/Test/Nginx.pm#L929-L953)). If nginx does not close in time the reply is undefined and a `like` assertion fails. That is why most cases say `closes: true`. The close is implied by the helper. No test asserts it on its own.
- `http_get('/x')` ([L845-L852](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/lib/Test/Nginx.pm#L845-L852)) sends `GET /x HTTP/1.0\nHost: localhost\n\n`. `http_head` ([L854-L861](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/lib/Test/Nginx.pm#L854-L861)) is the same with `HEAD`.
- `http(..., body => $b)` writes `$b` in a second write, after `sleep` seconds if given ([L910-L916](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/lib/Test/Nginx.pm#L910-L916)).
- `CRLF` is `"\x0d\x0a"` and `LF` is `"\x0a"`, both from Perl's `Socket` module.
- `port(8083)` tries 8083 first and picks another port only if it is taken ([L438-L468](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/lib/Test/Nginx.pm#L438-L468)).

**Line endings.** The helpers above are Perl here-documents, so their lines end in a bare LF, not CRLF. 108 of the 211 cases are like that, among them all of `http_host.t` and `http_uri.t`. nginx accepts a bare LF. A server that does not will answer every one of those the same way and the case will say nothing about hosts or targets. The `requestCrlf` fields and the `CRLF` copies exist for that reason. They are our edit and nginx-tests never sends them.

**Single-quoted Perl.** In `'example.com/\:552'` and `'\e/xample.com'` the backslash is a literal byte. In `'example.net:$p'` the `$p` is literal text.

## Where the cases come from

| File | Cases | What the test covers | Directives the expectations depend on |
|---|---|---|---|
| `http_host.t` | 60 | Host line and absolute-form authority: 28 refused with 400, 32 accepted | Accepted cases: `return 200 $host` gives the status and body |
| `http_uri.t` | 19 | Percent signs, dot segments, fragments, absolute-form, space and control bytes | Accepted cases: `return 204` and `add_header` |
| `merge_slashes.t` | 2 | Dot segments after doubled slashes | `merge_slashes off` |
| `http_method.t` | 4 | TRACE and CONNECT refused | none |
| `http_max_headers.t` | 2 | Five header lines served, six refused | `max_headers 5` |
| `ignore_invalid_headers.t` | 6 | Bad header names | Four 400 cases: none. Two underscore cases: the default `ignore_invalid_headers on` |
| `http_expect_100_continue.t` | 5 | `Expect: 100-continue`, HTTP/1.0, unknown expectations | none for the interim reply |
| `body.t` | 4 | Pipelined requests with bodies, 413, a body left unread before the next request | `client_max_body_size 1k`, `client_header_buffer_size 1k`, `error_page` |
| `body_chunked.t` | 10 | The same with chunked bodies, a runaway chunk, bad Transfer-Encoding values | `client_max_body_size 1k` for the 413 only |
| `perl.t` | 2 | Chunk size `ak` | none for the 400; the locations use embedded Perl |
| `client_body_early_read.t` | 10 | POST bodies echoed, 413, pipelined POSTs, `Expect` with a body sent at once | `client_body_early_read 1`, `client_max_body_size 256` and `10` |
| `http_header_buffers.t` | 4 | Long header and long target, alone and after a pipelined request | `client_header_buffer_size 128`, `large_client_header_buffers 5 256` |
| `http_headers_multi.t` | 24 | Repeated header lines: 15 refused with 400, 9 accepted | Accepted cases: `return 204` |
| `http_keepalive.t` | 1 | An HTTP/1.1 reply says keep-alive | `keepalive_requests 2`, `keepalive_timeout 1 9` |
| `http_request_port.t` | 3 | Port in the target and in Host | `add_header` only |
| `tunnel.t` | 12 | Malformed CONNECT authorities | `tunnel_pass`; needs the `tunnel` module |
| `control_api.t` | 43 | Versions, protocol names, schemes, NUL, stray CR, oversize line | The control API listener, `-l` |

By kind: 79 request-line, 68 host, 20 headers, 17 framing, 12 limits, 8 expect, 7 persistence, 0 other.

91 cases have `statusFrom: handler`. 113 assert a 4xx or 5xx status. Of those, six depend on a size or count directive, 31 come from the control API and 12 from `tunnel.t`. The other 64 are refusals by the main parser that no directive in the test produces.

**The control API is a different parser.** `control_api.t` talks to nginx's control listener, not to an `http` server block. Its parser is in [ngx_control.c](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_control.c) and is much stricter in places and looser in others. It answers 400 to any percent sign or fragment, which the main parser accepts in `http_uri.t`. It accepts `[::1-label]` as a host. Treat a difference from these 43 cases as a question, not as "nginx does it this way". `$v` in that test is the API version. It is `1` in `ngx_control.c` at the pin ([L645](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_control.c#L645)).

## What was left out

The suite has 515 test files. Cases come from 17. The other 498 were searched for raw request strings and status assertions, not read line by line. Most cover features outside this comparison: proxying and upstreams (about 150 files), stream and mail (about 100), TLS, HTTP/2 and HTTP/3 (about 95), and filters, static files, rewrite, auth and limits.

In the 17 files used, plus `http_keepalive_shutdown.t`, these tests were left out:

| File | Left out | Why |
|---|---|---|
| `control_api.t` | 53 of 96 | API content, reload, connection limits, and 405 or 404 for API paths |
| `perl.t` | 25 of 27 | They test the embedded Perl module |
| `http_headers_multi.t` | 25 of 49 | Cookie variables, response headers, upstream headers and trailers, all read back through `add_header` |
| `http_keepalive.t` | 20 of 21 | They need `keepalive_requests`, `keepalive_timeout`, `keepalive_time` or `keepalive_disable`, a read between requests, a client half-close, or the access log |
| `client_body_early_read.t` | 13 of 24 | Directive on or off by argument, proxying, rewrite, a second listener |
| `body.t` | 11 of 15 | The assertion is a body echoed through `proxy_pass` or written to a file; one sends in two writes |
| `body_chunked.t` | 8 of 18 | The same |
| `ignore_invalid_headers.t` | 7 of 13 | They need `ignore_invalid_headers off` or `underscores_in_headers on` and read the result through a proxy |
| `http_header_buffers.t` | 6 of 10 | Two run only with `TEST_NGINX_UNSAFE`. Four send the same bytes as the pipelined cases in two writes 0.1 s apart |
| `tunnel.t` | 6 of 18 | They need a working tunnel and a DNS responder |
| `http_request_port.t` | 2 of 5 | They assert a header is absent that only `add_header` would add |
| `http_keepalive_shutdown.t` | 1 of 1 | It needs nginx to be stopped mid-connection |

That is 177 tests left out and 211 cases kept. One kept case covers two assertions (`expect continue too large`).

Files the issue named that gave nothing: `http_absolute_redirect.t`, `http_disable_symlinks.t`, `http_resolver*.t` and `request_id.t` test configuration features. No test in the suite sets `client_header_timeout`, `reset_timedout_connection` or `lingering_close` outside proxy and TLS files. No test asserts 411, 414, 431, 494 or 505.

## Limits of these cases

- One case is one write. A test that sends in two writes is either left out or, for the two `Expect` cases with a body, joined into one string. The note says so.
- Seven `tunnel.t` cases and three `control_api.t` cases hold a port the test picks at run time. The first choice is written here.
- In `tunnel.t` the Host line repeats the bad authority. The test does not show whether nginx refuses the target or the Host line.
- The two underscore cases in `ignore_invalid_headers.t` would also pass if nginx refused the request. They carry no status. They and the two TODO cases have nothing the runner can compare, so they will always be `unknown`. They are kept so that the reply is on record.
- A copy with CRLF line endings assumes nginx answers CRLF as it answers LF. No nginx test shows that for these requests.
- The runner counts 404 and 405 as accepted. An original entry with a path our servers do not serve can still agree on accepted or refused, but a body sent to a path other than `/echo` is not read by our example handler.
- `closes: false` on the keep-alive case rests on the `Connection: keep-alive` reply header. The test does not wait to see the connection stay open.
- A `path_neutral` case with a limit still depends on the limit. Sending `requestAdapted` to a server with other limits tests that server's limits.
