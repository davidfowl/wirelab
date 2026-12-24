# Blood handler

```sh
(cd examples/blood && blood check && blood lint && blood build -o hello)
examples/blood/hello 8080
```

[package.blood](package.blood) declares a local dependency on wire in the [workspace](../../workspace.blood). The [handler](main.blood) receives a request and fills a mutable response. The host provides network, clock and scheduler effects to the listener. The handler type implements `wire.Handler` and can be shared by workers.
