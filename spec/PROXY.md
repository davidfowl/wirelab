# What may a proxy pass on?

A server can use our client to forward a request to another server. Its users do not trust each other, and they share its connections. These are the rules for that code. **C#, Blood and Rattle have a first version.** [The epic](https://github.com/davidfowl/wirelab/issues/412) has the order of work.

```csharp
await using var pool = new ClientPool("app.internal:8080", ClientConnect.To("app.internal", 8080));
var proxy = new Proxy(pool, new() { Name = "edge-7", Own = ["X-User"] });
await HttpServer.ListenAsync(new() { ContinueOnRead = true }, (request, body, stop) =>
    proxy.ForwardAsync(request, body, [new("X-User", Verify(request))], stop), stopping);
```

```rust
let pool = Arc::new(ClientPool::new("app.internal:8080", ClientPoolOptions::default(), || TcpStream::connect("app.internal:8080"))?);
let mut options = ProxyOptions::new("edge-7");
options.own = vec!["X-User".to_owned()];
let proxy = Proxy::new(pool, options)?;
let server = Server::bind("127.0.0.1:8080", ServerOptions { continue_on_read: true, ..ServerOptions::default() })?;
server.serve_streaming(|request, body| proxy.forward(&request, body, vec![("X-User".to_owned(), verify(&request))]))
```

```blood
struct Edge {}

impl wire.Handler for Edge {
    fn handle(_app: Edge, _req: wire.Request, mut _res: wire.Response) {}
    fn forward(_app: Edge, req: wire.Request, mut fields: Vec<wire.Field>) -> bool {
        let user = wire.Field { name: std.bytes.Bytes.new(), value: std.bytes.Bytes.new() }
        user.name.push_str("X-User")
        user.value.push_bytes(verify(req))
        fields.push(move user)
        true
    }
}

let origin = wire.ClientConnect.new("app.internal", 8080, wire.ClientConnectOptions {})?
let pool = std.sync.Shared.new(wire.ClientPool.connecting(move origin, "app.internal:8080", wire.ClientPoolOptions {})?)
wire.listen_forwarding(pool, wire.ProxyOptions { name: "edge-7", own: ["X-User"] }, options, Edge {}, control, grace_ms)?
```

In Blood a handler only decides, because it has no access to the network. The listener does the work and never holds a body in memory as a whole. A pool that connects by name also needs a task that runs `ClientPool.lookups`.

`Own` (`own` in Blood and Rattle) names the fields that only this proxy may write. They are removed from every request, also when the caller adds none, so a client cannot send `X-User` when nobody is signed in. The caller knows no client address yet, because the server does not give it to a handler. See [what is missing](#what-do-our-versions-not-do).

## The six rules

1. **Build, never copy.** A forwarded message is written from the parsed parts of the one that came in. Its framing comes from the body as we read it, not from a field.
2. **Refuse what is unclear.** A request that two readers could split differently gets 400 and a close. Such a reply gets 502, and its connection is closed.
3. **The caller names the destination.** Nothing in a request can choose it.
4. **Our fields go in last.** We first drop what the client named, then write ours. No client can remove or replace them.
5. **Send once.** We never repeat a request. The caller may, when [the client says that nothing was sent](CLIENT-POOL.md#is-it-safe-to-send-again).
6. **Everything has a limit.** Time, memory, interim replies and waiting requests.

The proxy is a gateway, also called a reverse proxy: to its clients it is the server. It is not a forward proxy, which connects to whatever its clients name.

## What happens to a request?

| Part | Decision |
|---|---|
| Method | Passed on as received, with its case. CONNECT and TRACE go nowhere. TRACE gets 405. Our server answers CONNECT with 501 by itself. |
| Target | Path and query are passed on byte for byte. We never decode, clean up or join them. An absolute target loses its scheme and authority. |
| Target with a `.` or `..` segment, also written `%2e` | 400. Two servers may resolve it differently, and a decision made on the path would then cover another resource. The caller can allow it. |
| `OPTIONS http://host` without a path | Sent as `OPTIONS *`. |
| `Host` | Written by us: the authority of the destination, or one that the caller gives. |
| Version | Always HTTP/1.1. |
| Body | Read by our server under its rules, then framed again: with a length if we know it, else in chunks. |
| `Connection` | Each field that it names is removed. Then it goes too. A malformed one gets 400. |
| `Keep-Alive`, `Proxy-Connection`, `TE`, `Trailer`, `Transfer-Encoding`, `Upgrade`, `HTTP2-Settings` | Removed, whether named or not. |
| `Proxy-Authorization`, `Proxy-Authenticate` | Removed. A login for us is no business of the origin. |
| `Forwarded`, `X-Forwarded-*`, `X-Real-IP` | Removed, whoever sent them. The caller gives the client's address and we write new ones. To keep earlier values, the caller has to name the proxies it trusts. |
| The same names with `_` for `-` | Removed too. Some applications cannot tell the two apart. |
| `Via` | `1.1` and a name that the caller chooses, added to what is there. No host name or port of ours. |
| Our own name already in `Via` | 508. The request has come around. This is checked before the fields are removed. |
| `Max-Forwards` on OPTIONS | 0: we answer. Otherwise one less, and never above the caller's limit. On other methods it is passed on. |
| Any other field | Passed on with its value, repeats and order. |
| Trailers | Kept apart from the head and never merged into it. The same fields are removed. Also those that frame, route or authenticate. |
| `Expect: 100-continue` | Passed on. In C# and Rattle the server needs `ContinueOnRead`, or it grants the body before the handler runs. Blood asks the handler first. We ask the client for its body when the origin sends 100, or when our wait for it ends. If a final reply comes first, we pass it on and never read the body. |

## What happens to a reply?

| Part | Decision |
|---|---|
| Both `Content-Length` and `Transfer-Encoding`, lengths that differ, a coding other than `chunked`, a folded line, white space before a colon | 502, and the connection is closed. |
| Fields | The same fields are removed as from a request. All others keep their value, repeats and order. |
| `Via` | Not added. A gateway may leave it out, and it tells a client how we are built. |
| Body | Never changed. Framed again as for a request. An HTTP/1.0 client gets no chunks: without a length, the end of the connection is the end of the body, and it is always closed after. |
| Reply to HEAD, and 304 | Its `Content-Length` is passed on as a statement about the content. No body follows. |
| Trailers | Passed on if the client said `TE: trailers`. Then we say it to the origin as well. Otherwise dropped. All three always drop them for now. |
| 103 and other interim replies | Passed on to an HTTP/1.1 client with the same fields removed, up to the limit of the client part, 16 by default. An HTTP/1.0 client gets none. If we asked for a 100, it is passed on by asking for the body. |
| 101 | 502. We never ask for another protocol. [Upgrade](UPGRADE-RELAY.md) comes later and only when the caller turns it on. |
| Bytes after the reply | Never passed on. The connection is closed. |

## What does a client see when it fails?

| When | Answer |
|---|---|
| No connection to the origin, or a reply that breaks the rules | 502 |
| Out of time | 504 |
| No place in the pool in time, or we are shutting down | 503 |
| After the first byte of the reply went out | The connection is broken, so that a short reply cannot look whole. |

The answer has no detail. The reason goes to the caller, who can log it.

## What if one side leaves or is slow?

**The client leaves.** While a proxy waits for the origin it looks for its client once a second. If the client is gone, the exchange ends: the origin's connection closes, its place comes back and nobody is told, because the origin did nothing wrong. A request that waited a second or more for its place is not sent if its client has left. A quick exchange pays nothing for this.

A client that only stops sending counts as gone. HTTP allows it to wait for the reply, but [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_upstream.c#L1372) and [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L875) decide the same, because a client that has closed looks no different. In C# on a system other than Linux, bytes that the client sent after its request can hide that it left. Then the time limits apply.

**The origin fails or is late.** See [the table above](#what-does-a-client-see-when-it-fails). The request is not sent again, so the client decides whether to repeat it. A caller who knows the origin can [allow a second try](CLIENT-POOL.md#can-the-pool-send-it-again) in the pool's options, for requests without content that may be done twice.

**One side is slow.** Then the other waits, and no more is read than fits the buffers. With 12 MiB offered and nobody reading, the process held at most this much more for each of four exchanges, in three runs. Socket buffers in the kernel come on top.

| | Reply | Upload |
|---|---|---|
| C# | 98 KiB | 104 KiB |
| Blood | 13 KiB | 56 KiB |
| Rattle | 2 KiB | 8 KiB |

A client that stops reading altogether is given up when the exchange or its write runs out of time. Then [the connection is reset](TEARDOWN.md#what-if-we-give-up-on-a-reply), so nothing stays in the kernel for it.

**One origin is slow for everybody.** Give each origin a pool of its own. Its `MaxConnections` is all that this origin can take from the server. With a wait of zero a full pool answers 503 at once, so requests for other origins go on. In Blood and Rattle, have more workers than all pools have places.

**The proxy reaches itself.** Its own name in `Via` gets 508. A loop costs one extra request.

[proxy_leaves.vigil](vigil/proxy_leaves.vigil) says who holds the place and when it comes back.

## What if both sides write at once?

The upload may send a 100 while the reply brings a 103. Each message goes out whole before the next begins, and no 100 follows the final head. An interim reply that could not be written in time may have been cut short, so the connection ends there, without a status. [proxy_writes.vigil](vigil/proxy_writes.vigil) states this and what goes wrong without it.

## What if the origin answers before the request has ended?

**An error** goes to the client at once, and the rest of the request is not read.

**A success with content** goes out beside the rest of the request. In C# and Rattle the upload first gives the request's content back to the server, which lends it out again once the reply has begun. A client that is slow to send does not delay this, except in the middle of a chunk's size line. A client that says HTTP/1.0 gets it too.

- If either side fails, both connections close. The client never sees a reply that looks whole.
- The connection to the origin serves nobody else before both directions have ended, also if the reply was whole long before.
- Both directions then share [one time limit](DUPLEX-RESPONSE.md), 30 seconds unless you change it. An upload no longer earns time by sending more. Blood has [one limit for the exchange](#what-do-our-versions-not-do) anyway.

**A success without content** goes out when the request has ended.

[proxy_early.vigil](vigil/proxy_early.vigil) states this and what goes wrong without it.

**A client may announce content and send none.** With `Expect: 100-continue` and chunks, a proxy learns that only from the last chunk. It passes the empty content on.

## When may a connection serve someone else?

Only when all of the request was sent, all of the reply was read, nothing came after it, and neither side asked to close. After a timeout, a cancelled request or any error it is closed. This is [what our pools do](CLIENT-POOL.md) today, and it matters more here: a late reply would go to another person.

## Which published mistakes do these rules prevent?

Each text is from the official record. The entries are about other products. None says anything about a version that has the fix.

| Advisory | What went wrong | Prevented by |
|---|---|---|
| [CVE-2022-31813](https://www.cve.org/CVERecord?id=CVE-2022-31813) Apache, [CVE-2024-45410](https://www.cve.org/CVERecord?id=CVE-2024-45410) Traefik, [CVE-2021-33197](https://www.cve.org/CVERecord?id=CVE-2021-33197) Go | A client could make the proxy drop fields that the proxy adds or relies on. | Rule 4 |
| [CVE-2022-32148](https://www.cve.org/CVERecord?id=CVE-2022-32148) Go | A caller asked for no client address and it was sent. | The address is written only when the caller gives one. |
| [CVE-2021-40438](https://www.cve.org/CVERecord?id=CVE-2021-40438), [CVE-2011-3368](https://www.cve.org/CVERecord?id=CVE-2011-3368) Apache | A crafted target chose the server. | Rule 3 |
| [CVE-2023-25690](https://www.cve.org/CVERecord?id=CVE-2023-25690), [CVE-2024-38473](https://www.cve.org/CVERecord?id=CVE-2024-38473) Apache | Parts of a target were decoded or put into a new one, and the origin read another request. | The target is passed on byte for byte. |
| [CVE-2022-2880](https://www.cve.org/CVERecord?id=CVE-2022-2880) Go | The proxy could not parse a parameter and passed it on, so the origin saw one that the proxy had not. | Partly. We do not parse queries. A caller who decides on one has to refuse what it cannot parse. |
| [CVE-2023-29406](https://www.cve.org/CVERecord?id=CVE-2023-29406) Go | A Host value could add fields or a request. | Rule 1. Host is never the client's, and our clients refuse such a value. |
| [CVE-2021-33193](https://www.cve.org/CVERecord?id=CVE-2021-33193) Apache | A crafted HTTP/2 method was passed on and split the request. | Rule 1. The method has to be a token. |
| [CVE-2023-40225](https://www.cve.org/CVERecord?id=CVE-2023-40225), [CVE-2019-18277](https://www.cve.org/CVERecord?id=CVE-2019-18277), [CVE-2021-40346](https://www.cve.org/CVERecord?id=CVE-2021-40346) HAProxy | An empty length, an unknown coding or an overlong name led to a different framing at the origin. | Rules 1 and 2 |
| [CVE-2023-25725](https://www.cve.org/CVERecord?id=CVE-2023-25725) HAProxy | An empty field name made later fields disappear. | Rule 2 |
| [CVE-2022-22720](https://www.cve.org/CVERecord?id=CVE-2022-22720) Apache | A connection stayed open after an error while a body was being discarded. | After an error it is closed. |
| [CVE-2010-2068](https://www.cve.org/CVERecord?id=CVE-2010-2068), [CVE-2010-2791](https://www.cve.org/CVERecord?id=CVE-2010-2791) Apache | After a timeout the connection was used again, and a reply went to the wrong client. | A connection is shared only when it is clean. |
| [CVE-2022-37436](https://www.cve.org/CVERecord?id=CVE-2022-37436), [CVE-2024-24795](https://www.cve.org/CVERecord?id=CVE-2024-24795), [CVE-2024-42516](https://www.cve.org/CVERecord?id=CVE-2024-42516) Apache | A bad reply was cut short in its head or split in two. | Rules 1 and 2, for replies too |
| [CVE-2008-2364](https://www.cve.org/CVERecord?id=CVE-2008-2364) Apache | Endless interim replies filled memory. | Rule 6 |
| [CVE-2009-1890](https://www.cve.org/CVERecord?id=CVE-2009-1890) Apache | A body longer than its length kept the proxy busy. | Rule 1. Our server reads exactly the length. |
| [CVE-2019-10092](https://www.cve.org/CVERecord?id=CVE-2019-10092) Apache | An error page repeated part of the request. | Our errors have no detail. |
| [CVE-2021-36221](https://www.cve.org/CVERecord?id=CVE-2021-36221) Go | An aborted request could crash the process. | A test aborts 20 uploads while the reply arrives, and the proxy goes on. |

Those about HTTP/2, TLS, caches and redirects are left out. We have none of these.

## How do other proxies decide?

From their source at our [pinned revisions](../comparison/README.md#production-server-sources). We read it and did not run it for this table. All can be configured otherwise.

| | nginx | Go `ReverseProxy` | Apache | Caddy | Ours |
|---|---|---|---|---|---|
| Fields for one connection | [A fixed list](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_proxy_module.c#L761-L772) that the configuration can extend | [Named ones and a list](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/httputil/reverseproxy.go#L388-L399) | [Named ones and a list](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/proxy/proxy_util.c#L4796-L4805) | [Named ones and a list](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/reverseproxy/reverseproxy.go#L1071-L1089) | Named ones and a list |
| Forwarding fields from a client | Passed on unless configured | [Dropped with `Rewrite`](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/httputil/reverseproxy.go#L523-L530), extended with the older `Director` | [Extended](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/proxy/proxy_util.c#L4920-L4943) | [Replaced unless the client is trusted](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/reverseproxy/reverseproxy.go#L1194-L1236) | Dropped unless trusted. Also with `_` |
| `Via` | Not added | Not added | [An option](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/proxy/proxy_util.c#L4853-L4870) | [Added both ways](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/reverseproxy/reverseproxy.go#L1126-L1128) | Added to requests, and used to notice a loop |
| `Max-Forwards` | Passed on | Passed on | [Counted](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/proxy/mod_proxy.c#L1288-L1328), for every method | Passed on | Counted for OPTIONS |
| A reply with both framing fields | [Refused](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_upstream.c#L5508-L5514) | [The length is dropped](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L617) | [The length is dropped and the connection closed](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/proxy/mod_proxy_http.c#L1313-L1331) | As Go | Refused, and closed |
| Sending again after a failure | [Another server, but not POST, LOCK or PATCH once sent](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_upstream.c#L4703-L4707) | [When nothing was written or the method allows it](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L862-L871) | Not compared | [GET, or when it could not connect](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/reverseproxy/reverseproxy.go#L1640-L1662) | Never |

**We are stricter** about unclear replies than Go and Apache, about dot segments and about sending again. The last has a price: when an origin closes an idle connection just as we use it, our caller gets an error that Go and nginx hide for a GET. **We are behind** all four in features: no caching, balancing, TLS, Upgrade or HTTP/2.

## What is proved?

[lean/Proxy.lean](../lean/Proxy.lean) states the rules as functions of the parsed parts:

- A field for one connection never reaches the other.
- The origin sees our own fields as we wrote them, whatever the client sent or named. Writing first and removing after breaks this, which is the mistake of the first row above.
- Every other field keeps its value, repeats and order.
- `Max-Forwards: n` passes at most n proxies that follow the rule, in a chain or a loop.
- An HTTP/1.0 client gets no chunks, and no request ends by closing.
- A connection is shared only when both messages ended and nothing followed.

`python3 evidence/check-proxy.py` checks it, and that eight altered rules fail. **It proves the rules and no code.** It assumes that a reader supplied the right parts. [proxy.py](../tests/library/proxy.py) sends 130 cases through a build. [43 altered proxies in C#, 37 in Blood and 43 in Rattle](../evidence/check-proxy-client.py) each fail one of them. The same proxies also passed [the recorded hidden requests](../comparison/proxies/README.md#and-our-own-proxies) in front of six kinds of server. [Relay.lean](../lean/Relay.lean) covers the bytes after an accepted Upgrade.

## What do our versions not do?

All three lack the same things, except where a language is named.

- **No trailers.** Our server has to know their names before the body, so both kinds are dropped. RFC 9110 §6.5.1 allows that.
- **Its own `Date`.** The server writes one and refuses another. nginx does the same by default.
- **No bytes above ASCII in a field that we write.** Such a request gets 400 and such a reply 502. The servers above pass them on.
- **No content with GET, HEAD, DELETE or OPTIONS.** Our client refuses it, so the request gets 400.
- **At most 16 MiB** in each direction. The client's options can [raise it for replies](CLIENT-POOL.md#how-large-may-it-be). Requests stay at what our servers take.
- **No `Content-Length` on a 304.**
- **Blood and Rattle hold a thread for each request** until the reply is written, and Blood a second one while it uploads. C# holds none that only waits. Give the listener as many workers as requests that may wait for the origin at once.
- **Blood limits a whole exchange.** The `exchange_timeout_ms` of its client, 30 seconds unless you change it, covers the upload, the wait and the download together. In the others each read and write has its own limit.

## Every RFC rule for a proxy

The 43 rows of [the RFC matrix](../evidence/RFC9112.md) that bind a proxy or tunnel, in its order. "Planned" means decided here. [All three versions](#what-do-our-versions-not-do) do all of them.

| Rule | Decision |
|---|---|
| 9112 §2.3 MUST send its own version | Planned. Always 1.1. |
| 9112 §3.2.2 MUST ignore Host next to an absolute target | Our server does. It refuses a Host that is malformed. |
| 9112 §3.2.2 MUST write a new Host | Planned. For every request. |
| 9112 §3.2.4 MUST send `*` for OPTIONS without a path | Planned |
| 9112 §5.1 MUST remove white space before a colon in a reply | Planned. Refused with 502, so it is never forwarded. |
| 9112 §5.2 MUST answer 502 to a folded line, or unfold it | Planned. 502. |
| 9112 §6.3 MUST remove `Content-Length` next to `Transfer-Encoding` | Never applies. Such a message is refused. |
| 9112 §6.3 MUST close and answer 502 to a reply with bad framing | Planned |
| 9112 §9.3 MUST NOT keep a connection with an HTTP/1.0 client | Our server closes them. |
| 9112 §9.3.2 MAY pipeline to the origin | No |
| 9112 §9.3.2 MAY repeat idempotent requests, SHOULD otherwise close | Never applies. We do not pipeline. |
| 9110 §5.1 MUST forward unknown fields | Planned |
| 9110 §5.3 MUST NOT change the order of equal names | Planned. Proved for the rule. |
| 9110 §7.6 MUST implement `Connection` | Planned |
| 9110 §7.6 MUST NOT forward to itself without protection | Planned. Our name in `Via` gets 508. |
| 9110 §7.6.1 MUST remove the named fields, also from trailers | Planned. Proved for the rule. |
| 9110 §7.6.1 SHOULD remove known ones that are not named | Planned |
| 9110 §7.6.2 MUST check `Max-Forwards` | Planned for OPTIONS. TRACE is not forwarded. |
| 9110 §7.6.2 MUST answer at 0 | Planned |
| 9110 §7.6.2 MUST send the lesser of one less and our limit | Planned. Proved for the rule. |
| 9110 §7.6.3 MUST send `Via` in each message (proxy) | We are a gateway. See the next row. |
| 9110 §7.6.3 MUST send `Via` in requests, MAY in replies (gateway) | Planned for requests. Not in replies. |
| 9110 §7.6.3 MAY use a pseudonym | Yes, always |
| 9110 §7.6.3 MAY read a missing port as the default | We do not read ports in `Via`. |
| 9110 §7.6.3 MAY add a comment | No |
| 9110 §7.6.3 MAY remove comments | No. Passed on. |
| 9110 §7.6.3 SHOULD NOT reveal hosts behind a firewall | Ours is never sent. Those that the client sent are passed on. |
| 9110 §7.6.3 SHOULD replace them by pseudonyms | Ours is one. |
| 9110 §7.6.3 MAY combine entries | No |
| 9110 §7.6.3 SHOULD NOT combine those of others | We combine none. |
| 9110 §7.6.3 MUST NOT combine different protocols | We combine none. |
| 9110 §7.7 MAY add a domain to a short host name | No |
| 9110 §7.7 MUST NOT change a full host name | Never applies. The caller names the host. |
| 9110 §7.7 MUST NOT change path and query | Planned. A target we do not like is refused, not repaired. |
| 9110 §7.7 MUST NOT transform content marked `no-transform` | Planned. We transform none. |
| 9110 §7.7 MAY transform other content | No |
| 9110 §7.7 SHOULD NOT change fields about the endpoints or the content | Planned. Only the fields listed above change, for security. |
| 9110 §8.6 MUST NOT forward a wrong `Content-Length` | Planned. It is written from the body, and a body that falls short breaks the connection. |
| 9110 §9.3.6 MUST deliver what is left when a tunnel closes | Not supported. No tunnels. |
| 9110 §9.3.6 SHOULD restrict CONNECT | None is accepted. |
| 9110 §10.1.1 MUST answer an expectation or forward it | Planned. Forwarded. |
| 9110 §10.1.1 MAY send 100 itself for an HTTP/1.0 origin | Only when our wait for the origin ends. |
| 9110 §15.2 MUST forward interim replies | Planned, but not the reason phrase of a status other than 103. Past the limit the reply is refused. An HTTP/1.0 client gets none, as the RFC requires. |
