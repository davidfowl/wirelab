# Comparison implementations

The standalone HTTP/1.1 servers and clients live in [src](../src). This directory contains the reference programs used in experiments.

- [Feature parity](PARITY.md) compares the public APIs and runs two Early Hints through four clients.
- [Http11Probe and HTTP Arena](VALIDATION.md) compares two published checks with our consumer tests and the protocol rules behind them.
- [CONNECT through nginx](connect) checks distinct destinations and a closing 200 for all nine pairs.
- [Upgrade through nginx and Go](upgrade) checks whether replies survive a client half-close after two pipelined requests.
- [Production HTTP engines](boundary) covers trailers, pipelined reads and writes, HEAD, 205 and 304 on Kestrel, Go, Node, nginx and the three project libraries.
- [Kestrel](kestrel) hosts the ASP.NET Core comparison server and .NET HTTP client.
- [Blood HTTP](blood-http) exercises the packaged library.
- [Blood framing](blood-frame) implements the original restricted grammar for the [boundary regression](../tests/regression.py).
- [Response completion](eof) compares Go and h11 across 399 cuts, including a 103 and a chunked response with a trailer.
- [Go client](after_final.go) checks upload behavior after an early final response.
