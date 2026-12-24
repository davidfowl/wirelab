# HTTP/1.1 protocol decisions

Read in wire order. RFC 9110 defines [HTTP semantics](https://www.rfc-editor.org/rfc/rfc9110) and RFC 9112 defines [HTTP/1.1 messaging](https://www.rfc-editor.org/rfc/rfc9112). The [operating profile](../docs/PROFILE.md) records the local restrictions.

| Stage | Rules |
| --- | --- |
| Identify the request | [Start lines](START-LINES.md) · [Targets](TARGETS.md) · [Methods](METHODS.md) |
| Parse the message | [Field sections](SECTIONS.md) · [Transfer coding order](../evidence/CODINGS.md) · [Lengths](../evidence/LENGTHS.md) |
| Transfer content | [Streaming](STREAMING.md) · [Chunk extensions](EXTENSIONS.md) · [Trailers](TRAILERS.md) |
| Select a representation | [Dates](DATE.md) · [Validators](VALIDATORS.md) · [Conditions](CONDITIONS.md) · [Ranges](RANGES.md) |
| Finish the exchange | [Delivery](DELIVERY.md) · [Protocol handoff](HANDOFF.md) · [Teardown](TEARDOWN.md) |

For an explanation of decisions that changed after reading other implementations, see the [findings index](../docs). The [coverage matrix](../docs/COVERAGE.md) separates tests, models and checks of executable code.
