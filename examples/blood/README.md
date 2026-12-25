# Blood handler

```sh
(cd examples/blood && blood check && blood lint && blood build -o hello)
examples/blood/hello 8080
```

[package.blood](package.blood) declares a local dependency on wire in the [workspace](../../workspace.blood). The [handler](main.blood) receives a request and fills a mutable response. The host provides network, clock and scheduler effects to the listener. The handler type implements `wire.Handler` and can be shared by workers.

## Limit simultaneous connections per address

```sh
examples/blood/hello 8080 2
```

The optional second argument limits each IPv4 address or IPv6 /64 to two connections in this example. Omit it or pass zero to disable the limit. Leave it off behind a shared proxy unless the proxy itself is the intended subject of the limit.

Blood 0.0.19 has no peer lookup in `std.sys.Net`. The [example host](main.blood) provides `wire.PeerAddress` and grants the POSIX `getpeername` symbol in [its manifest](package.blood). It checks for a native socket before borrowing the descriptor, then delegates address decoding to Blood. The [library](../../src/blood#address-limits) keeps its existing capabilities.
