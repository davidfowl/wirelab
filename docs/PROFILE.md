# Restricted Dafny framing prototype

This early experiment covers one small grammar. For the current servers, start with the [HTTP/1.1 specification guide](../spec).

The parser answers one question. Where does the first request end?
Its output is a byte position and a status. It does not serve traffic.

## Reproduce

Use Dafny 4.11.0 (including its bundled Z3 and DafnyRuntime.dll) and .NET SDK 11.0.101.
The [toolchain setup](guide.md#toolchains) installs both in `../.tools` relative to the repository root.
The script regenerates `dafny/Http.cs` from `dafny/Http.dfy` after checking proofs. Treat `Http.cs` as build output.

```bash
# Run from the repository root.
source env.sh
./dafny/check.sh
printf 'GET / HTTP/1.1\r\nHost: localhost\r\n\r\nNEXT' |
  dotnet dafny/bin/Release/net11.0/Http11.dll
# done 35
```

For a different machine, put both tools on PATH and set DOTNET_CLI_HOME to a
writable directory. Build through dafny/check.sh so the C# source matches the proof.

## Wire profile

This intentionally narrow subset uses [RFC 9112 §§2–3, 5–6](https://www.rfc-editor.org/rfc/rfc9112.html)
and [RFC 9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110.html#section-8.6)
as references. Many legal requests fall outside the profile.

- GET or POST, one space, path beginning with slash using only ASCII letters,
  digits and /-._~, one space, HTTP/1.1. CRLF terminates every line.
- Exactly one Host field with value localhost. Optional single Content-Length
  with one or more decimal digits. Either order, case-insensitive field names
  and host, exactly one space after the colon. Leading zeros are allowed.
- All other fields, including Transfer-Encoding, cause rejection. Only the
  empty line ends the head. Limit 8192 bytes including the final CRLF.
- Absent length means zero body bytes. Otherwise accept exactly the declared
  bytes, up to 1 MiB. Body content is opaque. No chunking, trailers, upgrades,
  CONNECT, responses, routing, or connection management.

Use a new Framer for each message. Feed returns the number consumed from this
block. Position counts bytes from the beginning of this message. On done,
retain the unconsumed suffix. On reject, close and discard the suffix. Never
resynchronize after rejection. At EOF with need-more, discard the incomplete
request. The CLI reads one request and reports the boundary only.

## Verification boundary

dafny/Http.dfy defines a byte-at-a-time transition (Step) and its mathematical
iteration (Walk). Dafny checks these properties for arbitrary inputs.

| Claim | Code |
| --- | --- |
| The executable loop implements Walk and stays inside the input | Feed |
| Any split of a read produces the same state and position | Split |
| Terminal states absorb suffixes and no earlier prefix stopped | Stable, FirstStop |
| Accepted decimal text has its exact mathematical value within the limit | NumberSound |
| Each accepted nonempty field sets one previously unset field | FieldSound |
| The blank line requires Host and remaining body bytes determine the exact boundary | EndOfFields, ExactBody |

These are safety and refinement results about the chosen transitions.
They do not establish completeness against an independent wire grammar,
agreement with another parser, or resource bounds on generated code.
The C# adapter, Latin-1 byte mapping, Dafny verifier and compiler, SMT solver,
.NET runtime and OS remain trusted. There is no CIL or machine-code proof.
Tests.cs checks the adapter on example requests at every two-part split.

## Next proof targets

1. Define an independent grammar over byte sequences. Prove successful
   parsing yields a valid prefix and every in-profile prefix succeeds with
   the same remainder. Include the request line and head budget.
2. Implement chunked framing with checked hexadecimal lengths, separate
   trailer rules and cumulative limits. Prove the corresponding end boundary.
3. Add a canonical serializer and prove parse/serialize round trips with
   arbitrary suffixes before allowing forwarding.
4. Model connection lifetimes, EOF and response framing, including HEAD,
   informational responses, CONNECT and protocol switches.
