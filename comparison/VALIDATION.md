# What do Http11Probe and HTTP Arena already check?

A server can return 200 or 403 for the same unsupported Upgrade and satisfy the same protocol rule. Before turning a test into a proof, identify who gets to choose the answer.

## Can this server switch protocols?

[Http11Probe’s WS-UPGRADE-UNKNOWN](https://github.com/http-arena/Http11Probe/blob/1cd3c3d38899d0fa082e58740dca35f0919b4ed7/docs/content/docs/websockets/upgrade-unknown.md#L9-L25) offers a protocol the server does not support. Its expected outcome is any response other than 101. [RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) allows the server to ignore an offer. A server that switches must select a protocol the client offered.

| Observation | Expected result | Who chose it? |
|---|---|---|
| GET / with `Connection: Upgrade` and `Upgrade: totally-made-up/1.0` | No 101 | Http11Probe, given an unsupported protocol |
| Same offer to our [three example apps](../examples) | 200, `Hello World!`, then another HTTP exchange on the same connection | Each app serves GET / normally |
| [Handoff fixture](../conformance/server_handoff.py) configured for `chat/Ab`, offered only `other/2` | One HTTP handler call, 403, no protocol callback | Our refusal policy |
| Our [client](../conformance/handoff.py) offers `chat/Ab` and receives a 101 selecting only `other/2` | Fail without transferring the stream | The client checks what it offered |

A server that ignores every offer would pass the first row. Pair it with a supported offer and check [when ownership moves](../spec/HANDOFF.md#when-may-a-server-publish-the-channel). The [same lists](../conformance/upgrade_fields.py) also exercise the client. A server can choose one of several offered alternatives. Our single-layer client must understand the entire selection.

## Does the application receive the same body?

[HTTP Arena’s HTTP/1.1 baseline](https://github.com/http-arena/HttpArena/blob/cc45c09a9ef7313c7db405a27626ebf35eca0088/scripts/validate.sh#L1284-L1309) asks GET `/baseline11?a=13&b=42` for 55. POST adds a body containing `20`. Both a fixed-length POST and a chunked POST must produce 75. It also checks the response media type.

Our [consumer check](../tests/library/consumers.py) sends the two bytes `20` to the existing echo handler, first with Content-Length and then as two one-byte chunks. It checks both echoes, a following GET and EOF on that same connection. This tests body delivery and message boundaries. It leaves Arena’s arithmetic, route and response media type untested.

[Build the examples](../tests/library) and run from the repository root.

```sh
python -m tests.library.consumers
```

These are local adaptations of two published checks. We have no upstream suite score for these builds.

## How to reuse a check in a new implementation

1. Pin the upstream revision, test ID or endpoint and expected observation. Record the capabilities the check assumes.
2. Separate the RFC requirement from the application answer. Keep permitted alternatives visible, as [Http11Probe’s scoring guide](https://github.com/http-arena/Http11Probe/blob/1cd3c3d38899d0fa082e58740dca35f0919b4ed7/README.md) does.
3. State a property that covers more inputs. For example, [combining two Upgrade lines](../spec/HANDOFF.md#can-a-line-break-change-the-decision) should preserve the decision and remaining allowance. Say which bytes or classified events the proof starts from.
4. Change a temporary implementation in a way the property forbids. Record which observers catch it. Report upstream validation, local tests and proofs separately. Keep the upstream check independent so a mistake in the model cannot rewrite every expected answer.
