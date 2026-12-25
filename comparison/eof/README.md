# How much data can a streaming reader expose before an error?

[Go's short-body test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/response_test.go#L988-L1013) expects both the bytes that arrived and an unexpected EOF. [The Go reader](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L891-L921) checks remaining length or trailers after the underlying reader reaches EOF. [h11](https://github.com/python-hyper/h11/blob/db194cfc436a6f803cc5f0640029f5453d025f0e/h11/_readers.py#L122-L222) has distinct end-of-input rules for lengths, chunked bodies and bodies delimited by close. Its [tests](https://github.com/python-hyper/h11/blob/db194cfc436a6f803cc5f0640029f5453d025f0e/h11/tests/test_io.py#L396-L406) include both an empty and a nonempty body ending at EOF.

## Replay

Use Go 1.27.5 and a trusted local checkout of python-hyper/h11 at db194cfc436a6f803cc5f0640029f5453d025f0e. The source links above identify the review revisions. The replay uses the Go standard library installed with the selected toolchain.

```sh
git submodule update --init --depth 1 -- comparison/sources/h11
python comparison/eof/run.py comparison/sources/h11 > eof-comparison.json
```

[The driver](run.py) passes every prefix of the six [EOF vectors](../../conformance/cases.json) to [Go](main.go) and h11 in memory. It follows 103 with a final head, counts decoded bytes even on error, checks their prefix, and verifies completion, successful status and body against the portable cases. For complete framed messages it withholds EOF. Go gets a sentinel error if it tries to read beyond the supplied bytes. h11 must reach EndOfMessage before requesting more input.

Both implementations gave the following counts. The last column is a subset of the preceding column. Empty bodies are excluded from both data columns.

| Vector | Cuts | Complete | Failed with some data | Failed with all payload bytes |
|---|---:|---:|---:|---:|
| fixed | 43 | 1 | 3 | 0 |
| fixed-close | 62 | 1 | 3 | 0 |
| hints-trailer | 125 | 1 | 27 | 19 |
| head | 81 | 1 | 0 | 0 |
| reset | 64 | 1 | 0 | 0 |
| until-close | 24 | 5 | 0 | 0 |

The [19 cuts](../../spec/CLIENT-EOF.md) span offsets 105 through 123. Go returned data alongside a final error from ReadAll. h11 produced Data events followed by a protocol error. Neither reader reported those messages complete. These are observations about streaming APIs on six valid response shapes. This comparison does not exercise a Go connection pool, h11 transport, automated retry, performance or general server conformance.
