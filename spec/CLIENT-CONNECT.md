# How does a client connect by host name?

A name can have several addresses, and some may not work. The lookup can hang. And whoever owns the name decides where it points, so inside a server the name can lead to a machine that no outsider should reach.

`ClientConnect` handles this in [C#](../src/csharp/ClientConnect.cs), [Blood](../src/blood/connect.blood) and [Rattle](../src/rattle/src/connect.rs). Use it to open the connections of a [pool](CLIENT-POOL.md), or one connection.

## What does it promise?

1. **One limit.** It covers the lookup and all attempts together, 10 seconds unless the caller says otherwise. In C# it is the pool's `ConnectTimeout`.
2. **A head start, not a queue.** Each address may be tried alone for 250 ms. Then the next is tried beside it, and the first to answer wins ([RFC 8305 §5](https://www.rfc-editor.org/rfc/rfc8305#section-5)). A refusal lets the next one start at once. The losers are closed.
3. **Both families in turn.** The resolver's order stays, but IPv6 and IPv4 alternate ([§4](https://www.rfc-editor.org/rfc/rfc8305#section-4)). An address is tried once, and at most 16 are.
4. **A fresh lookup.** Each new connection looks the name up. We keep no answers, so the system's resolver decides how long one lasts. A connection that is already open stays with its address until it closes.
5. **One lookup at a time.** The system's lookup cannot be stopped. Connections that need the same name share the one that runs, so a resolver that hangs holds one thread for each target. The connections still end at their own limit.
6. **Nothing is sent.** If no connection opens, the peer has seen no part of the request.

## How does a server stay away from its own network?

A server that connects to names from outside can be sent to `127.0.0.1` or to a cloud's metadata address. Checking the name first does not help. The owner can change the answer before the connection is made.

So the rule looks at each address, just before we dial that very address:

| | C# | Blood | Rattle |
|---|---|---|---|
| Public addresses only | `Allow = ClientConnect.IsPublic` | `allow: .Public` | `allow: Some(Box::new(public_address))` |
| Your own rule | A function | `.Only` with a list of networks | A function |
| When every address is refused | `ClientAddressException` | `EACCES` | `PermissionDenied` |

An address given instead of a name is checked too. An IPv4 address inside an IPv6 one counts as IPv4. **There is no rule unless you set one**, because most clients call a server inside their own network.

Public means what the IANA registries for [IPv4](https://www.iana.org/assignments/iana-ipv4-special-registry) and [IPv6](https://www.iana.org/assignments/iana-ipv6-special-registry) leave for the internet. We refuse whole blocks, among them a few addresses that work, such as `192.0.0.9`, and every IPv6 range that carries an IPv4 address, such as `64:ff9b::/96`. On a network that reaches IPv4 only through that range, the rule refuses those servers. [The list we test](../tests/library/addresses.txt) has both edges of each block.

The rule cannot know that a public address belongs to you. If your own services have public addresses, list what is allowed instead.

## Where do they differ?

- **C#** opens with an async function and holds no thread while it waits.
- **Rattle** has `open`, which blocks. The async pool goes on with other requests meanwhile. Its thread calls your rule, so the rule must not wait. A lookup gets a thread of its own.
- **Blood** needs a task that calls `lookups`, on the pool or on the `ClientConnect`. Its tasks belong to a scope and cannot be left behind, so that task ends only when the system's resolver gives up. Closing can wait for that. Without the task every lookup runs into the limit.

## How do we know?

[client_connect.py](../tests/library/client_connect.py) runs the same cases on all three and on the pools. Its resolver answers what the test says, and a listener with a full queue plays the silent address, so it needs no network. One case uses the system's resolver for `localhost`. [Altered clients](../evidence/check-client-connect.py) each break one promise, and a case fails for each. [client_connect.vigil](vigil/client_connect.vigil) checks the limit, the head start and the rule under every order of events, at the sizes it lists.

IPv6 addresses are only dialed in the tests, never reached. No test uses a real name server.

## What does it leave out?

Separate A and AAAA lookups, service records, a cache, a memory of which address worked last, and a proxy between us and the server. RFC 8305 also asks to start as soon as the first family has an answer. The system's resolver gives both at once, so we wait for both.
