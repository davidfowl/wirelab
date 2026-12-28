# Notes

## What is here

- `src/` the server: `Server` accepts, `Loop` is one thread with its selector and its share of memory, `Connection` is the protocol state of one client, `Syntax` holds the grammar, `Limits` every number I chose.
- `./build` compiles into `classes/`. `./server PORT` only runs them.
- `test/wire.py` (about 180 requests with expected replies, every cut, an end at every byte, sizes), `test/pressure.py [slow]` (clients that hold on to things; `slow` also times every deadline), `test/fuzz.py [seconds] [seed]`. Run them with `python3 -B`.

**Design.** Up to 8 event loops, one per processor and at least 2, plus the accepting main thread. Nothing in a loop waits for one client. A connection is read only while it has no unsent output. Each turn reads at most 16 KiB from a connection. Lines are parsed as they arrive, so a refusal comes at the bad line.

**Memory.** Everything held for clients is charged to one of two budgets, 48 MiB for small things and 112 MiB for uploads past 16 KiB. An upload reserves what it may need before it goes past 16 KiB, and waits in order if it does not fit. While others wait, holders that are slow or stalled get a 503, or a close if they were not reading their reply.

## What I read, in order

TASK, MATERIAL, spec/README, DECISIONS, NOT-SUPPORTED, SECTIONS, REQUEST-END, evidence/MUTATION, TARGETS, conformance/cases.json, the start of conformance/README, several Vigil models (slow, ninth, designs, idle, credit, http, continue, reuse, pieces, turns) as text, then FRAMING, START-LINES, METHODS, CONNECTIONS, TEARDOWN. From the RFCs I looked up chunk extensions and the staged close. The rest I took from what I know of them.

Most useful: FRAMING's table of values that almost parse, the list of altered builds, TEARDOWN (refuse at the bad line, time earned by bytes, close in stages), and `slow`, `ninth` and `credit` for who must give something up. I did not run Lean, TLA+ or Vigil, and did not model my own memory queue.

## What I had to guess

- A query does not change the route: `GET /?q` is `GET /`. Escapes are not decoded, so `/%65cho` is 404.
- An empty `Host` is 400. A reg-name with empty labels or a comma is accepted, as RFC 3986 allows.
- `https://` targets get 421, other schemes 400. `Expect` with anything but `100-continue` gets 417. A CONNECT gets its 404 and a close.
- HTTP/1.0 gets one reply and a close. A major version other than 1 gets 505.
- `X-Note` counts if any trailer line of that name is exactly `end`. Other trailers are ignored, also `Content-Length`.
- Strict where the RFC allows it: a repeated `Content-Length`, a second `Transfer-Encoding` line, or a length with a coding is 400. So is a bare LF, and a second empty line before a request.
- `Transfer-Encoding: chunked,` is 400. RFC 9110 5.6.1 says to skip empty list members. I refuse it on purpose, because framing read in two ways is worse than a lost request.
- Timeouts: idle 75 s, head 15 s, body or blocked reply 20 s plus 1 ms for each 16 bytes moved. A late request gets 408.

## Confusing or wrong in the material

- The spec refuses all chunk extensions with 400. RFC 9112 7.1.1 says a recipient MUST ignore unknown ones. I follow the RFC: well-formed extensions are ignored, 16 KiB of them for each request.
- SECTIONS says a line over 8,192 bytes gets 400, START-LINES says 414 for a request line. I use 414 and 431.
- Many links lead to files that are not in the kit, and rules, evidence and project history are mixed, so finding the rule takes long.

## Mistakes I made, and what showed them

- The clock of an upload was computed from an unset field when its memory was granted at once, so a valid upload could get 408. One of 600 parallel uploads in `pressure.py` failed. The gate had passed.
- Clients that pipeline and never read filled the kernel's TCP memory, and a neighbour's 1 MiB upload took 5 s. The receive buffer is now fixed. The same test takes 2 to 4 s here, with both ends of 1,500 full connections in one kernel.
- With 500 stalled uploads a new one waited 12 s. Shorter patience while a queue is long made it 3 s.
- My test for a lone CR passed on a broken build, because the damaged rest was refused anyway. A deliberate fault showed it, and there are better cases now. I tried only four such faults.

## Known to be missing

- No limit per client address, since all clients here share one. One address with thousands of connections can use up the 8,192 places, after which the longest idle connection is closed for each newcomer. Such a client can also delay uploads over 16 KiB. After 15 s in the queue those get 503.
- An honest upload that is slow or pauses can get a 503 while others wait for memory. A body that averages far below 16 KB/s gets 408.
- The kernel's send buffers are not bounded by the server.
- No graceful stop, no log of requests, no TLS.
- Tested on one 4 processor machine over loopback only, for minutes and not days.
