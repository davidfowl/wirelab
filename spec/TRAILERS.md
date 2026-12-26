# Trailer delivery and round trips

[Go's trailer reader](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L993-L1055)
limits trailer parsing, distinguishes early EOF, and separates processing
from automatic drains. [Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L564-L590)
has separate field and completion callbacks and clears state between
requests. [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_chunked_filter_module.c#L231-L324)
creates the trailer block at the end of chunked output. These sources
suggest three separate questions. Which fields were received? Has the
message completed? Which fields are allowed in a new outgoing message?

For the reverse direction, [follow two same-name fields through a response](RESPONSE-TRAILERS.md) from a production server, through a modeled relay and into the three client readers.

## Receiver contract

[RFC 9112 §§7.1 and 7.1.2](https://www.rfc-editor.org/rfc/rfc9112#section-7.1.2)
place the trailer section after the last chunk and require a terminating
empty line. [RFC 9110 §§6.5.1–2](https://www.rfc-editor.org/rfc/rfc9110#section-6.5.1)
restrict merging with initial fields and require processing repeated
values in order. We keep all accepted trailer occurrences separate.

* The last chunk ends the payload. The final CRLF completes the message.
  Before that LF, even a complete trailer field remains private. EOF,
  syntax errors, forbidden names and [limit violations](SECTIONS.md) abort
  publication. Streaming consumers may already have received body data.
* Normalize ASCII field names to lowercase and strip outer spaces and
  horizontal tabs. Retain internal octets including colons and obs-text.
  Preserve repeated occurrences and their order. Ignore initial fields
  when deciding which trailers were received. A Trailer announcement is
  advisory and never creates a value.
* Local policy rejects Host, Content-Length, Transfer-Encoding, Connection,
  TE, Trailer, Upgrade, Expect, Authorization, Proxy-Authorization,
  Content-Type, Content-Encoding, Range, If-Range, If-Match, If-None-Match,
  If-Modified-Since and If-Unmodified-Since in trailers. This is a conservative
  subset of sensitive field names. Keeping an extension value for inspection
  confers no authority to interpret or forward it.

[C#](../src/csharp/Trailers.cs) returns a separate array on completion.
[Blood](../src/blood/request.blood) builds a normalized buffer and the
[section reader](../src/blood/server.blood) sets ready at the final
empty line. [Rattle](../src/rattle/src/message.rs) returns an ordered vector
from the body reader. Existing streaming routes can discard this result.

## What the handler sees

Suppose the initial fields contain `X-Note: end` and the trailer contains
`X-Note: begin`. Which value should the application see? Both, in separate
collections. [RFC 9110 §6.5.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.5.1)
allows recipients to discard trailers and restricts when they may merge
them. Our buffered API makes a stronger promise. It exposes every accepted
trailer, in order. [§5.1](https://www.rfc-editor.org/rfc/rfc9110#section-5.1)
makes names case insensitive. Returning lowercase names is our API choice.

We define `X-Note` as optional test metadata allowed in either section.
The [echo examples](../examples) set `X-Observed-Note: yes` exactly when
a **trailer** named `x-note` has the case-sensitive value `end`. In this
table, `\t` represents a tab. The last five cases announce `Trailer: X-Note`.

| Initial X-Note | Trailer line | Signal | What this distinguishes |
| --- | --- | --- | --- |
| `end` | absent | absent | Looking in the wrong collection |
| absent | absent | absent | Treating an announcement as a delivered field |
| absent | `X-Note: END` | absent | Lowercasing the value |
| absent | `x-NoTe:\tend \t` | yes | Normalizing the name and stripping outer whitespace |
| `begin` | `X-Note:end` | yes | Giving the initial field precedence |
| `end` | `X-Note:begin` | absent | Searching both collections for a match |

The [original Blood reader](https://github.com/davidfowl/wirelab/blob/57a03e7/src/blood/request.blood#L139-L160)
lowercased names in the fixture buffer but copied the wire spelling into
the public request. Rebuilding that reader with the new handler reproduced
the missing signal in row four. The [fix](../src/blood/request.blood)
uses one function for both paths. [All six observable handlers](../comparison/boundary)
now give the expected results. The [library test](../tests/library/boundaries.py)
also sends a second empty echo to catch stale state on a reused connection.

### How much of this is proved?

[TrailerObservation](../lean/TrailerObservation.lean) connects three claims.

1. **One byte.** The [checker](../evidence/check-trailer-observation.py) matches
   the entire unoptimized Blood helper against an [LLVM template](../verification/ir/field_name_byte.template).
   It extracts the unsigned bounds and increment. Lean checks all 256 inputs
   against its own character conversion, including the no-overflow condition.
2. **One message.** Induction extends the conversion to arbitrary names and
   ordered lists of fields, including duplicates. The [segmented reader](../lean/SegmentedTrailers.lean)
   supplies the content, pairs and unread bytes. With enough decoder steps,
   every partition of the canonical serialization produces the same normalized
   list and leaves the entire suffix intact. Every strict prefix of the message
   produces no completed result.
3. **One application decision.** `signaled` proves both directions. A positive
   signal requires a matching trailer and every matching trailer produces a
   signal. Initial fields can have any values. The model defines trimming as
   removing outer spaces and tabs. The [response reader](RESPONSE-FIELDS.md#what-did-the-clients-publish) now shares that definition and the Blood name helper.

Run `source env.sh` and `python evidence/check-trailer-observation.py` in the
[provisioned workspace](../docs/guide.md#toolchains). Changing the compiled
upper bound from 90 to 89 skips `Z` and breaks `correct`. Combining headers
and trailers in the model breaks `complete`.

The proof assumes the template interpretation and the delimiter-safe
[canonical field grammar](../lean/TrailerPairs.lean). The checker counts
two calls in Blood's field reader. It cannot establish when those calls
execute or where the resulting bytes go. The capture loops, trimming code,
compiler optimizations, policy filters and socket delivery remain outside
this proof. C# and native Rattle have live tests for this handler decision.
Neither handler has a refinement proof here.

## Sender and demonstration

POST /trailers echoes the staged binary body with chunked framing.
The fixture defines X-Trace as an optional list of opaque trace labels
separated by commas, allowed in either section. Repeated lines preserve
list order. Initial X-Trace values never enter the outgoing trailer list.
The fixture sends only trailer X-Trace values, never other names. It
declares that name in Trailer if a value will follow. The response retains
the body even if the trace metadata cannot be sent.

## Negotiating trailer delivery

[Go's test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/httputil/reverseproxy_test.go#L125-L132)
sends two TE fields, first foo and then bar, trailers.
[The proxy](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/httputil/reverseproxy.go#L508-L514)
checks membership across occurrences. Our original whole-field comparison
missed this case. We use the example as an input and determine expected
behavior from the RFC and explicit receiver policy.

[RFC 9110 §10.1.4](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.4)
defines the list and requires senders to nominate TE in Connection.
[§12.4.2](https://www.rfc-editor.org/rfc/rfc9110#section-12.4.2) defines
weight syntax. [RFC 9112 §7.4](https://www.rfc-editor.org/rfc/rfc9112#section-7.4)
forbids sending chunked in TE. Clients always accept chunked. A preference
for an additional coding does not oblige a server to use it.

* Concatenate member sequences from complete TE field values in order.
  Recognize only a bare case-insensitive trailers member. Quoted parameters
  can contain escaped quotes and commas. Empty TE is valid.
* Local policy reserves q for a single final weight with no spaces around
  the equals sign. Reject chunked, parameters on trailers, malformed offers
  and more than 16 empty members with 400 and close before Continue. These
  are receiver choices. Count empty members separately in Transfer-Encoding.
* Only send X-Trace when the entire offer is valid, the client opted in,
  Connection nominates TE and Connection does not nominate X-Trace. Missing
  nomination suppresses the field. Transfer-Encoding alone selects transfer
  codings for the incoming body. Additional response encoders remain open.

[Lean](../lean/Preferences.lean) proves quality recognition equivalent to
the two grammar branches for arbitrary lists of octet values. After
tokenization, folding repeated fields grants willingness exactly when a
bare member exists and no member is malformed. [AnTT](../antt/src/Lib.antt)
proves rejection anywhere in a member sequence. Neither proof verifies
the scanners or Connection processing. Run `bash evidence/check-preferences.sh`,
`bash evidence/check-antt.sh` and `python -m tests.server.preference_checks`.
[Lean](../evidence/preference-proof.log) and [AnTT](../evidence/preference-antt.log)
reject deliberately weakened models. [Loopback](../evidence/preferences.log)
groups the complete valid weight language into batches of up to 100 members,
checks the next pipelined request and withholds the body on invalid offers.
Rattle ran in compatibility mode.

## Running the fixture

From the project root after building, start the C# listener and call it
from another terminal with the Blood client.

```sh
source env.sh
dotnet src/csharp/bin/Release/net11.0/Direct.dll serve
```

```sh
printf hello | src/blood/wire trailers 18094
```

The diagnostic output starts with a decimal byte count followed by LF,
then exactly that many body bytes, then normalized name:value lines with
CRLF and one final empty line. The count separates binary payload from
metadata. The command sends two X-Trace occurrences, client and done.
An empty body uses chunked framing without an Expect field.

## Verification

[Trailers.roundTrip](../lean/Trailers.lean) proves exact ordered recovery
of nonempty CR/LF-free lines and arbitrary suffix bytes. The split theorem
covers any byte boundary. hidden and badEnding cover missing or incorrect
LF. [TrailerPairs.pairsAndSuffix](../lean/TrailerPairs.lean) proves the
inverse for normalized pairs whose names exclude the colon and whose
components exclude CR and LF. The model separates at the first colon.
It does not prove raw token validity, normalization, the policy filter or
implementation refinement. AnTT trailerOrder and trailerAbort use
abstract events and retain repeated identities.

Run the following with listeners stopped.

```sh
source env.sh
python evidence/control.py
bash evidence/check-trailer-pairs.sh
bash evidence/check-antt.sh
python -m tests.framing.trailer_checks
```

[Lean controls](../evidence/trailer-controls.log) detect reversing lines
and premature publication. The [pair control](../evidence/trailer-pairs.log)
drops the value. AnTT rejects publishing a partial list after a failed
section. [Loopback results](../evidence/trailers.log) cover all nine
pairings with empty, short binary and multi-chunk bodies. Additional
probes withhold the last LF, exercise an 8,192-byte field and a subsequent
empty section, and check forbidden names and truncation. The silence
interval is a finite observation. The linked log records the earlier run.
The [comparison](../comparison/boundary) includes the native Rattle example.
To use the native fixture here, set `RATTLE_EXE=src/rattle/bazel-bin/wire`
for the Python trailer checks after building that target.

## From application writes to the following message

[TrailerBody.complete](../lean/TrailerBody.lean) composes the existing
canonical chunk-size reader and application-write model with the section
reader. For any finite list of writes, including empty writes, normalized
field pairs and arbitrary following bytes, reading the serialized body
recovers the concatenated payload, ordered pairs and untouched suffix.
The decoder has enough fuel for every nonempty chunk and the last chunk.
TrailerBody.truncated proves failure if EOF occurs immediately before
the LF of the terminating blank line. TrailerBody.emptyCompatible shows
that an empty field list produces exactly the former chunk encoding.
This model excludes chunk extensions. [ExtendedBody](EXTENSIONS.md) adds them. Neither imposes the live
resource ceilings. Those remain separate obligations.

Run `bash evidence/check-trailer-pairs.sh --live`. A mutation drops a byte
between the last chunk and the section. [Lean rejects it](../evidence/trailer-pairs.log).
Then [Lean emits](../lean/EmitTrailer.lean) a binary sample including
empty writes, CRLF inside data, two same-name fields, an embedded colon
and an octet above 127. [The harness](../tests/framing/trailer_fixture.py) checks the
exact bytes independently before feeding them to the request and response
readers, each followed by another message. Live agreement is evidence of
interoperability on this example. Implementation refinement remains open.

The [observed run](../evidence/lean-trailer-live.log) used a 60-byte
encoded body. All three direct listeners preserved the following request
across 61 two-write schedules. All three clients recovered the next
response at write widths of 1, 7 and 4,096 bytes. TCP can coalesce writes.
