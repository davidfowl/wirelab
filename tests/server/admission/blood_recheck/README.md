[Idle slots](../../../../spec/CONNECTIONS.md) / [#191](https://github.com/davidfowl/http11/issues/191)

# What if input arrives while Blood selects an idle worker?

The [worker](../../../../src/blood/idle.blood) now tries **one more nonblocking receive** after selecting its own slot for retirement. A positive count gives the ordinary reader ownership of those bytes. EOF ends input, a transport error propagates and WouldBlock still permits retirement. No timer restarts. A byte arriving after that empty result can still be lost.

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) permits either peer to close an idle connection. The 100 ms floor, queued waiter, oldest-first selection and positive-read rule are local decisions. Scanning worker stamps and polling the listening socket can take time. The old worker had already sampled its own connection before those operations.

## Two sides of the last receive

The [loopback driver](run.py) builds a private one-worker copy of the public example. An incumbent verifies a GET and a second client queues another GET. A pipe holds the worker immediately after selection, before it can act on the result. On the revised path a second hold before expiration lets the client send **after** a final empty sample. The old control removes the final receive. The short control caps only the idle helper's receive width at one byte.

| Private build | Submitted while selected | Final idle read | Incumbent | Worker idle ms | Waiter ms |
|---|---|---|---|---:|---:|
| Old | Nothing | Omitted | EOF | 102.482 | 114.814 |
| Old | G | Omitted | Reset | 100.190 | 96.618 |
| Old | Whole GET | Omitted | Reset | 100.183 | 100.668 |
| Revised | Nothing | WouldBlock | EOF | 104.344 | 104.357 |
| Revised | G | 1 | 200 | 100.270 | 161.779 |
| Revised | Whole GET | 37 | 200 | 103.544 | 77.600 |
| Revised | Whole GET after empty sample | WouldBlock | Reset | 115.719 | 165.106 |
| Short | Whole GET | 1 | 200 | 117.295 | 120.716 |

[Recorded rows](results.jsonl) on Linux. A 200 includes verification of the exact Hello World! body. In the G-only case the driver withholds the remaining 36 bytes until the worker reports receiving one. For a whole write the original request stays on the socket even when the first read is short. The client never retries. Each waiter also verified its reply. In the successful cases the incumbent closes after its second reply. The one-second silent admission gate applies to the silent cases.

Worker age runs from the server idle stamp to a sample just after selection. Client time runs from starting the waiter after verifying the previous reply until verifying the waiter's response. The earlier idle stamp explains why a waiter can finish in less than 100 ms. Sending on the client establishes submission order. Only a positive worker read demonstrates receipt. On the original branch of the experiment an expected orderly EOF was a reset. The driver now distinguishes both terminal results when unread input was submitted and requires orderly EOF for silence.

The [#188 EOF](../../segment_deadline) lacked worker observations. This schedule cannot assign it a cause. It also cannot bound the real time from the final empty sample until close.

## What can the checks establish?

- [Lean](Receive.lean) models a sole reader with initially empty application storage, an ordered queue and an arbitrary positive receive width. It proves preservation of the bytes and the original deadline, including all 37 nonempty splits of this GET. It treats EOF and errors separately and exhibits the empty-sample limit. Receive semantics and implementation correspondence are assumptions.
- [TLC](Select.tla) checks one full age-eligible slot, a persistent waiter and at most one arrival of 1 or 37 bytes. It collapses a successful read to the queued prefix, with no EOF, errors, deadline or stop. A suffix, reply and subsequent release eventually follow a positive receive. Weak fairness on the union of advancing actions rules out infinite idling. With deadlock checking on, 62 generated states gave 53 distinct states and no failures. This is a bounded progress check without elapsed time.
- [The controls](model.py) require the old failure at First → Arrive → Choose → Omit → Dispose (28 distinct states) and the overly strong guarantee to fail at First → Choose → FinalRead → Arrive → Dispose (32 distinct states). The first live gate places submission at the end of selection. It tests the same omission with a later arrival. The second gate reproduces the late schedule directly.
- Reviewer `replay151` reproduced all seven initial TCP cases, Lean and TLC at [0e55788](https://github.com/davidfowl/http11/commit/0e55788). A forced one-byte read of a full GET revealed that the test required an unnecessarily wide receive. The revised check accepts any positive width up to the submitted count. The eighth case exercises that distinction.

## Reproduce

From the repository root with the pinned toolchains and TLC jar. The TCP driver locks port 18193. To reproduce the JSONL, concatenate the JSON lines of the three probe runs in the order below. Replay checks the recorded outcomes and times. Only the live test checks the actual bytes.

```sh
source env.sh
pkg=tests.server.admission.blood_recheck
lean tests/server/admission/blood_recheck/Receive.lean
python -m "$pkg.model"
python -m "$pkg.run"
python -m "$pkg.run" --old
python -m "$pkg.run" --short
python -m "$pkg.replay"
python -m "$pkg.repeat"
(cd examples/blood && blood check && blood lint && blood build -o hello)
(cd tests/library/blood && blood check && blood lint && blood build -o checks)
(cd comparison/boundary/blood && blood build -o store)
python -m tests.library.idle_slots blood
python -u evidence/check-idle-slots.py blood
python conformance/suite.py conformance/project.json --servers-only Blood
```

Two [independent full-workspace builds](repeat.py) of the ordinary listener matched the tested 531,728-byte example, SHA-256 `53383c63890de031ecc5244e4ec28a0c7a2e5c491dcf93ab215381ecf6378da7`. A reduced two-package workspace gave identical builds of a different size (528,656 bytes). The driver uses the reduced workspace only for the instrumented probes. The separate wire fixture does not qualify this listener.

The ordinary eight-worker listener completed the busy schedule with a longest client pause of 46.40 ms. Seven partial requests finished and the one idle client saw EOF by 100.38 ms. No extra descriptors remained after 400 waits and 160 connections. The original idle controls rejected six deliberate faults and accepted the slow-close control. All 3,908 selected Blood server cases passed. No full three-language or release verdict follows.
