# How fast are our clients next to others?

**No result is published yet.** The runner works, but we have only tried it on a busy machine. [Issue #265](https://github.com/davidfowl/wirelab/issues/265) tracks the comparison.

[run.py](run.py) compares our C#, Blood and Rattle clients with .NET `HttpClient`, Go `net/http` and hyper. Each sends one request at a time on one connection and checks the status, length and trailer of every reply.

| Case | Request | Reply |
| --- | --- | --- |
| small | GET | 13 bytes |
| large | GET | 64 KiB with a length |
| trailer | GET | Three chunks and a trailer |
| post | POST with 13 bytes | 13 bytes |

[The origin](origin/main.go) answers every client from the same prepared bytes. It has two cores and the client has two others. The main number is the client's CPU time per request, which the runner reads from outside the process after a warmup. The origin's own CPU use is in the table, so that you can see whether it was the limit.

`HttpClient` and Go do more per call than the others: they manage a pool and work from a URL. hyper and our clients get a connected socket.

## Run it

From this folder, with the tools from `env.sh`:

```sh
(cd origin && go build -o origin main.go)
(cd go && go build -o client main.go)
(cd hyper && cargo build --release)
(cd blood && blood build -o client)
dotnet build csharp -c Release
(cd ../../src/rattle && bazel build :client_bench)
python run.py --csv results.csv
```

The Rattle client is [client_bench.rs](../../src/rattle/checks/client_bench.rs). Set `RATTLE_BENCH` to time another build of it. A `rustc` build says nothing about native Rattle.
