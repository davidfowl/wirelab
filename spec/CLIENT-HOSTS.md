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

It speaks cleartext HTTP only. When TLS comes, its settings become part of what tells two origins apart. **A server that takes host names from outside must limit where it connects.** Pass the [rule for public addresses](CLIENT-CONNECT.md) in its connect options.

## What does it promise?

1. **A connection serves one origin.** An origin is a host and a port. Two spellings are the same one only if they differ in the case of letters, or if one leaves out port 80. Anything else is another origin, also `a.test.` beside `a.test` and `[::1]` beside `[0::1]`. That can cost a connection. It cannot mix two hosts.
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

## How do the three differ?

| | C# | Blood | Rattle |
|---|---|---|---|
| A waiting request holds | No thread | A runtime thread | A thread |
| An idle connection closes | By a timer | At the next request to any host | At the next request to any host |
| Connecting | By name. `Open` replaces it | By name. Run `ClientHosts.lookups` in tasks beside it | Your function gives a connector for each host |
| A name whose lookup hangs | Holds up only its own requests | Holds one of those tasks, so run more than one | As your connector does |
| Interim replies, trailers and replies that stay open | `OpenAsync` | Not yet | `open` |

Blood and Rattle's pools [without a thread for each request](CLIENT-POOL.md#how-does-a-request-wait-without-a-thread) still have one origin. [#428](https://github.com/davidfowl/wirelab/issues/428) is about that. Our [proxies](PROXY.md) take one pool for each origin.

Go has [a limit for one host](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L214), off by default, and [a limit for all idle connections](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L202). It has none for all connections in use.

## How is it tested?

[client_hosts.py](../tests/library/client_hosts.py) plays every host and never closes first, so it sees how many connections there are and which hosts each one serves. Fourteen cases run on all three. [Altered clients](../evidence/check-client-hosts.py), 13 or 14 for each language, must each fail a case.
