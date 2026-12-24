# When the server refuses a method

A POST to /health used to give the same 404 as a POST to /missing. That hid an existing resource and gave the client no way to learn which methods work. The fix spans routing, response serialization and ownership of an unread body.

## Evidence from pinned implementations

| Source | What to generalize |
|---|---|
| [Go ServeMux tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/request_test.go#L2060-L2088) | A declared GET can also authorize HEAD. A matching path with the wrong verb leads to 405 with the path’s methods. Missing paths get 404. |
| [Apache httpd core](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/server/core.c#L5332-L5352) | Distinguish an unimplemented method, OPTIONS and a method disallowed at the resource. |
| [nginx static module](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_static_module.c#L60-L67) and [later POST decision](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_static_module.c#L215-L222) | Passing an early method filter does not ensure a handler will accept the method. |
| [Kestrel request-line tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/Http1/Http1ConnectionTests.cs#L571-L588) | Check the allowed method as well as the status. Kestrel tests a target-form error here. Our routing contract starts after target validation. |

## Normative rules and local choices

[RFC 9110 §9.1](https://www.rfc-editor.org/rfc/rfc9110#section-9.1) specifies case-sensitive methods and recommends 501 for an unimplemented method and 405 for an implemented method disallowed at the target. [§10.2.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.2.1) requires Allow on 405. [§9.3.7](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.7) recommends capability information on successful OPTIONS. This service returns 204 with the same Allow value for resource OPTIONS. The ordering below, zero content on refusals and the precedence of 501 over a missing path are service policy.

| Resource | Advertised ordinary methods |
|---|---|
| /health, /authority, /status/204, /status/205, /status/304 | GET, HEAD, OPTIONS |
| /echo, /stream, /trailers | POST, OPTIONS |
| /handoff | GET, OPTIONS |
| Missing path | No methods. Ordinary implemented methods receive 404. |

CONNECT has its own authority-form policy. OPTIONS * reports server-wide ordinary capabilities separately. A GET to /handoff still requires a valid Upgrade offer. HEAD at a read resource omits content while retaining the corresponding GET length where appropriate. The former 304 fixture now returns 200 unless a [conditional request](CONDITIONS.md) calls for a different status.

A refusal with an outstanding 100-continue expectation and indicated content sends the final response immediately and closes. This avoids waiting for a client that is waiting for permission. For ordinary requests the reader consumes and validates the complete body, including trailers, before reuse. An invalid envelope or failed drain takes precedence over the application decision. See [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) and [RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3).

## Proof boundary and controls

[Methods](../lean/Methods.lean) independently declares each allowed list and defines a four-by-five routing table. [MethodsIL](../lean/MethodsIL.lean) interprets the actual C# lookup and proves the status partition and the model’s invitation rule. A rebuilt table admitting POST to a read-only resource must fail. AnTT separately checks that after an early refusal no suffix of modeled body events can reopen the connection.

A second experiment leaves all 20 routing decisions intact and changes one generated string. The 405 then lists POST even though it just refused POST. [AllowIL](../lean/AllowIL.lean) checks the second compiled method and its array snapshot. For every 405, its result spells the complete duplicate-free list of accepted methods in order and excludes the refused method. Lean also proves that every 405 has a matching successful resource OPTIONS decision with OPTIONS included in that list. This assumes the extracted arrays remain unchanged and the restricted CIL semantics are faithful. Caller classification, use of the selected string, network writes and actual connection retirement still need implementation proofs. The Blood and Rattle programs use the generated policy. Native Rattle verification remains open.

Run from the project directory after building the direct binaries.

```sh
source env.sh
bash verification/prove.sh
python -m tests.server.method_checks
python -m tests.server.drain_checks
python evidence/check-methods.py
bash evidence/check-antt.sh
```

The [loopback oracle](../tests/server/method_checks.py) specifies the expected sets separately in Python. It covers both target forms, case sensitivity, unknown methods, fixed and chunked bodies, withheld uploads, HEAD boundaries, malformed framing and a pipelined successor. [Recorded checks](../evidence/methods.log) include Rust compatibility execution.

Each direct listener passed [331 cases](../evidence/reset-focused.log) plus 248 two-write schedules. The split sweep varies the boundary through an early 405 with content withheld and through an ordinary 405 after chunked input with a trailer and a pipelined request. We pause before the final LF at each decision boundary. TCP can coalesce writes, so this is schedule evidence. A proof for arbitrary stream segmentation remains open.
