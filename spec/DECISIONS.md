[Follow the bytes](README.md) / **Resolve ambiguity** / [Read a proof](PROOFS.md)

# 2 · Where does the ambiguity come from?

When two HTTP implementations disagree, start by asking whether the RFC actually requires them to agree. We found three different problems. Each needed a different fix.

| Question | Source of uncertainty | What we changed |
| --- | --- | --- |
| Can a line end with LF alone? | The RFC permits a choice in some positions. | Pick one policy and use it consistently. |
| Does a 205 response have a body? | Two sections use different concepts of emptiness. | Separate framing from content validation. |
| What does a 103 response finish? | Our first specification omitted an obligation. | Add a rule for the current request and check that the rule determines the answer. |

## Can a line end with LF alone?

Consider a field ending in `Host: example.org\n`. The sender is supposed to write CRLF. [RFC 9112 §2.2](https://www.rfc-editor.org/rfc/rfc9112#section-2.2) nevertheless lets a recipient accept a single LF on a start line or field line.

[Kestrel's parser tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpParserTests.cs#L102-L175) exercise both settings. A comparison that found two different answers here would need to report the settings before drawing a conclusion.

Now move to the end of a chunk. [RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) requires CRLF immediately after the counted payload. The tolerance for reading headers does not extend to that position. [Go's tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/internal/chunked_test.go#L282-L310) distinguish the size line from the data delimiter.

**Our choice** is to require CRLF in both places. It costs some compatibility with permissive senders. It gives our readers one definition of a line ending. Other recipients can still make different choices.

The implementation remembers whether the previous byte was CR. After CR, only LF completes the line. For a chunk delimiter the maximum line content is zero, so any intervening byte fails immediately. A single byte changed in the C# lookup table made the modified listener accept a bare LF. Lean rejected the rebuilt decision.

[Historical cases including CVE-2022-35256 and CVE-2025-43859, proof and live control](../evidence/LINES.md)

## Can an empty response still occupy five bytes?

A client sends GET. The server replies with `205 Reset Content` and `Transfer-Encoding: chunked`. Another response follows on the same connection.

```text
HTTP/1.1 205 Reset Content\r\n
Transfer-Encoding: chunked\r\n
\r\n
0\r\n\r\n
HTTP/1.1 200 OK\r\n
…
```

[RFC 9110 §15.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-15.3.6) prohibits the sender from generating **content** on 205. [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) determines **which bytes the reader consumes**. Its special cases include 204. A 205 after GET follows the ordinary framing rules.

![Skipping the empty chunked body leaves the reader at 0. Consuming the five bytes of framing leaves it at the H of HTTP.](images/reset-boundary.svg)

**The fix has two steps.** First finish the selected framing, including any trailers. Then our client checks that the decoded content length is zero before reporting success. Rejecting nonempty 205 content is our receiver policy. Our own servers choose the simpler wire representation `Content-Length: 0`.

We deliberately changed the C# reader to classify 205 as 204. Its final length check still passed. Skipping the whole body gave that check a perfectly valid zero. The changed executable even accepted a one-byte body. We now also check the [earlier compiled status comparison](../lean/ReaderIL.lean).

<details>
<summary>Change the request method or remove the length fields</summary>

For a reply to HEAD, the message always ends after the head. A permitted length field describes a hypothetical GET representation. After a successful CONNECT, the next bytes belong to the tunnel.

For GET with a 205 and neither length nor transfer coding, the client must read until the connection closes. A following status line on that connection would be content. Silence cannot establish an empty response.

[The 205 decision table, mutations and replay commands](../evidence/RESET.md)

</details>

## Who owns the final reply after 103 Early Hints?

A client has two outstanding requests. A is HEAD and B is GET. The server sends `103 Early Hints`, then `200 OK` with `Content-Length: 5`. The next bytes spell `HTTP/`.

If that 200 belongs to A, those five bytes begin B's status line. If the client thinks it belongs to B, it consumes `HTTP/` as data.

<img src="images/early-hints.png" width="680" alt="Keeping HEAD first assigns 200 to A. Removing A on 103 incorrectly assigns the same response to GET and reads the next status line as data.">

[RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2) already answers the question. A 103 leaves A outstanding. The ambiguity was in **our specification**.

Our first queue property said that joining the completed and pending lists must recover the original order. Both of these states pass.

| After 103 | Completed | Pending | Joined |
| --- | --- | --- | --- |
| Correct | empty | A, B | A, B |
| Incorrect | A | B | A, B |

**The stronger rule** says an informational hint preserves the front of the queue. [Lean counts complete final replies independently](../lean/Outstanding.lean). The [changed queue model](../evidence/OUTSTANDING.md) still passes conservation and fails the stronger check.

### A second 103 experiment in native Rattle

A client waiting for `100 Continue` has a different question. Should it send the upload, keep waiting, or stop? A 103 grants no permission to send.

We removed the clause requiring the client to keep waiting on an eligible hint. **Rattle still proved the function met the remaining clauses.** Lean showed that both “wait” and “stop” now satisfied them for the first 103. Restoring the clause made the action unique for that input.

This experiment concerns upload permission. The diagram above concerns response ownership. A client needs both decisions.

[Native contract](../src/rattle/grant/src/lib.rt) · [Missing-clause experiment](../evidence/EXPECT.md#does-the-contract-say-enough) · [Blood and C# comparison](../evidence/BLOOD-GRANT.md)

**[Next · What does a passing proof mean? →](PROOFS.md)**
