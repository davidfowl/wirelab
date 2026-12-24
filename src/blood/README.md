# HTTP/1.1 in Blood

[main.blood](main.blood) starts the listener on `127.0.0.1:18095` or dispatches a client command. Build with `blood build -o wire` in this directory and run `./wire serve`.

- [server.blood](server.blood) owns each connection. Start in `session`, then follow `fields` and `body_in`.
- [request.blood](request.blood) parses request lines, fields and chunk sizes. [reply.blood](reply.blood) serializes responses.
- [request_once.blood](request_once.blood) sends a single request. [exchange.blood](exchange.blood) manages multiple outstanding requests. [head.blood](head.blood) reads response heads.
- [transport.blood](transport.blood) handles socket readiness and deadlines. [handoff.blood](handoff.blood) transfers ownership after CONNECT or Upgrade.

The [Blood HTTP package comparison](../../comparison/blood-http) has its own build.
