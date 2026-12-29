# How does one client serve many hosts?

A [pool](CLIENT-POOL.md) has one origin. A program that calls many hosts, or a proxy with many origins, needs a pool for each and a limit for all of them. `ClientHosts` does both, in [C#](../src/csharp/ClientHosts.cs), [Blood](../src/blood/client_hosts.blood) and [Rattle](../src/rattle/src/client_hosts.rs).

```csharp
await using var client = new ClientHosts(new() { MaxConnections = 64, Host = new() { MaxConnections = 8 } });
var reply = await client.SendAsync("api.internal:8080", new("GET", "/"));
```

```rust
let client = ClientHosts::new(64, ClientPoolOptions::default(), |host, port| {
    let to = ClientConnect::new(host, port, ClientConnectOptions::default())?;
    Ok(Box::new(move || to.open()))
})?;
let reply = client.send("api.internal:8080", &ClientRequest::new("GET", "/"))?;
```

```blood
let client = wire.ClientHosts.new(wire.ClientHostsOptions {})?
let result = client.send("api.internal:8080", wire.ClientRequest { method: "GET", target: "/" })
```

**A server that takes host names from outside must limit where it connects.** Pass the [rule for public addresses](CLIENT-CONNECT.md) in its connect options.

### Can it speak HTTPS?

Yes. In Rattle that takes [a crate of its own](../src/tls/README.md#how-does-rattle-use-it).

```csharp
await using var client = new ClientHosts(new() { Tls = new() });
var reply = await client.SendAsync("api.example", new("GET", "/"));
```

```blood
let tls = https.ClientTls.many(https.TlsOptions {})?
let .Some(names) = tls.names() else { return }
let client = wire.ClientHosts.secure(wire.ClientHostsOptions {}, move names)?
provide { https.Https(tls) } { client.send("api.example", request) }
```

```rust
let client = ClientTls::many(None)?.hosts(64, ClientPoolOptions::default(), Duration::from_secs(10),
    |host, port| ClientConnect::new(host, port, ClientConnectOptions::default()))?;
let reply = client.send("api.example", &ClientRequest::new("GET", "/"));
```

`async_hosts` makes the client that holds no thread for a request.

One client speaks HTTPS with every host or with none, and trusts one set of roots. So the scheme and the roots cannot differ between two requests that share a connection. A program that needs both makes two clients. A port that is not given is then 443.

- **The host of the request is the name that the certificate must have.** It comes from the same text as the `Host` field, so the two cannot differ.
- **A session is resumed for the same host name only.** That can be another port of that host, whose certificate had to have the same name. Sessions stay when the last connection to a host closes. The client keeps them for 256 hosts, and the one that was connected to longest ago makes room.
- **C#'s `Open` still connects, and TLS follows on its stream.** So a tunnel through a proxy works for many hosts too. Blood has no tunnels here. Neither have `hosts` and `async_hosts` in Rattle, but `ClientHosts::new` takes any transport, and `over_to` puts TLS on a tunnel.
- **In Blood a layer does the TLS, and it sees addresses only.** So the client says which host a connection is for when the attempt begins. Without that name, or without the layer, nothing is sent.

## What does it promise?

1. **A connection serves one origin.** An origin is a host and a port. Two spellings are the same one only if they differ in the case of letters, or if one leaves out the usual port, which is 80, or 443 with HTTPS. Anything else is another origin, also `a.test.` beside `a.test` and `[::1]` beside `[0::1]`. That can cost a connection. It cannot mix two hosts.
2. **A bad name sends nothing.** An authority that is not a host with an optional port is refused before a lookup.
3. **Two limits.** One host gets at most its own share, and all hosts together at most the total. Connections that open or close count. So a slow host cannot take every place, unless its share is the total.
4. **An idle connection never blocks a request.** If the total is reached and a request waits, the connection that has been idle longest closes, whoever's it is.
5. **First come, first served, after the host's own limit.** See [the next section](#who-goes-first).
6. **Nothing stays for a host that is not used.** Without a connection or a request it has no entry, also if it could not be reached. So names from outside cannot fill the memory.
7. **Everything else is as in the [pool](CLIENT-POOL.md)**: when a connection may be used again, what a failure says about the request, and what closing does. One wait limit covers both waits.

## Who goes first?

A request first waits for a place of its host. Only then does it join the one queue for the total. So a host with 1,000 requests has at most its share of them in that queue, and a request to another host waits behind those and not behind all.

When a connection comes back and the first in the queue wants another host, the connection closes and its place goes to that request. If the first wants the same host, it gets the connection. A connection that is kept is looked at once more afterwards, because a request may have begun to wait in between.

[client_hosts.vigil](vigil/client_hosts.vigil) states this, with seven mistakes that each break a promise. No build is judged against it. The tests are the link.

## How do they differ?

| | C# | Blood and Rattle, `ClientHosts` | Blood and Rattle, `AsyncClientHosts` |
|---|---|---|---|
| A waiting request holds | No thread | A thread | No thread |
| Who runs it | The .NET thread pool | The caller's thread | One loop for all hosts |
| An idle connection closes | By a timer | At the next request to any host | By a timer |
| Interim replies and trailers | `OpenAsync` | Rattle: `open`. Blood: not yet | Not yet |

`AsyncClientHosts` is the [pool without a thread for each request](CLIENT-POOL.md#how-does-a-request-wait-without-a-thread), in [Blood](../src/blood/async_pool.blood) and [Rattle](../src/rattle/src/async_pool.rs). The pool is the same loop with a single host. Streams work as they do there. **A server with many callers wants this one or C#.** Our [proxies](PROXY.md) still take one pool for each origin.

### What if a lookup hangs?

A lookup cannot be stopped, so it can outlive the request that wanted it. No client lets that hold up a host with an answer, as long as there is room for one more lookup.

- **C#** and Blood and Rattle's `ClientHosts` leave it with the requests to that host. In Blood it also holds one of the tasks in `lookups`, so run more than one.
- **Blood's `AsyncClientHosts`** takes such tasks too. A name that nobody waits for any more is not looked up, so names from outside cannot pile up behind one that hangs.
- **Rattle's `AsyncClientHosts`** starts a thread for each lookup, and at most two for each connection in the total. After that a request that needs a lookup fails at once with `Unopened`, and nothing was sent.

Go has [a limit for one host](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L214), off by default, and [a limit for all idle connections](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L202). It has none for all connections in use.

## How is it tested?

[client_hosts.py](../tests/library/client_hosts.py) plays every host and never closes first, so it sees how many connections there are and which hosts each one serves. Fourteen cases run on all five clients. Two more run on those with one loop: 200 waiting requests take no thread, and lookups that hang are limited. [Altered clients](../evidence/check-client-hosts.py), 11 to 14 for each, must each fail a case.

[client_hosts_tls.py](../tests/library/client_hosts_tls.py) runs the same cases again over TLS, for C#, also on `SslStream`, and for Blood. Four more check the name that the client sends, that a certificate for another host is refused before any request, and that a session stays with its host, with TLS 1.2 and 1.3. In Blood a fifth forgets the layer. [Nine altered builds](../evidence/check-client-tls.py) are caught.
