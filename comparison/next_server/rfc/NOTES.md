# Notes

`./build` compiles `src/` into `classes/`. `./server PORT` runs it. `test/syntax.py` checks exact
answers and `test/load.py` checks behaviour under hostile and heavy clients.

## Design

- One thread serves everything with a selector. No socket operation blocks.
- `Conn` parses, answers and queues output, and does no I/O. `Server` does I/O, time and eviction.
  `Syntax` holds the grammar checks. `Memory` counts what connections hold.
- The whole request is read before the answer, because a body that ends early must get 400.
- Bodies get at most 104 MiB in total. An upload past 16 KiB first reserves all it can still need,
  or waits. Headers, first body parts and short answers get another 40 MiB.
- When memory is short, clients that made no progress for a second or are slow lose their place.
  When connections run out (8192, or the descriptor limit), the longest idle one is closed.

| Limit | Value | Answer |
| --- | --- | --- |
| Request line | 16 KiB | 414, or 501 if the method alone is longer |
| Header section / trailer section | 32 KiB / 16 KiB | 431 |
| Content | 1 MiB | 413 |
| Chunk extensions in one request | 64 KiB | 400 |
| Time for a header section | 20 s | 408 |
| Body or response without progress | 20 s | 408, or a close during a response |
| Whole body or response | 30 s plus the time at 8 KiB/s | the same |
| Idle connection | 120 s | close |
| Waiting for body memory | 30 s | 503 |

## What I read, in order

1. `TASK.md`.
2. RFC 9112 sections 2 to 9.6, and the start of 11.
3. RFC 9110: 5 (fields, lists, tokens), 6.2, 6.5, 7.2, 7.6.1, 7.8, 8.6, 9.1, 9.3.2, 9.3.6 to 9.3.8,
   10.1.1, 10.1.4, 4.2, 5.6.7, 6.6.1, parts of 15.5, 15.6 and 17.5.

RFC 3986 is not in the folder. The URI, host and IPv6 rules come from memory. So do section 7.4 of
RFC 9110 (421 for an `https` URI) and how Linux and the JDK treat sockets. I did not read the script
behind `./gate`.

## What I had to guess

- A query does not change the resource: `/?a=b` answers like `/`.
- A wrong method on a known path is 404, as the table says, although RFC 9110 suggests 405 or 501.
- Percent-encoded letters are not decoded: `/%65cho` is 404.
- Only CRLF ends a line. The RFC allows accepting a lone LF; I refuse it. Obsolete folding is refused.
- `Content-Length: 3, 3` is accepted, as RFC 9112 describes. With `Transfer-Encoding` it is refused.
- `X-Note` counts if any trailer line with that name is exactly `end`, case-sensitive.
- An unknown `Expect` gets 417. `Expect: 100-continue` to anything but `/echo` gets the final answer
  at once and a close.
- An empty `Host` is accepted. `Host: :80` is refused.
- CONNECT gets 404 and a close, since what follows may be meant for a tunnel.
- A target with characters that RFC 3986 does not allow, such as `|` or `{`, gets 400. Some browsers
  send those in a query.

## Confusing or wrong in the material

- RFC 9110 section 8.6 lets a server refuse a repeated equal `Content-Length`. RFC 9112 section 6.3
  reads as if it should be accepted. Accepting satisfies both.
- RFC 9112 lets a lone LF end "the start-line and fields" and does not say that chunk lines differ.
- The task has a 400 for content that ends early but does not say what a stalled one gets. I use 408.
- The RFCs ask for limits on memory and time but give almost no numbers or ways to share them out.

## Mistakes, and what showed them

- **Uploads that each held part of the memory waited for one another.** The first version took body
  memory piece by piece. With 700 stalled uploads an honest one got 503 after 30 s. `load.py
  stalled_uploads` showed it. Now an upload reserves everything first, and the oldest and newest
  waiting uploads are admitted in turn.
- **Large socket buffers.** A pipelined case was reset 11 times, always the same case, and then never
  again in over a thousand runs. The kernel log had `TCP: out of memory` ten times in one second,
  matching ten failures. Linux resets a closing socket with more than a few KiB in flight when all TCP
  memory is used, and that case is the only one with so much. I infer this from the log and counters;
  I did not reproduce it on purpose. Socket buffers are now 64 KiB instead of 256 KiB, and the log
  stayed quiet in the next full run.
- **Recovery without file descriptors was one connection per quarter second.** `load.py descriptors`
  showed it. The server now lowers its own limit and keeps some descriptors free.
- Reading my code again showed that waiting uploads were not looked at when a holder became slow, that
  a new connection counted as idle at once and so was the first to be closed, and that classes were
  loaded only at the first request, which can fail without descriptors.
- My tests had a wrong length for a body, which looked like a server fault.

## Known to be missing

- No limit per client address. One address can hold all connections and make others lose idle ones.
  A client that keeps many uploads just fast enough can keep others waiting for body memory: large
  uploads wait up to 30 s and then get 503. Small requests are not affected.
- One thread: about one core of throughput. A slow step in the application would stop everyone, so
  the design fits only an application like this one.
- No TLS, no access log, no graceful shutdown, no configuration. It listens on 127.0.0.1 only.
- With 64 KiB socket buffers one upload is slow on a link with a long delay.
- Not tested: real networks with loss, runs longer than minutes, other clients than my Python ones,
  and the 120 s idle limit. There was no fuzzing beyond splitting each case at every byte and at
  random places.
