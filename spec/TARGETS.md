# Which authority does a request identify?

[RFC 9112 §3.2](https://www.rfc-editor.org/rfc/rfc9112#section-3.2)
requires a 400 response for missing, multiple or invalid Host fields.
A client that sends absolute-form must match Host to the URI authority.
An origin server receiving absolute-form must use the target authority
and ignore the supplied Host for selection. These are separate duties.

| Form | Input example | Selection after one valid Host |
| --- | --- | --- |
| Origin | GET /authority?next=/x | Host |
| Absolute | GET http://a.test/authority | a.test even with Host b.test |
| Absolute, `https` | GET https://a.test/authority | [421 and a close](#what-does-an-https-target-get) |
| Authority | CONNECT localhost:18094 | Explicit target and port, subject to the [local tunnel policy](HANDOFF.md) |
| Asterisk | OPTIONS * | Host, with server-wide Allow response |

## Why does a trailing slash matter?

Suppose an application is connected to `proxy.test:8080` and wants the options for the entire server `origin.test`. The following two requests have different meanings.

| Application target | Client to proxy | Last proxy to origin |
| --- | --- | --- |
| Entire server | `OPTIONS http://origin.test HTTP/1.1` | `OPTIONS * HTTP/1.1` |
| Root resource | `OPTIONS http://origin.test/ HTTP/1.1` | `OPTIONS / HTTP/1.1` |

Both requests send `Host: origin.test`. Both omit the optional port. In the first row the URI has **an empty path and no query**. [RFC 9112 §3.2.4](https://www.rfc-editor.org/rfc/rfc9112#section-3.2.4) requires the last proxy to restore the asterisk. The library only accepts the asterisk with OPTIONS. An ordinary request uses a slash-prefixed path with an optional query. Passing an entire URL as the path would create a second place to set the destination.

### Where should we check Host?

```mermaid
sequenceDiagram
    participant C as Client
    participant P as Forward proxy
    participant O as Origin
    C->>P: GET http://origin.test/a HTTP/1.1
    C->>P: Host: proxy.test:8080
    Note over C,P: Client error visible here
    P->>O: GET /a HTTP/1.1
    P->>O: Host: origin.test
    Note over P,O: The proxy has replaced Host
    O-->>P: 204 No Content
    P-->>C: 204 No Content
```

The green light from the origin would be misleading. [RFC 9112 §§3.2 and 3.2.2](https://www.rfc-editor.org/rfc/rfc9112#section-3.2.2) assign duties on **both** links. The client generates Host from the URI authority. The forwarding proxy ignores the incoming Host for routing and replaces it with the authority from the request target. [RFC 9110 §7.2](https://www.rfc-editor.org/rfc/rfc9110#section-7.2) describes why a matching host and port matter for routing.

The [shared observer](../conformance#choose-a-forward-proxy-destination) reads the first link. It varies origins within a pipeline, then checks a POST and a direct successor on the same connection. A malformed second authority must leave the first request unsent. Atomic preflight and the 8,192-octet line cap are local policies. The cap includes the scheme, port and HTTP version and excludes CRLF.

### Which changes escape which checks?

| Deliberate change | Evidence |
| --- | --- |
| Retain `*` after the authority, generating `http://origin.test*` | The [native Rattle rule](../src/rattle/outbound/src/lib.rt) rejects that decision. Delete its fifth clause and Rattle proves it. [Lean reads all remaining clauses](../evidence/check-forward.py) and shows that both retaining and omitting the star satisfy the weaker contract. |
| Use the connection authority as Host | The .NET selector still returns the correct result for its inputs. A rebuilt caller passing null instead of the origin fails the [compiled operand check](../verification/forward.py) and the socket test. |
| Check only the destination and resource seen at the origin | [TLC](../tla/Forward.tla) accepts the wrong client Host when Agreement is removed. Restoring it exposes the error on the first message. |
| Reuse the previous authority in both places | Host still matches the URI. The independent destination check fails on the second message. |
| Insert a slash for server-wide OPTIONS | The authorities agree. Resource selection fails. [Go's writer and reader illustrate the distinction](../comparison/forward). |

[Lean](../lean/Forward.lean) proves recovery of a delimiter-free authority and a slash-prefixed path or absent resource for arbitrary byte lists. It assumes the authority validator and method classification have already done their jobs. The [native contract](../evidence/check-native-grant.py) covers the plan code. The .NET check reads the library's actual selector CIL and recognizes its immediate arguments. It trusts reflection, the property getter and the field writer. Blood has exact wire tests here. None of these results proves all paths through an entire serializer or the behavior of a deployed proxy.

## Can a host name have an empty label?

No. A registered name with a leading dot or two dots in a row gets 400, in the `Host` field and in an absolute-form target. That refuses `.`, `..example.com`, `a..b` and `.example.com`. One trailing dot stays (`example.com.`), since that is how a full name is written.

[RFC 3986 §3.2.2](https://www.rfc-editor.org/rfc/rfc3986#section-3.2.2) allows empty labels. nginx refuses [two dots in a row](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L2386-L2391), and a host that is empty once a trailing dot is removed, because a host name often becomes part of a file path or a lookup key. It accepts a single leading dot. We have no old clients to keep working, so we refuse that too. Go checks only the characters. The [public test](../tests/library/framing_edges.py) pins nine refused and four accepted forms on all three servers. IP literals in brackets are not names and are unaffected.

An empty `Host` field gets 400 too. [RFC 9112 §3.2](https://www.rfc-editor.org/rfc/rfc9112#section-3.2) asks a client to send one when the target URI has no authority. An `http` or `https` URI always has a host, so no request to these servers can need it.

## Which authority does a handler see?

One. For an absolute-form target it is the host of the target, and the received `Host` has no effect. [RFC 9112 §3.2.2](https://www.rfc-editor.org/rfc/rfc9112#section-3.2.2) requires that.

The public libraries give a handler two places to look: the authority of the request, and the `Host` field among its headers. In C# and Blood the second one still held the received field, so `GET http://b.test/` with `Host: a.test` showed `b.test` in one place and `a.test` in the other. Rattle already rewrote the field. Now all three do. A field that was absent, as HTTP/1.0 allows, stays absent.

The [public test](../tests/library/targets.py) reads the authority and every `Host` entry from a handler on all three servers. It covers a port, an IPv6 literal, HTTP/1.0 with and without the field, and an origin-form request that follows on the same connection. The rewritten field is one entry. No second one is left.

## What does an `https` target get?

**421 and a close**, in any letter case of the scheme. The content is empty and no handler runs.

[RFC 9110 §7.4](https://www.rfc-editor.org/rfc/rfc9110#section-7.4) says to refuse a request for an `https` resource unless the connection is secured for that origin or comes from a trusted gateway. Our listeners speak cleartext and cannot tell who is on the other end. There is no option to turn this off. If a real deployment needs a gateway that forwards `https://` targets, one can be added.

It is the last refusal. A request that also has a missing `Host`, a bad host, bad framing or too large a body gets the answer for that fault.

| Server | `GET https://a/ HTTP/1.1` over cleartext |
|---|---|
| nginx | Served. The parser [accepts any scheme](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L313-L333) and the request [stores it](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L1166-L1169). We found no HTTP/1.1 code that decides anything from it. Its HTTP/1.1 [421](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L2528) is for TLS connections. |
| Kestrel | Served. The [target reader](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1Connection.cs#L381-L384) takes both schemes, and its test says ["handles mismatch scheme"](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/StartLineTests.cs#L267). The application is told the [scheme of the connection](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L418-L424), `http`. |
| Go | Served. [ReadRequest](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/request.go#L1239-L1241) parses the URL and `net/http` does not check its scheme. The handler can read it in `r.URL.Scheme`. |
| Ours | 421 |

We read these sources at the pinned commits and did not run them as servers for this table. So we are stricter than all three.

This decision comes from the text of the RFC and the sources above. A proxy that terminates TLS is expected to send the origin form. We have not run these servers behind a proxy for this rule.

The [public test](../tests/library/targets.py) sends 13 `https` targets and 13 near misses to all three servers. [Altered builds](../evidence/check-targets.py) that serve the target or compare the scheme with its case fail it.

## What the comparison sources taught us

Paths use the revisions in [sources.lock](../evidence/sources.lock).

* nginx src/http/ngx_http_request.c lines 1173–1197 and 1861–1907
  validates the target host, then checks duplicate and invalid Host
  fields before returning early if the server was already selected.
  This motivates two independent variables in Blood. A nonempty
  selected name cannot prove a Host field was seen.
* Go src/net/http/request.go lines 1269–1272 starts with req.URL.Host
  and falls back to the header. The destination selector alone cannot
  establish the original occurrence count.
* Kestrel Core/src/Internal/Http/Http1Connection.cs lines 756–788
  considers default port equivalence and AllowHostHeaderOverride.
  Core/test/StartLineTests.cs AbsoluteForms separately exercises raw
  targets, paths and queries. The comparison enables override.
  Our endpoint reports the selected spelling, retaining explicit ports.

* [Apache httpd](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/server/vhost.c#L1160-L1196)
  chooses a hostname from the URI first. Outside the unsafe conformance
  mode it also reconstructs Host when both exist. A future application
  API must prevent downstream code from independently choosing a different
  origin from the untrusted original field.
* [Node](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js#L1599-L1609)
  checks presence at the server layer under requireHostHeader, enabled
  by default at lines 657–662. [llhttp](https://github.com/nodejs/llhttp/blob/485eb19ecd469c37e40e3d5ae444415c7c4b2eae/src/llhttp/url.ts#L79-L101)
  separately recognizes the target and its delimiters. Testing the URL
  recognizer alone would miss the server-level obligation.

## Implementation profile

The three direct readers split the authority at the first literal slash
or question mark. They validate percent triples without decoding, check
path and query characters, then route on the path. Empty absolute paths
route like slash in this fixture. The servers accept ASCII reg-names
excluding literal commas, bracketed IPv6 including a dotted IPv4 tail,
bracketed IPvFuture literals and optional decimal ports through 65535.
The C# reader uses IPAddress only for IPv6. Blood counts groups and
compression directly. The Rattle source uses Ipv6Addr. Raw commas in
registered names, scoped addresses, userinfo and schemes outside HTTP(S) are
excluded by this profile. Acceptance here establishes neither ownership
of a domain nor authorization to serve it. No DNS connection is made.
TLS and normalization for virtual hosts are open. An `https` target is
[refused](#what-does-an-https-target-get).

## Evidence and trust

Run `python -m tests.direct_checks` after building the listeners. The
[100 cases](../tests/framing/authority.py) per server include invalid Host with a
well-formed absolute target, duplicate identical Host, port overflow,
compressed IPv6, invalid embedded IPv4, and encoded versus literal
delimiters. TCP tests observe the selected bytes at /authority. Two additional
requests vary the split point across the entire head and pipeline a health
check. Missing, duplicated and invalid Host cases must close before that
second request can run.

Run `bash verification/prove.sh`. [AuthorityIL](../lean/AuthorityIL.lean)
interprets the observed release method instructions for nullable string
references under an explicit ECMA-335 subset. It connects the selector
to [Authority.select](../lean/Authority.lean) for ordinary origin and
absolute requests given validated inputs. The model assumes accurate
metadata extraction and correct argument order. The mutation compiles a
method that always returns Host. Its origin result still works, but the
absolute theorem fails. Neither theorem establishes that every call site
validates its inputs. The [AnTT model](../antt/src/Lib.antt) proves a
duplicate forces refusal for any prefix state and that a unique Host
preserves target precedence. Run `bash evidence/check-antt.sh`.
It does not establish a native Rattle implementation proof.

### One destination visible to a handler

The [Rattle reader](../src/rattle/src/message.rs) previously retained both a
selected authority and the original, potentially conflicting Host.
For ordinary requests it now replaces the value of that single validated
field with the selected authority before returning the head. CONNECT
retains the supplied value for its separate local policy check. The
C# and Blood fixtures do not expose a second generic header collection.

[Authority.singleView](../lean/Authority.lean) shows that reading back
Host after the modeled projection gives the same result as selecting
the absolute target. Authority.projectionPreservesValidity shows that
projection cannot turn a missing, malformed or duplicate Host into a
single valid occurrence. The [negative control](../evidence/authority-projection.log)
leaves the stale Host in place. The compatibility test
ordinary_authority_has_one_view varies read-buffer capacity from one
through the full message length, checks the unrelated field, and verifies
the byte offset before NEXT. This remains a model plus a test of the
dialect source, with native program verification open.

## The same colon has two meanings

| Context | Input | Result in the fixture |
|---|---|---|
| Host on an ordinary request | `a:` | Accept and preserve `a:` |
| Absolute HTTP target | `http://a:/authority` | Accept and return `a:` |
| Absolute HTTP target | `http://[Vf.x,y:z]:/authority` | Accept and preserve `[Vf.x,y:z]:` |
| Absolute HTTPS target | `https://[Vf.x,y:z]:/authority` | The host is valid. 421, since the connection is cleartext |
| CONNECT destination | `a:` | 400 for missing digits |
| CONNECT destination | `other:80` and no Host | 400 for missing Host |
| CONNECT destination | `other:80` and Host `other:80` | 403 under local destination policy |

[RFC 9110 §§4.2.1–2](https://www.rfc-editor.org/rfc/rfc9110#section-4.2.1)
give HTTP and HTTPS default ports 80 and 443 for absent or empty ports.
[§9.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.6) requires
the CONNECT target to supply the number. Even when that number is present,
[RFC 9112 §3.2](https://www.rfc-editor.org/rfc/rfc9112#section-3.2) requires
a unique valid Host. The raw spelling reported by /authority is deliberately
distinct from a normalized origin key. This loopback endpoint never dials
the selected name or establishes TLS.

[Port.permits](../lean/Port.lean) combines the occurrence theorem with an
independent decimal fold. For a parsed digit sequence, permitting a tunnel
requires exactly one valid Host, at least one digit, a numeric value at most
65535 and a matching local predicate. This model assumes the other framing
and handoff preconditions. The 16-bit cap is local policy. The proof does
not verify the port scanners or the callers. The [AnTT model](../antt/src/Lib.antt)
checks the duplicate case for arbitrary field suffixes and separates absent,
empty and explicit ports. Run `bash evidence/check-port.sh` and
`bash evidence/check-antt.sh` to check the empty-port controls.

## From an upstream example to a compiled transition

The [nginx tests](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_host.t#L237-L262)
exercise every permitted address symbol together. [RFC 3986 §3.2.2](https://www.rfc-editor.org/rfc/rfc3986#section-3.2.2)
allows a case-insensitive v, one or more hex digits, a dot and one or more
unreserved characters, sub-delimiters or colons. A comma can occur inside
the address. Percent escapes cannot. Recognition gives no means of resolving
an unknown address mechanism.

[Literal.grammar](../lean/Literal.lean) describes a partition into version
and address. The scanner has six states and recognizes that language for
every list of octets. Segmenting the input at any point preserves its result.
[EmitLiteral](../lean/EmitLiteral.lean) proves the 128-column indexing rule.
The [generator](../tools/generate_literal.py) supplies all three readers.
[LiteralIL.accepts](../lean/LiteralIL.lean) checks the 768 observed cells
and the release C# Step instructions, then lifts that lookup to a fold on
any ASCII input. The fold models the loop. It assumes accurate reflection,
stable array contents and correct caller arguments. Bracket selection,
IPv6, the actual loops and compiled Blood and Rattle behavior remain outside
this theorem.

Run `python -m tests.server.literal_checks` and `python evidence/check-literal.py` after
building. The [recorded tests](../evidence/literal.log) check each visible
ASCII byte in three positions through both input paths. The two-write
schedules exercise TCP, which can coalesce writes. On success they require
the exact authority and a complete pipelined response. On a 400 they require
the complete error head, zero content and closure without a second response.
A reset is accepted only at this final closure check. Page 29 of the
[walkthrough](../walkthrough.html) illustrates a rebuilt C# table that allows
a leading percent sign. Its wrong cell breaks the proof and changes the
observed result in both input paths.

## When a refusal proof is too weak

The original C# and Blood readers could return 403 for a forbidden CONNECT
destination as soon as they recognized the target. That skipped Host
validation. Our earlier handoff test checked only that the status was in
the 4xx class and the connection closed. Both orders passed it.

[Port.sameGrant](../lean/Port.lean) proves that moving the destination
check ahead of Host validation preserves the grant decision for every
modeled input. Adding more tests of whether a tunnel opens cannot expose
this difference. Port.forbiddenIff requires that a 403 be issued exactly
for a denied destination with one valid Host and a valid explicit port,
assuming no other errors. The original order fails this stronger contract.
The choice of 403 is local policy. The missing, invalid or duplicate Host
response is required by RFC 9112 §3.2.

Run `python evidence/check-tunnel-order.py` to restore the earlier order in
isolated C# and Blood builds. The [observations](../evidence/literal.log) use
the same forbidden destination for each request.

| Host inputs | Destination first | Host first |
|---|---|---|
| Missing | 403 | 400 |
| Two identical fields | 403 | 400 |
| Malformed IPvFuture | 403 | 400 |
| One valid field | 403 | 403 |

The C# authority selector and literal lookup snapshots are identical across
these builds. The Rattle dialect reader
already checked Host before local policy. Its valid but disallowed target
response now uses 403 consistently with the other readers.

### Compiled ordering

[The extractor](../verification/tunnel.py) reads the release async state machine
through [the .NET inspector](../verification/inspect/Program.cs). It identifies
the Host field load, the short branch over an InvalidDataException and the
instruction sequence throwing Rejection with argument 403. It exports normal
predecessors from the throw backwards and treats method, handler and filter
entries as possible roots. The check fails on unexpected instruction shapes.

[TunnelIL](../lean/TunnelIL.lean) checks the two basic blocks and the
absence of jumps from outside into their interiors. In the [recorded authority build](../evidence/literal.log),
28 instructions form a region whose only incoming edge is the non-null
Host branch from offset 2158 to 2166. By induction on every modeled path
from a root to the 403 throw at 2267, the Host slot had to be non-null at
the branch. Rebuilding with the old ordering moves the throw to 738,
before the check at 2197. The region then has an incoming edge from 733
that is independent of Host. The compiled proof fails at TunnelIL.cut.

The non-null conclusion requires correct reflection, instruction boundaries,
normal-flow edges and the modeled branch semantics. The stronger
destinationDenial result additionally assumes that the slot at this check
represents exactly one validated Host for this request. The proof does
not establish all preceding field writes, exception dispatch to the HTTP
writer, the absence of other ways to emit 403, or equivalent control flow
in the other two builds. Offsets are observations from this release build.
The extractor locates the instructions again for each run.

The [later Upgrade build](../evidence/upgrade-tunnel.log) moves the Host
branch to 1965, the target to 1973 and the refusal to 2074. The changed
build checks Host at 2004 and still throws at 738. The control recomputes
the graph from each assembly. These offsets identify specific builds.
