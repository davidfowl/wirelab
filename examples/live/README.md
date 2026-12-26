# Live HTTP/1.1 connections

A client subscribes to a stream, another waits for a message, and a publisher needs a free connection to wake it. Try this with eight slots. Filling every slot with polls leaves the publisher waiting in the backlog until a poll times out.

| Request | Observable behavior |
| --- | --- |
| `GET /events` | A chunked event stream starting with `data: 0` and two LFs. Each connection has its own counter. |
| `GET /events/padded` | Same events with a 32 KiB SSE comment to fill a slow reader’s window during the backpressure test. |
| `POST /message` | Save up to 8 KiB of binary data, increment the version and send 204. Only the latest value is retained. |
| `GET /poll?after=0` | Wait for the first publication. Supply the last observed publication count in this single-publisher example. Receive 200 and the latest bytes, or 204 on timeout. |
| `POST /duplex` | Echo each decoded upload piece while the request is still open. Native Rattle returns 501 pending [#83](https://github.com/davidfowl/wirelab/issues/83). |
| `GET /upgrade` | Offer `Connection: Upgrade` and `Upgrade: echo`. After 101 the application echoes opaque bytes, including bytes sent with the request head. |

## Run the same app three ways

Build from the repository root with the [project toolchains](../../README.md). The [C#](csharp), [Blood](blood/main.blood) and [native Rattle](../../src/rattle/examples/live.rs) hosts accept the port, slot count, event period, poll timeout and stop grace. All three time values are milliseconds.

```sh
dotnet build examples/live/csharp -c Release
(cd examples/live/blood && mkdir -p bin && blood build -o bin/live)
(cd src/rattle && bazel build :live)
```

Choose one command. Wait for `ready`. Enter `stop` in the same terminal to start a graceful stop.

```sh
dotnet examples/live/csharp/bin/Release/net11.0/Live.dll 8080 8 1000 10000 2000
examples/live/blood/bin/live 8080 8 1000 10000 2000
src/rattle/bazel-bin/live 8080 8 1000 10000 2000
```

Open a second terminal. The poll should print `hello` whether the POST or the GET reaches the handler first.

```sh
curl -s 'http://127.0.0.1:8080/poll?after=0' &
curl --data-binary hello http://127.0.0.1:8080/message
wait
curl -N http://127.0.0.1:8080/events
```

## A finite subscription

All three hosts take `PORT SLOT_COUNT EVENT_MS POLL_MS GRACE_MS [WRITE_MS [EVENT_COUNT]]`. Set the optional write budget to 1 through 86,400,000 milliseconds. When supplied, the event count must be 1 through 1,000,000. Omit the count to stream until stop, disconnect or expiry.

For example, start a fresh host with two slots and a 45-second write budget.

```sh
dotnet examples/live/csharp/bin/Release/net11.0/Live.dll 8080 2 100 500 1000 45000 316
```

In another terminal, run `curl -N http://127.0.0.1:8080/events`. Expect events 0 through 315 over roughly 32 seconds. The response ends automatically. The listener stays available until you type `stop`. See the [policy and proof](../../spec/LIVE-RESPONSES.md) for choosing a budget.

## What ends a stream?

The default response write budget covers the whole producer, including time between events. Flushing a new event does not reset it. For a longer session, configure a suitable write budget or end the stream early enough to send a last chunk and support reconnection. These deliberately open-ended examples expose the default cutoff. They keep no durable event history.

Type `stop` during a healthy stream. The application wakes its waits so the producer can return and the writer can send the last chunk. A transport still blocked when grace expires may end early. A listener can also drain successfully **after** an earlier stream was truncated. The [driver](../../bench/live) checks both the listener result and the response bytes.
