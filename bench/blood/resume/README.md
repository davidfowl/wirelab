# Can a Blood worker resume without repeating either job?

[#291](https://github.com/davidfowl/wirelab/issues/291) · [Connection policy](../../../spec/CONNECTIONS.md)

A request line can arrive a letter at a time. Each time a worker
runs out of input it saves the prefix. On its next visit it searches
that prefix for the last line feed. Try doing both jobs once.

## Expected behavior

RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines the head and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires replies in order. The work and timing bounds are local.
Each suspension must preserve the exact bytes and the line offset.
A pipelined head starts at offset zero. Keep one head deadline with
the existing credit for time queued for a worker.

The [build](build.py) applies the historical [64-bit cursor](../../../tests/server/partial_heads/cursor/)
and [rounded buffer](../../../tests/server/partial_heads/size/) together to
the public example at 7780e93a, in temporary directories only. Read
the earlier comparisons for the pinned nginx buffer and parser
precedents. The cursor belongs to the connection. A worker moves a
power-of-two allocation up to the larger of 64 bytes and twice the
prefix length. Otherwise it copies into the smallest such block.
Count explicit copies at suspension separately from allocation,
growth and the parser's own work. Count backward LF comparisons
separately from forward byte checks. The larger slot also costs
ordinary clients that never suspend with a partial head.

Before considering adoption, require no second handoff copy within
a head, no backward search in an earlier read, correct replies over
all existing splits, and prompt service alongside 160 incomplete heads.
Keep the one-second probe limit. Look for lower fragmented CPU without
a loss in ordinary GET throughput or p99 on shared or separate CPUs.
