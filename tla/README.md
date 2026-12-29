# What changes when we add a proxy?

Several of these questions also have a [Vigil scenario](../spec/vigil/README.md#how-do-we-use-it-in-wirelab). TLC checks temporal formulas under fairness assumptions and can show refinement. Vigil has time, counted resources and deliberate mistakes in the language, and no unbounded "eventually". [Who sends the next byte?](ContinuePipeline.md) is in both.

[Upgrade after an upload](../spec/HANDOFF.md#what-can-a-proxy-observe) separates two flushes from proxy and client observation. [UploadUpgrade.tla](UploadUpgrade.tla) checks the 100 grant, the complete request boundary and publication after 101. Run `python tests/server/upgrade/check_model.py ../scratch/tla2tools.jar` for the baseline, three faulty servers and a weakened specification.

For listener lifecycle checks, see [idle retirement](#how-many-idle-peers-can-one-arriving-client-displace), [worker startup](Startup.tla), [the fault controls](../spec/SHUTDOWN.md#when-is-a-listener-ready), [per-slot recovery](Recovery.tla) and [listener activation](#who-serves-the-queued-request-during-a-restart). Run `python conformance/check.py --tlc ../scratch/tla2tools.jar` from the project root.

The [close policy model](ClosePolicy.tla) covers a second question. Can enabling compatibility change Upgrade or let a client skip a closing 103? The [experiment](../spec/CONNECT.md#can-a-connect-setting-change-an-upgrade) maps four counterexamples to the same scripted transport used by all three clients. It runs with the portable suite.

The [CONNECT model](Connect.tla) runs in the portable suite below. [Bounds and replays](../spec/CONNECT.md) cover the destination, final LF and closing responses under two policies. Dropping the destination invariant lets the wrong Host pass.

For the [paused output model](Pressure.tla) and [two-writer recovery model](Recovery.tla), run `python conformance/check.py --tlc ../scratch/tla2tools.jar` from the repository root. The [walkthrough](../spec/CONNECTIONS.md#what-if-the-client-stops-reading) maps each counterexample to a wire observation.

Run `source env.sh` and `python tla/check.py` from the project root.
The [recorded run](../evidence/tlc.log) contains 27 checks. Six baseline
configurations passed. The deliberately weakened framing specification
also passed with a faulty relay. Seventeen controls violated an invariant
and three reached a deadlock. An expected counterexample counts as a
successful experiment only when the named property fails.

| Model | Baseline states | Most revealing control |
|---|---:|---|
| [Reframe](#does-a-relay-preserve-the-body) | 188 | A permutation preserves length and the next message |
| [Switch](#who-owns-bytes-after-a-switch) | 372 | A lost buffer leaves the exchange able to finish |
| [Reuse](#can-the-next-exchange-start) | 227 | A zero chunk precedes the end of trailers |
| [Pipeline](#which-request-owns-the-final-reply) | 187 | Retiring on 103 leaves a final response waiting |
| [Continue](#whose-decision-allows-the-upload) | 30 and 58 | A refusal and a body can cross in flight |

[Admission](Admission.tla) checks concurrent listener reservations. The [accounting rule](../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) explains how a leaking server can pass both an upper bound and a progress test. Replay it with `python conformance/check.py --tlc ../scratch/tla2tools.jar`.

The separate [PipelineEffects model](PipelineEffects.tla) checks whether a pipelined GET sees a preceding PUT. Run `python tla/check-effects.py --replay` with Node installed. [Trace, assumptions, fairness and controls](../spec/PIPELINING.md) explain why both the order check and a 200 status check can pass with stale data. The checker explores a fresh key and a key with an existing value.

The [empty response model](#when-may-a-client-publish-an-empty-response) checks the point at which a client reports a 205.

The trailer studies check [publication after forwarding](#can-a-relay-change-which-fields-arrive) and [per-request negotiation](#can-the-second-get-inherit-the-first-offer).

These are separate bounded models. A property of one need not survive
composition with the others. The loopback fixtures exercise selected
projections of their behaviors. None of these checks proves refinement
of a complete network implementation.

# Which request owns the final reply?

[RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2)
assigns replies in request order. [RFC 9110 §15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2)
describes forwarding informational responses. This proxy forwards all
origin hints. Under [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3)
a HEAD response has no body even if it carries a length.

[Pipeline](Pipeline.tla) models two ordered requests, HEAD then GET, with
finals 200 and 204. Send, forward, respond, relay and receive can interleave.
There are at most two 103s in total. Each link is reliable and ordered.
The proxy and client separately track how many requests they retired.
An observer counts final statuses in each consumed prefix independently
of the actors' counter updates. Completion means delivery of both finals.
Only a completed run may idle forever. Weak fairness of the combined work
action suffices here because every work action advances a bounded counter
or extends a bounded history. This argument depends on those bounds.

[TLC log](../evidence/tlc.log) records 187 distinct states for the baseline.
Change either actor to retire on 103 and ownership fails. Remove ownership
and keep the faulty actor. The counters stay within bounds until TLC reports
deadlock. For example the client sees 200 then 103, believes both requests
are done and cannot consume the pending 204. Removing a safety requirement
lets the first wrong transition through. Progress detects a later symptom.

[Loopback replay](../tests/models/pipeline_model_checks.py) enumerates the six possible
response histories by distributing zero to two hints before the two finals.
It supplies five as HEAD metadata and checks both final statuses and empty
bodies against [all three clients](../evidence/tlc-native.log). Both requests
are outstanding before the fixture sends responses. This projects histories,
without replaying individual schedules or running an actual proxy.
[Related Lean and executable checks](../evidence/OUTSTANDING.md) cover queue
ownership. No formal refinement between the models is claimed.

From the project root with Java 21 and built clients, run

```sh
source env.sh
python tla/check.py
RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.models.pipeline_model_checks
```

The runner fetches TLC 1.7.4 on first use and checks the release SHA-256.
TLC 1.8.0 is a rolling prerelease that replaces its own download, so an earlier
pin to it stopped resolving. Logs recorded with that build name its version.
[1.7.4 reaches the same states and transitions](../docs/JOURNAL.md#169--which-tlc-did-we-pin).
The live test needs loopback port 18093. The model abstracts whole replies.
Byte parsing, loss, closure, retries, Expect, protocol switches and unbounded
pipelines are outside this check. The second formalization shares an author
with the first. Independent review of both interpretations remains valuable.

## Whose decision allows the upload?

[Continue](Continue.tla) starts with one complete request head at a proxy.
[RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
requires immediate rejection or forwarding by the proxy and immediate
rejection or a 100 by the origin in this scenario. A proxy cannot hold
the origin's 100 until it receives the body from a client waiting for
that very response. See also [§15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2).
Our upload policy waits for a 100 within a deadline. The RFC allows
clients to proceed without waiting indefinitely. The model omits timeout
and connection failure to expose circular waits on the successful path.

The ordinary run explores 30 states. A separate robustness run explores
58 states with an extra proxy grant before the origin decides. The RFC
permits a locally generated 100 when the proxy believes the next server
only supports HTTP/1.0. We model the possibility of a mistaken belief
and an HTTP/1.1 origin. Both runs allow a proxy hint, one atomic body,
ordered replies, weak fairness of bounded work, and a final 417 or 200.
Rejection ends the exchange and can leave bytes in flight. No reuse is
modeled. Only the client's view of the response stream drives sending.

The [controls](../evidence/tlc.log) authorize on 103, send twice after
two grants, or hold a 100 until body delivery. TLC reports violations of
Granted, Once and deadlock freedom respectively. A fourth control checks
an overly strong specification. An origin can already have rejected the
request while a client has seen only the proxy grant. NoRejectedBody
fails even with unchanged actors. This claim would mistake the origin's
knowledge for the client's.

[The runner](check.py) compares TLC state dumps with independently
enumerated [terminal histories](histories.py) for both models.
[The upload replay](../tests/models/continue_model_checks.py) sends the eight distinct
histories to each native client and verifies the full payload on success, a prefix of one authorized encoding on a racing refusal, EOF,
status of the process and output. It can put both a grant and a refusal
in one write. TCP read boundaries can differ. [Results](../evidence/continue-native.log)
cover small uploads. Separate [blocked writer tests](../evidence/STREAMING-REFUSAL.md) cover two refusal schedules. [Rattle](../src/rattle/grant/src/lib.rt) and [Lean](../lean/GrantBridge.lean)
address the local decision on classified statuses, including an interim
limit outside this model.

```sh
RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.models.continue_model_checks
```

## Can the next exchange start?

[Reuse](Reuse.tla) begins after a 200 response head on the streaming echo
route. The client produces a data chunk, a zero chunk, one trailer and
the final empty line. The client may stop after any prefix. The proxy
forwards these units and reads the echoed data and response terminator.
The origin reads units separately. It may echo bytes during the request
but our route promises to finish the response only after successful input.
That last condition is an application policy. An HTTP server may give an
early final response and close or drain the request. See
[RFC 9112 §§7.1 and 9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3).

TLC reached 227 states. The ten outcomes cover five prefixes with and
without close. Only a complete persistent exchange permits serial reuse.
One bounded upload, FIFO delivery, EOF on truncation and weak fairness
of monotonically advancing work exclude indefinite pauses. The model
excludes pipelined sends, loss and recovery on a fresh connection.
The three controls finish at zero, reuse after data, or ignore close.
They respectively violate Complete, Boundary and Persistence in the
[TLC log](../evidence/tlc.log). The proxy's serial reuse decision does
not prohibit pipelining in general.

[Lean](../lean/Reuse.lean) generalizes the trailer boundary to arbitrary
lists of delimiter-safe fields. Any proper prefix leaves the reference
parser unfinished. Completing a shorter prefix would retain the remaining
bytes as a suffix, contradicting the serializer's exact round trip.
[The control](../evidence/reuse-lean.log) removes the strict prefix
premise. The empty section is a concrete counterexample. The proof
covers the model parser. The [native checks](../evidence/reuse-native.log)
also exercise client publication independently of the proxy model.

```sh
source env.sh
python tla/check.py
bash evidence/check-trailer-pairs.sh
RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.models.reuse_model_checks
```

## Who owns bytes after a switch?

[Switch](Switch.tla) crosses three request intents with five classified
responses. A 200 advertising Upgrade still leaves an ordinary GET in HTTP.
A 2xx to CONNECT opens a tunnel even when the same advertisement is
present. A solicited 101 must select the offered layer. See
[the RFC rules and comparison sources](../spec/HANDOFF.md). Here
"refuse" means no opaque handoff. Ordinary HTTP may continue.

TLC reached 372 distinct states. The origin emits the last CR, LF and
two distinguishable payload units. A proxy may read any available prefix
before deciding. The client consumes relayed units in order. Bounded
work advances under weak fairness. The client trusts the negotiated
proxy decision in this model. The [controls](../evidence/tlc.log) switch
on CR, allow the wrong protocol, treat an advertisement as consent,
allow an unsolicited switch or lose buffered data. The last control
can complete without deadlock and still violate Exact.

[Lean](../lean/Relay.lean) proves no strict prefix of a valid field
block detaches. Given two independent authorization bits and lossless
segmentation, the relay delivers the entire opaque suffix exactly once
if both authorize. This allows different field blocks on each hop.
[Controls](../evidence/relay-lean.log) drop, reverse the order of, or
duplicate the pending part. This theorem assumes the authorization bits
and field validity. It does not verify socket reads, deadlines or trust
between endpoints.

[Native replay](../tests/models/switch_model_checks.py) checks all 15 choices per
client, including ordinary response publication. A separate loopback
relay negotiates independently with each of nine native pairs. It sends
an HTTP-looking marker through the upstream echo and buffers zero, one
or all 29 bytes before completing the downstream handshake. Each side
must preserve the marker and 8448 additional binary bytes in order.
This test fixture uses fixed local endpoints. It cannot forward to an
arbitrary address. It covers successful transfer with a client half-close.
Aborted writes and a stalled local input remain outside the proof.

```sh
source env.sh
python tla/check.py
bash evidence/check-handoff.sh
RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.models.switch_model_checks
```

[Native results](../evidence/switch-model-native.log)

## Does a relay preserve the body?

[Reframe](Reframe.tla) lets the client and origin use either fixed
length or chunked framing on each hop. The proxy buffers a complete
message plus the following head. The client sends zero to two distinct
data tokens. A terminal token stands for the complete chunked ending.
Token 9 marks the following request. The model assumes parsed fields,
reliable ordered links and weak fairness of bounded work. It excludes
trailer forwarding, conflicts in field syntax and early EOF.

The baseline and a deliberately reversed body with the Content check
removed each reached 188 states. The latter passed length, boundary,
suffix and progress checks. With Content restored, TLC reported an
ordered-byte mismatch at state 11. Further controls omit a terminal
token, increase a fixed length or duplicate the next request.
See the first six runs in the [TLC log](../evidence/tlc.log).

[Reframe.both](../lean/Reframe.lean) allows arbitrary application writes,
empty writes, a different segmentation on the second hop and an arbitrary
suffix. It assumes sufficient decoder fuel and a partition function
whose flattened bytes equal its input. A concrete reversed partition
shows why equal length is insufficient. The proof covers the reference
body encoders and decoders, with classified framing and no trailer fields.
[Lean output](../evidence/reframe-lean.log)

[The replay](../tests/models/reframe_model_checks.py) uses a Python in-memory framing
fixture and native endpoints over loopback. It exercises twelve modeled
combinations plus four larger binary variants. Three send schedules per
request and one per response across three implementations yield
[192 checks](../evidence/reframe-native.log). TCP can coalesce writes.
The in-memory fixture is separate from the implementation proof.

```sh
source env.sh
python tla/check.py
bash evidence/check-reframe.sh
RATTLE_EXE=src/rattle/bazel-bin/wire python -m tests.models.reframe_model_checks
```

## What if an upload meets an early error?

Run `python tla/check-duplex.py` after the main driver has fetched the
pinned TLC jar. This sixth model uses a separate driver because it also
emits Lean proof obligations for the TLC graph. The [scheduling study](../evidence/DUPLEX.md)
covers the 80-state baseline and four controls. The [record](../evidence/duplex-tlc.log)
is separate from the original 27 runs.

## What happens if the body writer cannot finish?

[UploadRace](UploadRace.tla) separates the right to start sending from
what the peer receives. It adds an open local input and a duplicate grant
to the earlier [Duplex](Duplex.tla) scenarios. The proxy can emit 103
and a local 100 before forwarding the origin's own 100 and 417. The
origin refuses after taking one unit. A separate direct peer sends a
single 100, then 417, and stops draining. In the success schedule the
peer takes the complete body before sending 200.

| Source | One-unit window | Two-unit window | Terminal observation |
|---|---:|---:|---|
| Open pipe after one unit | 11 states | 11 states | One issued unit, refusal |
| File, peer stops draining | 14 | 20 | One through window plus one issued units, refusal |
| Finite, draining peer | 15 | 18 | Four units received, success |

Each configuration has a four-unit message. The finite source has all
its data available. The stalled pipe never produces another unit. A
unit represents data, with no assumption about chunk size. Window
capacity limits issued minus consumed units. Once the client observes
417, it may issue no further units. Previously issued data can remain
in flight. Terminal failure means the CLI can return, without a claim
about reclaiming every task.

TLC checks deadlock, bounds, one grant, permission, successful completion,
no writes after stop and eventual outcome. Weak fairness of the combined
Work action excludes indefinite stuttering where work stays enabled.
Every action in the intended model advances a bounded counter or a
one-way flag. Done has an explicit self loop. Removing fairness admits
a nonprogressing execution. The model assumes delivery, a responsive peer
and only the scripted origins. No timeout, packet loss, arbitrary status
sequences, process scheduling guarantee or actual TCP capacity follows.

The serial control cannot observe the refusal. The join control observes
it, stops writing and then requires the entire request to have been sent
before reporting failure. Both deadlock with the same peer actions. A
join waiting for task cancellation is different from waiting for the
complete request. The latter can hang even before the window fills.
Other controls release on 103, authorize twice, publish after refusal or
allow another write after observing refusal. Removing the Once invariant
lets the duplicate authorization pass the remaining TLC checks.

[The runner](check-upload-race.py) checks the exact terminal sets and
extracts the peer response sequences from the deadlock traces. Its live
replay sends the projected bytes before and after reading data. For
the pipe it holds stdin open after six bytes. For the file it stops
reading after at least 64 KiB from an 8 MiB input. The tests observe
one refusal per schedule, client and path. The two causes of deadlock
have identical externally replayable peer actions.

[Lean](../lean/UploadHistory.lean) reconstructs a Rattle contract trace
from every matching modeled C# run on parsed statuses. The runner projects
each distinct TLC state to the consumed status prefix, release count,
observed stop flag and whether 200 was seen. Lean checks the distinct
projections against the Rattle clauses, Blood decision and loop models
and C# decision model. This compares observations. It leaves scheduler
refinement and production of those observations by the actual clients
open. The weakened-model projection includes a second authorization
which the independent check rejects.

From the project root after building native targets, run

```sh
source env.sh
RATTLE_EXE=src/rattle/bazel-bin/wire python tla/check-upload-race.py --replay
bash verification/prove.sh
```

The second command checks the model and replays the schedules. The last
command recreates the extracted Lean modules and runs the projection
check. The pinned TLC jar is installed by `python tla/check.py`.

## Can a proxy release both connections?

[ExpectPool](ExpectPool.tla) freezes request progress at a complete
final response. Run `python tla/check-pool.py` from the project root.
The runner checks both release orders, the independent terminal table
and four deliberately changed rules. Lean checks each projected terminal decision and proves [what the proxy can infer](../lean/PoolView.lean). [Scope and endpoint tests](../evidence/INTERIM.md)
explain why a proxy may have to close if it cannot establish consumption.

## What if both sides continue after a final response?

[AfterFinal](AfterFinal.tla) permits drainage after an early final and
separates queuing a successor from parsing it. Run
`RATTLE_EXE=src/rattle/bazel-bin/wire python -u tla/check-after-final.py --replay`
from the project root after sourcing env.sh. The [study](../evidence/AFTER-FINAL.md)
records assumptions, six changes, the Lean move comparison and the
separate Go and direct-server experiments.

## When may a client publish an empty response?

[ResetPipeline](ResetPipeline.tla) starts after the client has read the head of a 205 response to GET. A second GET is outstanding. The two framing widths come from [our seven-server comparison](../comparison/boundary#two-ways-to-send-an-empty-205). The fixed response requires zero more bytes. The chunked response requires five, `0\r\n\r\n`, with no trailers. One additional token represents the complete GET response.

The origin can send one byte at a time or close at any incomplete cut. An ordered proxy forwards one unit at a time and propagates EOF after flushing its queued bytes. The client can drain, publish, reject or accept the next response. Publication means making the 205 visible to its caller. Weak fairness of `Work` excludes infinite stuttering while an action remains possible. Every working step advances bounded counters or a one-way flag. The only intended resting states are rejection and successful delivery of the next reply.

| Configuration | Observed result |
| --- | --- |
| [Baseline](ResetPipeline.cfg) | 149 states. Ordered transfer, correct terminal outcome, complete framing before publication, deadlock freedom and eventual completion passed. |
| Report success after `0\r\n`, omit `CompleteBeforePublish` | 174 states passed. A reachable rejection still has the published flag set. |
| Same client with full specification | TLC rejects publication at offset 3. |
| Treat 205 like 204 | TLC rejects publication at offset 0. |
| Proxy waits for publication before forwarding the fifth byte | Deadlock after four bytes reach the client. |

Use the pinned TLC jar from `python tla/check.py` or set `TLC_JAR` to a local copy. From the project root, run `python tla/check-reset.py`. With Node and the [three protocol fixtures](../comparison/boundary#reproduce-the-run) built, add `--replay`. The [checker](check-reset.py) verifies the expected counterexamples and reads the rejected offsets from TLC's reachable states. It applies each offset to the [captured Node stream](../comparison/boundary/replay.py) before half-closing the test connection.

The replay observes client output and exit status. The relay is modeled, and no proxy process participates in the replay. The model assumes a correctly decoded header, a reliable ordered byte stream up to EOF, and no retry. It does not model clocks, malformed chunk lines, arbitrary trailers or loss after the 205. See the [walkthrough](../spec/OUTBOUND.md#when-can-the-client-report-success).

## Can a relay change which fields arrive?

[TrailerRelay](TrailerRelay.tla) models two outstanding GETs. The first response has an initial `X-Note: start`, three content bytes, a zero chunk and a dispensable `X-Note: end` trailer. The [second response](../tests/client/sections.py) is a complete 204. The relay either forwards the trailer or omits it. In both runs the initial announcement remains visible. Negotiation, routing and the relay's reason for choosing a policy are outside the model.

**Bounds and progress.** The origin emits at most seven events in order. They represent the head, a data chunk, the zero line, one trailer line, CR, LF and the successor. It may close after any of the first five events. The relay passes EOF only after draining its input. It has one ordered output sequence. The client buffers the result until the final LF. A success consumes the first message and observes the successor. A rejection requires EOF on an incomplete message. TLC checks deadlocks and eventual termination under weak fairness of the disjunction of work steps. All work advances a bounded counter or sets a one-way flag, so this assumption excludes indefinite stuttering. The terminal self-loop is intentional.

| Configuration | Result with the pinned TLC jar |
| --- | --- |
| [Baseline](TrailerRelay.cfg) | 391 distinct states. Order, terminal outcome, publication timing, value order, section identity, deadlock freedom and completion passed. |
| Merge into headers, remove only `Separate` | 391 states passed. The checker requires a successful state with both values in the initial list and no trailer. |
| Merge, restore `Separate` | TLC reaches publication after six reads and rejects the merged result. The complete list of values still matches. |
| Publish on the zero chunk | `BeforePublish` fails after three reads, before either the trailer or the terminating empty line. |
| Withhold the last LF when omitting a trailer | TLC reports a deadlock. The relay cannot forward the LF and the client cannot publish. |

Run `python tla/check-trailer-relay.py` from the repository root with the pinned jar as described above. With [the client fixtures](../tests/client) built, add `--replay`. The [checker](check-trailer-relay.py) reads the terminal streams from TLC's state dump. Two relay choices and six terminal positions give 12 combinations. The streams coincide where the relay has yet to make a visible change, leaving six distinct interrupted streams and two complete ones. Each native client passed all eight. TCP may combine writes. [Lean checks every partition](../spec/RESPONSE-TRAILERS.md) for the modeled serialization.

This is a finite event model of a forwarding decision. The socket replays test the receiving clients. They do not run a proxy or establish correctness of an arbitrary intermediary.

## Can the second GET inherit the first offer?

[TrailerOffers](TrailerOffers.tla) starts one step earlier than [TrailerRelay](TrailerRelay.tla). An HTTP/1.1 client issues two GETs, and a relay decides separately for each request whether to advertise `TE: trailers` to the origin. The relay removes the incoming hop's TE. Our modeled relay sends its own offer only if the client asked and the relay can retain the note. When either is false it omits the optional note on the return path. This is one relay policy under [RFC 9110 §10.1.4](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.4).

**Bounds.** Two client offer bits, two relay capability bits and three origin policies give 48 initial choices. The origin sends a note always, never or only when offered. A request or response advances one hop in a single action. The response carries the request number and a bit recording trailer presence. At most ten work steps advance the two GETs through send, request forwarding, reply, relay and receive. There are no failures, retries, timeouts, framing bytes or other requests in this model.

**Progress.** [The configuration](TrailerOffers.cfg) checks deadlocks and eventual receipt of both replies under weak fairness of the disjunction of work actions. Every work step advances one bounded count. Fairness rules out infinite stuttering while work is enabled. Only a completed run can take the explicit terminal self-loop.

| Change | What TLC observed |
| --- | --- |
| Baseline | 1,008 distinct states. Request order, relay promises, origin selection, delivery, deadlock freedom and completion passed. |
| Use the first offer twice and omit `PerRequest` | All 1,008 states passed. Two of the twelve distinct origin outcomes changed. |
| Restore `PerRequest` | The second Reply violates the invariant as soon as the offers differ under the conditional policy. |
| Copy the client's offer despite a relay that cannot honor it | `Promised` fails on the first forwarded request. |
| Stop forwarding the second response after an offer is withdrawn | TLC reports deadlock after the first Receive. The origin has already replied twice. |

Run `python tla/offers.py` with the pinned jar. The [checker](offers.py) reads every terminal state from TLC, checks all 48 input choices and projects the offer and reply bits on the origin hop. It verifies that equal origin inputs give equal outputs across relay choices. The [comparison driver](../comparison/boundary#can-an-offer-carry-over-to-the-next-get) selects the observed policy of each handler and sends its four pairs on loopback with `--offers`. This exercises actual origins. The proxy remains modeled and the client replay uses separate captures.

## Independent connections

[Isolation](Isolation.tla) keeps release of idle clients optional. Run `python tla/check-isolation.py` to compare progress after release with progress while another connection stays idle. The [guide](../spec/CONNECTIONS.md) explains the fairness assumptions and native tests.

[Watch](Watch.tla) checks how Blood's workers take turns at watching every connection. No request is forgotten between two workers, one free worker is enough to serve them all, and a stop is noticed while every handler blocks. Run `python tla/check-watch.py`. It also rejects dropping a report, forgetting reports too late, watching before the queue is empty, and leaving the watch for the next free worker. See [the rules](../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection).

[SocketWatch](SocketWatch.tla) does the same for the C# listener, where one thread waits and serves and a second one takes over. Run `python tla/check-socket-watch.py`. It also rejects dropping a report for a connection that is being served, waiting without looking for a report, leaving a batch with a blocked handler, and never taking the watch from one.

[Room](Room.tla) checks that a quiet Rattle connection moves between the epoll set and one worker without losing a request or getting two owners. Run `python tla/check-room.py`. It also rejects a stale event without a turn number, closing a connection with unread bytes, reporting a connection before it is in its seat, and forgetting to look at the accept queue again. See [the rules](../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection).

[WaitingRoom](WaitingRoom.tla) follows four competing clients through a single available slot. The [same checker](check-isolation.py) compares one reply with full recovery and checks the deliberately stalled teardown. See the [native replay](../bench/RECOVERY.md).

## Can the timer and a 100 both start the body?

[TimedContinue](TimedContinue.tla) separates arrival of the first byte from completion of a head. An origin can send 417 before it sees content. The scripts ending in 200 require a start first. [Two timer ticks and two slots](TimedContinue.cfg) allow the timer to win, a grant to arrive late, a partial head to outlast the timer and the budget to expire. Only work as a whole is weakly fair. Work is finite and the origin eventually completes each started head. The model has 120 distinct states. It checks deadlock, eventual termination, single release, release reasons and a monotone timer.

Run `python conformance/check.py --tlc ../scratch/tla2tools.jar` from the root. The checker also requires a violation for each of four changes. The [portable client scenarios](../conformance#waiting-for-100-continue) exercise late grants, partial heads and hints. A precise timer reset requires a local clock observation. [Lean](../lean/ContinueWait.lean) covers arbitrary finite event sequences under the stated event classification. [The decision checks](../evidence/EXPECT.md#waiting-in-the-public-clients) cover a smaller part of the compiled clients.

## Can three pending writers finish independently?

[Writers](Writers.tla) starts after admission closes with three occupied slots, each partway through a fixed-length response. Any subset of clients can start reading, in any order. The clock may tick even when work is available. Cancellation visits outstanding slots individually at expiry. The host may report completion only after all writes have terminated.

The [configuration](Writers.cfg) allows two ticks. Weak fairness applies to work as a whole. Each move opens a window, completes or cancels a write, advances time or stops the host. TLC checks 206 distinct states for deadlock, eventual stop, correct peer selection, independent progress, grace, one budget and complete accounting. Progress here requires eventual host termination. Independence separately requires an enabled finish action for each pending reader before expiry. The scheduler can still choose a tick.

| Change | Expected violation |
|---|---|
| Wait for earlier slots to finish | Independent |
| Complete a different writer when one client reads | OwnWindow |
| Cancel siblings on success | Grace |
| Renew the deadline on completion | OneBudget |
| Report stop after the first cancellation | Accounted |

Run `python conformance/check.py --tlc ../scratch/tla2tools.jar`. A second check omits `Independent` and accepts the serialized scheduler in 130 states. The checker compares the first failed state of the full model with the [mixed reader order](../conformance/cases.json). Reader 2 resumes, with no clock tick, completion or cancellation yet. The [socket regression](../spec/SHUTDOWN.md#can-the-second-client-finish-first) requires reader 2 to finish without reader 1. The model abstracts the bytes, network queues, application callbacks and time needed to perform one write.

## Did the client consume every byte before deciding?

[ClientEOF](ClientEOF.tla) starts after a valid final head. An origin intends two bytes. It chooses a cut of zero, one or two and one of three modes, persistent length, closing length or close-delimited. For a complete length-framed response the origin withholds FIN. Otherwise either an orderly FIN or a read failure can be queued behind unread data. The model keeps that prefix intact for both outcomes. The client may consume one or more available bytes at a time. Publication, reported readiness and an actual attempt to send again are separate observations.

[The baseline](ClientEOF.cfg) has 86 distinct states. Weak fairness applies to work as a whole, with finite input and one terminal signal when required. TLC checks deadlock and eventual second-call resolution. Skipping queued bytes, publishing a short reply, sending on a failed stream, retiring a reusable connection and falsely advertising readiness violate their respective invariants. Waiting for a withheld FIN deadlocks on a complete closing reply. Without `Reported`, falsely advertising readiness passes in 86 states even when the next call correctly refuses the send.

Run `python conformance/check.py --tlc ../scratch/tla2tools.jar`. The `swallow` change treats a failed read as orderly EOF. TLC violates `Published` after a close-delimited head, zero content bytes and a read error. The checker pins that trace to [the 19-byte transport script](../conformance#distinguish-a-read-error-from-eof). Omitting `Published` lets the altered model pass with all 86 states. Both versions retire and refuse the second call.

The [loopback counterpart](../spec/CLIENT-EOF.md) also cuts heads, interim replies, chunks and trailers. The model does not parse those bytes or simulate a connection pool.

## Which timer ends the read?

[ReadShutdown](ReadShutdown.tla) starts with a pending application read or trailer drain. The body-first case has spent one of two ticks before stop. Grace lasts three ticks. In the grace-first case the body has four ticks left and grace has two. The peer can make progress without finishing. In the successful history the peer finishes before the next tick. One cooperative handler always tries to return a success.

Under weak fairness of the disjunction of work steps, [TLC](ReadShutdown.cfg) visits 42 states and checks deadlock, eventual stop, publication only on completion, time accounting and the two outcomes. Clocks advance in discrete steps. The read result and handler return take no additional ticks. Shutdown, peer progress and the observed return are distinct actions. There is no byte parser or scheduling guarantee for uncooperative code.

Renewing the body timer at stop violates OriginalBudget. Remove that one invariant and the model passes in 44 states. Publishing after a failed read violates Publication. Charging an ordinary read failure to the host violates Accounting. The [portable checker](../conformance/check.py) matches each trace to a [shutdown case](../spec/SHUTDOWN.md#can-a-failed-upload-count-as-drained). The C# control reproduces the renewal error on both input paths.

## When the handler stops reading

[RequestEnd](RequestEnd.tla) starts after an accepted request head and any Continue. A client produces events, a forwarder passes them in order and a server consumes them. Fixed framing ends at event two. For chunked framing the last three events are a zero chunk, one trailer and the blank line. One branch keeps the client open waiting for a final response after the first byte. The other lets it send any nonempty prefix, ending in EOF on truncation.

The [configuration](RequestEnd.cfg) checks a finite, monotonically advancing exchange with weak fairness for the disjunction of work steps. The baseline visits 312 states. Only a terminal state has an explicit stuttering transition. No scheduling deadline, unbounded body, failure of a callback to return, second client or arbitrary transport reset is modeled.

| Change | TLC observation | [TCP replay](../conformance/request_body.py) |
|---|---|---|
| Reuse on handler return | Boundary fails after the first event | Stop after one byte of a fixed body and require Connection close |
| End at the zero chunk | Boundary fails after the third event | End the stream at byte 12 of the chunked suffix and expect 400 |
| Always close | Useful fails on a complete fixed request | Drain, then dispatch the following GET |
| Wait for more data on early return | Deadlock after the first event | Withhold the rest of the POST until the response arrives |

Removing Useful lets the always-close change pass the remaining checks. The [runner](../conformance/check.py) checks the final states and matches each witness to a scheduled exchange. The [application observer](../spec/REQUEST-END.md) executes those cases independently. Replay with `python conformance/check.py --tlc ../scratch/tla2tools.jar`.

## Client pipeline

[ClientPipeline.tla](ClientPipeline.tla) models one client submitting three requests, an ordered intermediary in both directions and an origin that withholds responses until it sees all three requests. The origin either closes on final 1, 2 or 3, or sends three persistent finals with zero or one informational response before each. A relay may get ahead of the consumer. One response event stands for a complete message.

The [configuration](ClientPipeline.cfg) checks four safety invariants, deadlock and eventual completion under weak fairness of `Work`. Each work step increases a bounded counter. Terminal stuttering is explicit. There are 318 generated and 183 distinct states in the baseline. Request bodies, byte framing, peer crashes, cancellation, buffer limits and unbounded progress are outside this model.

| Change | Expected finding | [Portable witness](../conformance/pipeline.py) in the seeded run |
|---|---|---|
| Count a hint as a final | Owner | hints |
| Stop on read-ahead with a queued successor | Drained | close-middle |
| Report success on early closure | Reported | close-first |
| Wait for one reply before sending the second request | Deadlock | close-first, before any reply |

With `Reported` removed, the short-batch change passes the remaining properties. [The runner](../conformance/check.py) checks the final trace state and looks up the corresponding schedule. It uses one worker and seed 1. Replay with `python conformance/check.py --tlc ../scratch/tla2tools.jar`. [Decision proofs and the changed caller](../spec/CLIENT-PIPELINE.md).

## Switch after a pipeline

[PipelineSwitch](PipelineSwitch.tla) starts with HEAD and GET outstanding. An ordered relay may deliver a second final before the client finishes the first. The client may then write one switch request. The relay forwards it and the origin either answers or disconnects. The five endings cover a clean boundary, surplus, an early close, a closing last reply and EOF during the switch. CONNECT and Upgrade share these abstract events.

The [configuration](PipelineSwitch.cfg) checks three invariants, deadlock and eventual termination. Weak fairness of Work excludes infinite stuttering while a transition is possible. The finite counters and one-way changes permit no other nonterminal cycle. The seeded baseline generated 51 states, 42 distinct. The model assumes a terminating transport and callbacks. It does not model byte framing, cancellation, concurrent requests from another caller or elapsed time.

| Fault | Failing property | [Concrete schedules](../conformance/pipeline_handoff.py) per client |
|---|---|---:|
| Write after reading surplus | Permission | 250 |
| Transfer despite incomplete switch | Accepted | 190 |
| Retire despite clean completion | Useful | 250 |

Remove Permission and the first change passes every remaining check. Each counterexample maps to an ending after two delivered finals. The runner checks that the corresponding example class exists for both CONNECT and Upgrade. It checks the abstract trace separately from the observer's byte-level replay. Reproduce with the same TLC command above.

## Writing a batch

[PipelineWrite](PipelineWrite.tla) begins after local validation. One client sends two heads and flushes before reading. Once a complete head is accepted, the origin may process it, including after a local failure. Cancellation can occur while writing or flushing. An in-flight operation can return success after cancellation.

The [configuration](PipelineWrite.cfg) checks two state invariants, one action property, deadlock and eventual resolution. A write either fails or accepts another head. Weak fairness of Work prevents indefinite stuttering before resolution. Finite processing and cancellation steps cannot keep a stalled transport alive forever in this model. It assumes eventual I/O completion and abstracts away individual octets, clocks and the response parser. The seeded baseline generated 73 states, 35 distinct.

| Mutation | Property | Implementation replay |
|---|---|---|
| Allow reuse after accepting only the first head | Retire | [Cut 32](../conformance/pipeline_write.py) |
| Start a flush when the pending write returns after cancellation | NoFlush | [Release the suspended write](../tests/library/csharp/PipelineWriteChecks.cs) |
| Start reading when a pending flush returns after cancellation | Receive | [Release the suspended flush](../tests/library/csharp/PipelineWriteChecks.cs) |

Removing NoFlush lets the first late completion start another transport operation. The mutated client still closes before reading. All remaining properties hold in the reduced run. The portable checker verifies the failing trace endpoints with one worker and seed 1. Use the TLC command above and [run the .NET mutations](../spec/CLIENT-PIPELINE.md#reproduce) separately.

## Delayed delivery

[DelayedDelivery](DelayedDelivery.tla) starts with a complete HEAD, part of a GET visible to the peer and its remaining bytes queued. The client retires on timeout. A separate request then succeeds. An independent replacement changes one stored value once. Draining the old stream can deliver or lose the remainder. A read samples the store at dispatch, which can follow delivery by several steps.

The [configuration](DelayedDelivery.cfg) checks 11 distinct states, 16 generated, with one worker and seed 1. Weak fairness of Work rules out indefinite stuttering while work is enabled. Each action advances a finite stage, so the store eventually changes and the tail is lost or read. The terminal self-loop permits quiescence. This assumption excludes a forever-blocked transport.

| Change | Result |
|---|---|
| Dispatch before the final bytes arrive | Boundary fails |
| Always return the original value | Snapshot fails. Dropping Snapshot admits this change. |
| Send the old request again at recovery | NoReplay fails |
| Require retirement to prevent later dispatch | Fence fails even when replay stays false |
| Require one fixed version in all orders | OldOnly and NewOnly each fail in a different order |

Run `python conformance/check.py --tlc ../scratch/tla2tools.jar`. The [checker](../conformance/check.py) validates counterexample endpoints. The [store comparison](../spec/DELAYED-DELIVERY.md) exercises both results in separate runs. This model abstracts TCP, timers and parsing. It assumes a single atomic store read and successful recovery.

## Retirement and handoff

[Retirement](Retirement.tla) starts after I/O has begun. An explicit disposer can race a final result or a protocol handoff. The model distinguishes the token sample from the atomic claim, the start of transport disposal from its completion and the exchange result from the cleanup diagnostic. The actor that starts disposal owns its result. The model abstracts ordinary exchange outcomes and only models the cancellation sample for handoff.

The [configuration](Retirement.cfg) reached 144 distinct states, 272 generated, with one worker and seed 1. Weak fairness of Work prevents permanent stuttering. The actions form finite stages with at most one cancellation, one explicit claim and one cleanup. If cleanup is pending it must eventually succeed or fail. Done has a terminal self-loop. This excludes transports that never return.

| Change | Counterexample |
|---|---|
| Ignore a positive cancellation sample | Sampled fails when the caller receives the stream |
| Claim a stream after explicit disposal won | OneOwner fails with cleanup already started |
| Return before automatic disposal finishes | Joined fails while disposal is pending |
| Replace the primary outcome with a cleanup error | Primary fails. Omitting it admits the mutation. |
| Treat a reset as refusal (`reset`) | Primary fails. Replay CONNECT with only `HTTP` before a reset. |
| Hide a refusal on failed close (`hide`) | Primary fails. Replay CONNECT with a complete 403 and a close error. |
| Forbid handoff whenever cancellation has happened by publication | Absolute fails when cancellation arrives between sample and claim |

The [portable runner](../conformance/check.py) checks violation names and final state fields. Run `python conformance/check.py --tlc ../scratch/tla2tools.jar`. [Public regressions and the Release code check](../spec/RETIREMENT.md) exercise the corresponding client decisions. There is no deterministic application hook between the sample and atomic claim. The Absolute counterexample is model evidence.

Removing Primary admits both `reset` and `hide`. The runner maps their terminal states to [controlled client inputs](../conformance/switch_failure.py). The [before and after results](../spec/SWITCH-FAILURE.md) explain what a transport release count missed.

## When can the client send FIN?

[EchoRelay](EchoRelay.tla) begins after both 101 responses. A client sends two distinct bytes. The relay forwards one or two at a time. An incremental origin can echo each forwarded byte and the client can receive it while still sending. At client FIN the relay either finishes both directions after forwarding the last input or preserves the reverse path until the echo is delivered. These are two idealized policies. There is no clock, packet loss or error recovery.

The [configuration](EchoRelay.cfg) checks ordered progress of the counters, exact output on closure, deadlock and eventual closure. Weak fairness of Work excludes infinite stuttering while any action is enabled. Every action increases a bounded counter or sets a flag once. A terminal self-loop is allowed only after close. With one TLC worker and seed 1 the baseline generated 55 states, 34 distinct.

| Change | Counterexample |
|---|---|
| Send FIN as soon as all input has been sent | Closed with an empty echo |
| Accept one byte less than expected | Closed with just 00 |
| Copy the first byte twice | Count correct, output 00 00 |
| Origin waits for FIN before echoing | Both bytes forwarded, no echo and no FIN. Deadlock. |

Run `python conformance/check.py --tlc ../scratch/tla2tools.jar`. Removing Exact admits the first three mutations. The runner matches their final states to the [portable socket replays](../conformance#check-a-counted-echo). These reproduce the bytes at the client, leaving proxy scheduling to the [separate live experiment](../comparison/upgrade). The deadlock is model evidence. [Lean](../lean/EchoRelay.lean) removes the two-byte bound for the prefix argument under an ordered echo assumption.

## Which hop owns the authority?

[Forward](Forward.tla) models two pipelined requests, first a HEAD to `first.test` and then server-wide OPTIONS to `origin.test`. Client, last proxy and recipient can advance independently over two reliable ordered links. Messages are atomic. The recipient records deliveries to either authority. The model assumes valid syntax, eventual work under weak fairness, and a last proxy that regenerates Host. The work steps are finite and strictly advance a cursor. The terminal self-loop represents quiescence.

Run `python conformance/check.py --tlc /path/to/tla2tools.jar`. The baseline has 10 distinct states with no deadlock and reaches both deliveries. The `peer` fault violates Agreement immediately, `stale` violates Destination, and `slash` violates Resource. With Agreement removed the `peer` fault passes because the intermediary corrects the field. The checker [reconstructs each changed prefix](../conformance/forward.py) and compares it with the same socket oracle used by all three clients. The model omits responses, connection loss, credentials and byte segmentation. See the [wire example](../spec/TARGETS.md#why-does-a-trailing-slash-matter).

## Can a reporter cost a listener slot?

[SlotFailure](SlotFailure.tla) checks the [C# recovery schedule](../tests/library/README.md#c-slots-after-an-unexpected-error). Three of four slots remain occupied throughout. Each holds three bytes. The model tracks the remaining three bytes and the fourth slot for eight failed uploads. A peer may queue at any point from failure through reporting. The reporter can return or throw. Weak fairness of the driver and server work rules out an infinite pause at an enabled step. The model assumes each callback eventually finishes. It excludes process death, deadlines and application tasks that retain an upload.

Run `python conformance/check.py --tlc ../scratch/tla2tools.jar`. The [configuration](SlotFailure.cfg) checks for deadlocks, eventual service of all eight peers and two observations of the balance. The normal model explored 80 distinct states in 121 generated states.

| Change | TLC observation | [Socket replay](../evidence/check-slot-loss.py) |
|---|---|---|
| Let the original error escape | Deadlock before the first report | Three uploads finish, the queued peer times out |
| Propagate the reporter exception | Deadlock after one report | The same timeout after the reporter throws |
| Report twice | `OnReturn` fails | One transport failure, two reports for the first ID |
| Return bytes after notifying the host | `AtReport` fails | The reporter sees zero, the next request sees three |

Delete only `AtReport` and the late refund passes all remaining checks. The model and test observe the same sequence at this boundary. Neither establishes that every compiled exception path follows it.

## Who serves the queued request during a restart?

[Activation](Activation.tla) starts after one worker has sent `100 Continue` for a POST. A second client sends a GET on a different connection. The supervisor keeps its listening socket open throughout the change. When the old server stops accepting, it can release its copy and finish the admitted POST independently. The replacement inherits another copy. Only the replacement may dispatch the GET.

The [socket replay](../evidence/check-listener-activation.py) exercises the case in which the GET is already queued. Withhold the POST body, stop admissions on A, start B, receive B's GET reply, then finish the POST on A. Reverse A and B for rollback. Waiting for A to exit before starting B leaves each participant waiting for another. This is a [deployment rule](../spec/ACTIVATION.md), independent of how either server parses requests.

**Bounds and assumptions.** One supervisor, two processes with one slot each, one change in either direction, two valid requests. The GET can also arrive during or after the change. The POST body can arrive any time after stop or wait for the GET outcome. Model steps include both orders of releasing and inheriting descriptors. Closing one copy leaves the underlying socket usable. Stopping admissions is atomic and precedes starting the replacement. The model assumes working peers, sufficient backlog, no timeout and a successful launch. It excludes an accept already in flight at stop, crashes, descriptor numbering, byte segmentation and OS scheduling delays.

The [configuration](Activation.cfg) checks safety, deadlock and eventual completion. Every work step advances a finite phase, so weak fairness of their disjunction excludes indefinite stuttering while work remains. Only a finished run explicitly idles. The pinned TLC run generated 240 states, 112 distinct.

| Change | Counterexample |
|---|---|
| Shut down the listening socket when releasing the old copy | `SharedSocket` fails even though the host still holds a descriptor. |
| Reset the queued peer during release | `PreserveQueue` fails while the POST remains granted and the socket keeps listening. |
| Abort the admitted POST on release | `KeepGranted` fails. |
| Let the old worker dispatch the GET after completing the POST | `NoLate` fails before release of the old copy. |
| Deliver the same GET twice | `Once` fails even with the correct generation. |
| Start the replacement only after the POST reply | Deadlock with only the host holding the listener, the GET queued and the POST waiting for its body. |

**What can a weaker specification miss?** Counting a reset as a terminal outcome lets the system make progress without serving the queued client. Delete only `PreserveQueue` and the queue reset passes every remaining check in 136 distinct states. A successful restart and an open port alone cannot establish continuity.

Run `python conformance/check.py --tlc ../scratch/tla2tools.jar` from the repository root. The [portable runner](../conformance/check.py) checks both the queue-loss and deadlock traces. The exported kit includes the model, configuration and controls. The socket replay lives in the project.

## Does the first expired upload stop the other two?

[ReaderDeadlines](ReaderDeadlines.tla) checks three concurrent uploads on separate connections. A body has eight ticks from admission, including time before stop. The host stops admission at tick 4 and gives all readers together six more ticks. Reader 1 started at zero. It receives a partial fragment at tick 2, 4 or 6, then stalls. Readers 2 and 3 start just before the stop at tick 4. Their body deadlines fall at tick 12, beyond the common deadline at 10.

| Schedule | Before reader 1 expires | Tick 8 | Tick 9 | Host outcome |
|---|---|---|---|---|
| Finish | Reader 2 finishes at tick 5, 6 or 7 | Reader 1 fails | Reader 3 finishes | Drained at 9 |
| Expire | Both younger readers wait | Reader 1 fails | Reader 2 finishes | Reader 3 fails at 10 and the host reports TimedOut |

A tick represents 300 ms in the [socket checks](../spec/READER-DEADLINES.md). The three event times and four completion schedules give twelve plans. Due events in a tick can occur in either order. A completion stands for receipt of the entire remaining fixed body or the end of trailers and a successful reply. A failed read suppresses the handler's attempted success. Framing, actual EOF, successor suppression, restart, timer precision and delivery of cancellation to a blocked system call need separate evidence.

[The configuration](ReaderDeadlines.cfg) checks deadlines against the original times, the readers that finish, publication, the host report, deadlock and eventual termination. The clock advances after every event due in the current tick. This assumes the handler and transport steps can finish within their assigned tick. Weak fairness of the disjunction of work steps excludes indefinite stuttering. Each plan has finitely many such steps. Only the terminal state explicitly idles.

| Change | What TLC detected |
|---|---|
| Cancel every pending reader on the first body timeout | `Independent` fails at 8. All three readers fail while readers 2 and 3 still have two ticks of grace. |
| Restart the oldest body timer on a partial read | `OriginalBudget` fails at 9 with reader 1 still pending. |
| Give the remaining readers fresh grace after each completion | `OneGrace` fails at 11 while reader 3 waits. |
| Send a successful response after a failed read | `Publication` fails at 8. |
| Count an individual body timeout as host expiry | `Accounting` fails when the last reader finishes at 9. |

The first fault has no effect with a single pending reader. In the three-reader expire schedule it prevents reader 2's reply and ends reader 3 early. Remove only `Independent` and the changed model passes in 170 distinct states. It terminates on time and reports a drain before the deadline, even though it cancelled both healthy peers.

Run `python conformance/check.py --tlc ../scratch/tla2tools.jar`. The pinned TLC run generated 268 states, 200 distinct, for the unmodified model. These bounds describe the schedules above. They do not establish a general bound on how many simultaneous readers a server can support.

## Can cancellation undo a read that already has permission?

[ReadPublication](ReadPublication.tla) separates three decisions in the C# streaming server. The [reader](../src/csharp/Server.cs) samples cancellation before accessing the destination. A successful sample authorizes that read, even if obtaining the span triggers cancellation. The [response path](../src/csharp/Application.cs) still has to decide whether the handler may answer and whether the next request can run.

The [controlled replay](../tests/library/csharp/ReadPublicationChecks.cs) starts a POST followed by a queued GET. For the fixed body, consume `a` first. The next read has `bc` ready and a destination containing `???`. In the `Destination` schedule, `GetSpan` cancels the host before returning the span. The caller should see `bc?`, a count of two and a complete request. The handler tries to answer, but there must be no response write or successor call. Both inline and delayed transport completion can reach this point.

| Cut | What one authorized read publishes |
|---|---|
| Fixed body | Last two bytes and complete framing |
| Chunk data | Last two bytes with trailers still hidden. The live control checks that state before draining the chunk terminator, zero chunk and trailers. |
| End of trailers | Zero bytes, verified completion and visible trailers without accessing the destination |

**Counterexample.** TLC steps through `Sample → Access → Cancel → Publish`. The `revoke` control denies the fixed read at publication. It violates `StableGrant`. Remove only that obligation and the same control passes all remaining checks in 64 distinct states. Both versions stay silent on the wire. Observing the read result inside the handler distinguishes them.

The other controls ignore cancellation seen at the sample (`Authorization`), report chunk data as the message end (`Boundary`), send a reply after cancellation (`Response`) or dispatch the successor despite cancellation (`Reuse`).

**Bounds and assumptions.** The [configuration](ReadPublication.cfg) checks safety, deadlock and eventual termination. One handler makes one final read with at most one host cancellation through handler return. Cancellation before the read or during refill is represented by cancellation at the sample. The model also permits cancellation after a successful drain. Every work step advances the phase or completes the single drain. Weak fairness of work prevents indefinite pauses. Only a finished run explicitly idles.

The model assumes timely transport completion, valid framing, a destination that returns normally and a handler that eventually finishes. It groups the response decision with handler return. Byte copying, timeouts, transport ownership and cancellation during a response write need separate evidence. Run `python conformance/check.py --tlc ../scratch/tla2tools.jar` from the repository root. The unmodified model generated 87 states, 64 distinct.

## How many idle peers can one arriving client displace?

[IdleBatch](IdleBatch.tla) models the [C# watcher](../src/csharp/IdleSlots.cs)
with 128 eligible idle peers and one client in the listen queue. One scan
can choose 16 readers. If their workers have yet to release a slot at the
next tick, the listener still looks full and the **same** client is still
waiting. A per-scan limit alone permits another 14 choices from the 112
remaining peers. That gives a possible schedule for [#145](https://github.com/davidfowl/wirelab/issues/145).
There was no worker trace of the original 30 closures.

The model counts original peers by state. A scan moves a batch from
`idle` to `pending`. Each selected read can still return data and become
`busy`, or observe cancellation and start `closing`. A slot becomes free
only when its worker publishes a vacancy. The watcher defers another scan
while pending or closing peers remain. If every read returned data, it may
choose from the remaining idle peers. The [socket test](../tests/library/idle_slots.py)
counts closures per arrival. The model also counts unresolved claims toward
that limit since they could all still close.

From the repository root, with the pinned TLC jar in `../scratch/tla2tools.jar`
or `TLC_JAR`, run `python tla/check-idle-batch.py`. The [runner](check-idle-batch.py)
checks the named failure and the counterexample's last state for each control.

| Rule | TLC result |
| --- | --- |
| Defer while pending or closing | 22,840 distinct states. Peer counts balance, at most 16 can close, no deadlock and progress holds. |
| Allow every tick to choose again | Two scans leave 30 pending before a single worker releases a slot. |
| Forget closing workers | After 13 reads win and three close, the next scan can select 14 more. Up to 17 can close. |
| Clear the retirement mark before publishing a vacancy | A second scan can choose 14 while three workers are between those two writes. |
| Forbid a retry even if all readers win | Deadlock with 16 busy peers, 112 idle peers and the client still waiting. |

The `freeLast` control distinguishes the order of two writes in
[`IdleSlots.Release`](../src/csharp/IdleSlots.cs). Each worker in
`leaving` has made the first write. Decrementing `taken` first means that
a scan that sees the cleared mark can still see the vacancy
in its final capacity check. Clearing the mark first leaves a window with
a full listener and no sign that workers are releasing slots.
[ListenerSchedules.DelayedBatch](../tests/server/simulation/ListenerSchedules.cs)
holds reads and drains across scan ticks. A [separate control](../tests/server/simulation/listener.py)
inserts a watcher tick between these writes in two temporary builds,
one per write order. The [Lean model](../lean/IdleBatch.lean) assumes a
visible selection or vacancy and allows partial batches at any capacity.

Progress means that either the client is admitted and the batch settles,
or all original peers become busy. It assumes weak fairness of the combined
work action. Each original peer advances at most four times, from idle to
pending to closing to leaving to released. A read that wins ends in busy
instead. With one acceptance this allows at most 513 advancing steps, so
other work cannot starve a continuously enabled step forever. A delay may
still span any number of ticks.

Each scan selects a full batch atomically. This leaves out changed stamps,
socket readiness checks, memory ordering inside the scan, later arrivals
and peers becoming idle again. The result gives no time bound or
proof of refinement to the runtime. See the [connection policy](../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
for the implementation checks and the separate [former Blood worker model](https://github.com/davidfowl/wirelab/blob/fc62fa15/tla/IdleSlots.tla).
