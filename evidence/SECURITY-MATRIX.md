# Are we more secure than nginx, Kestrel, Go and Node?

**Not shown.** On the same questions we are stricter in parsing and bound more by default. We are behind on real traffic, TLS and slow streams. On our tests for published CVEs the other four hold up too. They accept more ambiguous input, mostly where the RFC allows it.

This page puts results that are already in the repository side by side ([#298](https://github.com/davidfowl/wirelab/issues/298)). Only [the CVE tests](../comparison/cve) were run for it. Each row names its source and revision. "Not measured" means just that, and not that a server fails.

## Servers

| Question | C# | Blood | Rattle | nginx | Kestrel | Go | Node | Verdict |
|---|---|---|---|---|---|---|---|---|
| [Published CVEs](#published-cves): 24 records | 0 failed | 0 failed | 0 failed | 11 tried | 11 tried | 11 tried | 11 tried | **Same.** No server served a request that was not there |
| [The same 130 requests](../comparison/cve): answered as we expect | 130 | 130 | 130 | 75 | 75 | 53 | 103 | **Stricter**, on a test we wrote. Not shown to be safer |
| [Our conformance kit](#our-conformance-kit): findings against an RFC or progress | 0 | 0 | 0 | 2 | 3 | 2 | 6 | **Ahead**, on a kit we wrote |
| [Time for a request head](#default-limits), default | 10 s | 10 s | 10 s | 60 s | 30 s | none | 60 s | **Ahead** |
| [Time for a request body](#default-limits), default | 30 s + 1 s per 64 KiB | same | same | 60 s between reads, no total | 240 bytes/s after 5 s | none | 300 s for the request | **Ahead** of nginx and Go. Another choice than Kestrel and Node |
| [Connections at once](#default-limits), default | 128 | 512 | 512 | 512 per worker | no limit | no limit | no limit | **Same** as nginx |
| [16 clients, 8 places](#a-full-server): clients never served | 0 | 0 | 0 | 0 | 8 | 8 | not measured | **Same** as nginx, which is faster and breaks more reused connections |
| [Slow streams](#slow-clients) hold a thread | no | yes | yes | no | no | no | no | Blood and Rattle **behind** |
| [Proved rules](#proofs) | parts | parts | parts | none that we know | none that we know | none that we know | none that we know | **Ahead**. [One rule](HEAD-PATHS.md) behind two CVEs is proved from the wire to the handler, in C# only |
| [Deliberate faults caught](#deliberate-faults) | 87% in three files | by hand only | by hand only | not measured | not measured | not measured | not measured | **Open** |
| TLS and HTTP/2 | none | none | none | yes | yes | yes | yes | **Behind.** TLS is [out of scope for now](../docs/ARCHITECTURE.md#how-does-this-compare-with-the-servers-we-study) |
| Real traffic | none | none | none | decades | years | years | years | **Behind**, and no test replaces it |

## Clients

| Question | Ours | Others | Verdict |
|---|---|---|---|
| Published CVEs with a client rule | [All pass](CVE-MATRIX.md) in the three clients | not measured | **Open** |
| An idle connection that receives bytes or ends | Seen before the next request | [Go and nginx](../docs/ARCHITECTURE.md#how-does-this-compare-with-the-servers-we-study) close it at once | **Behind** while idle, same when sending. Our two async pools [close it at once](../spec/CLIENT-POOL.md) too |
| A long reply that never arrives | A length alone claims [at most 32 KiB](../bench/clients#which-system-calls-does-a-request-need) | not measured | **Open** |

## What each row means

### Published CVEs

[Our matrix](CVE-MATRIX.md) at [fb485e88](https://github.com/davidfowl/wirelab/commit/fb485e889c422653cdace47478373ab2ddef9046) has 72 cells. 48 passed with a public library test, 6 only in the test fixture, and 18 do not apply. A pass shows that a related rule held. It does not reproduce the original bug.

The list was chosen by hand. Several records are about the servers in this table, and those projects have published fixes. So this row is no lead.

[We sent the 130 requests](../comparison/cve) for 11 of the records to nginx 1.31.12, Kestrel 11.0.1, Go 1.27.5 and Node 22.24.0. All four held up. They accepted 17 to 35 requests that we refuse, and still answered the next one correctly. Every difference has a public explanation. One departs from the RFC: after a request with both a length and `chunked`, Go 1.27.5 keeps the connection open. Later Go source closes it.

### Our conformance kit

From the [recorded comparison](../comparison/kit) of 25 December 2026: nginx 1.31.12, Kestrel 11.0.1, Go 1.27.5 and Node 22.24.0. We count kinds of behavior that [our review](../comparison/kit/differences.json) calls a finding. The number of schedules says little, because one behavior can cause many.

| Server | Findings |
|---|---|
| nginx | A request line with no version is served as HTTP/0.9. HTTP/1.11 is served. |
| Kestrel | HTTP/1.2 gets 505. Lowercase `http/1.1` gets 505 and not 400. A write can report success during a forced stop. |
| Go | An early reply that says close waits for the upload. A last byte waits for the trailers. |
| Node | Six, among them a short reply that leaves the connection in use, and a stop that cuts a reply. A later source fixes that one. |

**This row favors us.** We wrote the kit and built our servers to pass it, which [verify.sh](../verify.sh) checks. Several findings are choices about a status or a delay and no security problem. nginx, Kestrel and Node also accept extra spaces in a request line. The RFC allows that and warns about it.

### Default limits

Read from the pinned sources, [with links](../spec/CONNECTIONS.md#what-do-production-servers-bound-by-default). These are defaults, and each of these servers can be set up more strictly. A shorter time is no gain if a real client needs longer. nginx has no total for a body, so a steady trickle can hold a connection. Its other limits still apply.

### A full server

From [48 trials](../tests/server/admission/handover/comparison) at [31166ce9](https://github.com/davidfowl/wirelab/commit/31166ce9). Eight places and 16 clients, with Go and Kestrel capped by the test. nginx gave its longest first wait in 51 ms, ours in 550 to 582. 57 of 74 reuses got no bytes from nginx, 0 from ours.

**At their defaults, with 256 clients,** all three now [answer everyone](../tests/server/admission/handover/comparison#what-changes-at-the-defaults), at [9eb7f91d](https://github.com/davidfowl/wirelab/commit/9eb7f91d). Blood used to leave 115 and 116 without a reply. The longest wait for a first reply is 2.8 s in C#, 1.1 s in Blood and 0.08 s in Rattle.

### Slow clients

Quiet connections, slow requests and slow readers hold no thread in Blood and Rattle. A handler that streams an upload or a reply still holds one of eight ([#291](https://github.com/davidfowl/wirelab/issues/291)).

### Proofs

The framing and reuse decisions come from one proved table in all three. No server we read has that. We did not search for proofs elsewhere. [Which CVE has which property](CVE-TESTS.md), and [#7](https://github.com/davidfowl/wirelab/issues/7) for the missing link to the shipped readers.

**One rule goes all the way.** [No C# handler runs](HEAD-PATHS.md) after a head with a bare CR or a bare LF, the mistake in CVE-2022-35256 and CVE-2023-30589. It covers compiled .NET IL and lists what it assumes.

### Deliberate faults

[599 of 685](MUTATION.md) faults that compiled were caught in `Server.cs`, `HttpRequestBody.cs` and `Application.cs`. Every survivor has a reason, and one lacks a test. The revisions are 817c5c1 and 5884d05, so later lines were not tried. In Blood and Rattle we only remove named rules by hand.

## Where we do not lead

| Gap | What happens next |
|---|---|
| The other 13 CVE records on other servers | Not planned. Those tests need our own limits, clients or proxies |
| Slow streams in Blood and Rattle | [#291](https://github.com/davidfowl/wirelab/issues/291) |
| A count of caught faults for Blood and Rattle | Not planned. We have no tool that makes faults in these languages, so we [remove named rules by hand](MUTATION.md) |
| Clients beside other clients | Not planned here. This page compares servers |
| The same proof for the other CVE records, and for Blood and Rattle | [#7](https://github.com/davidfowl/wirelab/issues/7) |
| Sustained load | [#9](https://github.com/davidfowl/wirelab/issues/9) |
| An idle client connection that ends | Done in the async pools. In the others it closes at its next use or when it expires, and nothing is planned |
| TLS | Never here for now. A proxy in front ends it |
| Real traffic | Only use brings it. [The release decision](../docs/READINESS.md) is still no |
