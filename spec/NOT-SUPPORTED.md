[Specification](README.md) / Not supported

# What do we refuse on purpose?

HTTP/1.1 is old, and servers usually keep accepting odd input so that old clients go on working. We have no old clients. Where the RFC lets a server choose between lenient and strict, **we choose strict and do not plan to add a switch**.

The reason is history. The same few features appear again and again in published CVEs. Two readers understand one message differently, and a request hides in the gap. Code that is not there cannot be read two ways.

This is a decision, not a list of missing work. A request that uses one of these gets a refusal and the connection closes. The rules are the same in C#, Blood and Rattle.

## Allowed by the RFC, refused here

| Not supported in a request | What the RFC says | Published history | Our answer | Test |
|---|---|---|---|---|
| Chunk extensions, also well-formed ones such as `5;a=b` | [RFC 9112 §7.1.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1.1): ignore the ones you do not know | [CVE-2025-55315](https://www.cve.org/CVERecord?id=CVE-2025-55315), [CVE-2024-22019](https://www.cve.org/CVERecord?id=CVE-2024-22019), [CVE-2015-3183](https://www.cve.org/CVERecord?id=CVE-2015-3183) | 400 | [cve_public](../tests/library/cve_public.py) |
| A line that ends in a bare LF | [RFC 9112 §2.2](https://www.rfc-editor.org/rfc/rfc9112#section-2.2): a recipient may accept it in the start line and fields | [CVE-2022-35256](https://www.cve.org/CVERecord?id=CVE-2022-35256), [CVE-2022-32214](https://www.cve.org/CVERecord?id=CVE-2022-32214) | 400 | [cve_public](../tests/library/cve_public.py) |
| A field folded over several lines | [RFC 9112 §5.2](https://www.rfc-editor.org/rfc/rfc9112#section-5.2): a server may refuse it or replace the fold with spaces | [CVE-2022-32215](https://www.cve.org/CVERecord?id=CVE-2022-32215) | 400 | [cve_public](../tests/library/cve_public.py) |
| `Transfer-Encoding` on more than one line, or with an empty list element | [RFC 9110 §5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.3) and [RFC 9110 §5.6.1](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.1) allow both | [CVE-2024-1135](https://www.cve.org/CVERecord?id=CVE-2024-1135), [CVE-2022-32213](https://www.cve.org/CVERecord?id=CVE-2022-32213) | 400 | [framing_edges](../tests/library/framing_edges.py) |
| Any transfer coding but `chunked` | [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1): a server should answer 501 to one it does not know | [CVE-2022-32213](https://www.cve.org/CVERecord?id=CVE-2022-32213) | 501, or 400 when `chunked` is not last | [cve_public](../tests/library/cve_public.py) |
| `Content-Length` together with `Transfer-Encoding` | [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1): a server may refuse it or ignore the length, and warns of smuggling | The RFC names the attack itself | 400 | [framing_edges](../tests/library/framing_edges.py) |
| A repeated `Content-Length`, even with equal values | [RFC 9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6): a recipient may accept equal values | [CVE-2018-7159](https://www.cve.org/CVERecord?id=CVE-2018-7159) came from reading a length generously | 400 | [framing_edges](../tests/library/framing_edges.py) |
| Two credentials in `Authorization` or `Proxy-Authorization`, on two lines or joined with a comma | [RFC 9110 §11.6.2](https://www.rfc-editor.org/rfc/rfc9110#section-11.6.2) defines one | No record. Two readers could each trust a different one | 400 | [framing_edges](../tests/library/framing_edges.py) |
| More than one empty line before a request | [RFC 9112 §2.2](https://www.rfc-editor.org/rfc/rfc9112#section-2.2): ignore at least one | [CVE-2003-0132](https://www.cve.org/CVERecord?id=CVE-2003-0132) | 400 after the first | [framing_edges](../tests/library/framing_edges.py) |
| Control bytes in a field value, other than a tab | [RFC 9110 §5.5](https://www.rfc-editor.org/rfc/rfc9110#section-5.5): some may be kept in a safe context | [CVE-2016-2216](https://www.cve.org/CVERecord?id=CVE-2016-2216), on the writing side | 400. A handler that writes one gets a 500 | [rfc9112](../tests/library/rfc9112.py), [response_injection](../tests/library/response_injection.py) |
| An empty label in a host name, such as `a..b` | [RFC 3986 §3.2.2](https://www.rfc-editor.org/rfc/rfc3986#section-3.2.2) allows it | No record. Hosts end up in paths and lookup keys | 400 | [framing_edges](../tests/library/framing_edges.py) |
| An absolute target with the `https` scheme | [RFC 9110 §7.4](https://www.rfc-editor.org/rfc/rfc9110#section-7.4): refuse it on a connection that is not secured, unless a trusted gateway sent it | No record. We cannot tell who is a trusted gateway, so there is [no exception](TARGETS.md#what-does-an-https-target-get) | 421 | [targets](../tests/library/targets.py) |
| `%00` anywhere in a target or in `Host` | [RFC 3986 §7.3](https://www.rfc-editor.org/rfc/rfc3986#section-7.3): it may need special handling | No record cited. A zero byte can [end a string early](TARGETS.md#can-a-target-hold-an-encoded-nul) | 400 | [targets](../tests/library/targets.py) |

## Refused in a reply

Our clients take the same view of a server.

| Not supported in a reply | What the RFC says | Our answer | Test |
|---|---|---|---|
| A field or trailer folded over several lines | [RFC 9112 §5.2](https://www.rfc-editor.org/rfc/rfc9112#section-5.2): a user agent **must** replace the fold with spaces, except inside `message/http` | The call fails and the connection is not used again | [client_rules](../tests/library/client_rules.py) |

This one breaks a requirement. The RFC lets a server refuse a fold but not a user agent. We refuse it anyway, because a reader that joins lines and a reader that does not can see two different lengths, and Rattle reads requests and replies with the same code. The cost is that a reply from a server that still folds is lost. The caller gets an error, never a wrong value.

## Limits instead of patience

These are supported, within bounds that do not stretch for a slow or large client.

| Bound | Published history | Rule |
|---|---|---|
| Time to send a request head | [CVE-2018-12122](https://www.cve.org/CVERecord?id=CVE-2018-12122) | One deadline for the whole head. Progress does not renew it ([TEARDOWN](TEARDOWN.md)) |
| Bytes spent on chunk framing | [CVE-2024-22019](https://www.cve.org/CVERecord?id=CVE-2024-22019) | A budget of its own, apart from the body ([METADATA](../evidence/METADATA.md)) |
| Size of one chunk | [CVE-2013-2028](https://www.cve.org/CVERecord?id=CVE-2013-2028), [CVE-2002-0392](https://www.cve.org/CVERecord?id=CVE-2002-0392) | 413 above the body limit. No size can wrap to a small number |
| Length and number of fields | | 8 KiB a line, 100 fields and 64 KiB a section ([SECTIONS](SECTIONS.md)) |
| An error reply | [CVE-2012-0053](https://www.cve.org/CVERecord?id=CVE-2012-0053), [CVE-2007-6203](https://www.cve.org/CVERecord?id=CVE-2007-6203), [CVE-2006-3918](https://www.cve.org/CVERecord?id=CVE-2006-3918) | Repeats nothing the client sent |

## What still works

One trailing dot in a host name, one empty line before a request, optional white space around a value, `chunked` in any letter case, trailers, `Expect: 100-continue`, pipelining, and HTTP/1.0 requests with one reply per connection. [FRAMING](FRAMING.md) and [START-LINES](START-LINES.md) have the details.

Our clients read responses by [the same strict rule](FRAMING.md#the-same-rule-for-responses) for `Transfer-Encoding` and `Content-Length`. They still read chunk extensions in a response.

## What this does not claim

- **Refusing a feature is not a proof.** It removes the code that went wrong elsewhere. The parser that says no can still have bugs. The [CVE matrix](../evidence/CVE-MATRIX.md) shows which records have a test on the servers.
- **The records belong to other software.** We cite them for the kind of mistake, from the published text. A record in this table does not mean that a current version of that software is affected.
- **Strict has a cost.** A client that relies on one of these cannot use these servers. We know of none, and have not surveyed real traffic.
- **Behind a proxy, the proxy decides first.** It may accept, change or refuse something before we see it.
