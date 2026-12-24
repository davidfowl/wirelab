# Can a writer preserve a missing path?

Run `go run comparison/forward/main.go`. This calls `NewRequest`, `WriteProxy` and, separately, `ReadRequest` on the original inputs. It opens no sockets. We inspected the [writer in the pinned source](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/request.go#L749-L753). The run used the installed Go 1.27.5 standard library.

| Input URI | Go 1.27.5 writer | Project clients |
| --- | --- | --- |
| `http://Origin.test:080/a%2Fb?q=%3F` | Preserves case, port and escapes | Same |
| `http://origin.test/` | Retains slash | Same |
| `http://[::1]:8081//a?x=?` | Retains both slashes | Same |
| `http://[v1.a]:65535/?` | NewRequest rejects this IPvFuture literal | Encodes it without trying to resolve it |
| OPTIONS for `http://origin.test` | Emits `http://origin.test/` | Emits `http://origin.test` |
| OPTIONS for `http://origin.test/` | Retains slash | Same |

For the two OPTIONS inputs the Go receiver preserves the empty path and the slash separately. Using the receiver alone would miss the writer's normalization. Go receives an ordinary URI here. Our caller explicitly asks for server-wide OPTIONS using `*`. These are different APIs. The observation concerns what a caller can express through this particular sequence of calls.

The comparison covers the request line and Host. The Go writer also generates User-Agent. The [project observer](../../conformance/forward.py) checks the full request under a fixed field policy. [Why the distinction matters](../../spec/TARGETS.md#why-does-a-trailing-slash-matter).
