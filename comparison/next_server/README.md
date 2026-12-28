# How much easier is the next HTTP/1.1 server?

[#332](https://github.com/davidfowl/wirelab/issues/332) asks what our
specification, models, proofs and tests save someone who starts again.
Two builders write [the same small server](TASK.md) in Java, a language in
which this project has written no server. They work at the same time, on
one machine, and neither sees our server code.

| | Gets |
| --- | --- |
| Builder R | RFC 9110 and RFC 9112 |
| Builder K | The same, and `spec/`, `lean/`, `tla/`, `vigil/`, `conformance/`, `tools/` and [the list of faults our tests catch](../../evidence/MUTATION.md) |

Both stop at [the same gate](gate.py): the `server` and `storage` profiles
and 1,000 quiet connections. Then [80 checks](holdout.py) run that neither
was told about. **They were fixed and committed before either builder
started.**

| Checks | Rows | What a failure means |
| --- | ---: | --- |
| Valid requests | 33 | The reply is wrong, or the next request does not get its own |
| Requests to refuse | 12 | A 2xx for something the RFCs call invalid |
| Content with no clear end | 20 | A 2xx, or a second reply to bytes that may be content |
| Content after which the connection must close | 2 | The next request is served |
| Other clients | 13 | The server stops serving them, or waits for one without end |

A row has one answer under the RFCs or keeps the server up. Where our
servers only made a choice, there is no row, since only builder K could
know it. Each of C#, Blood and Rattle passes all 80. A
[careless server](careless.py) passes 32.
