# How should the clients and servers do TLS?

**Our clients have it, on Linux x64.** In Rattle it is an option for the clients that block a thread. All servers still speak cleartext, and a proxy in front of a server ends TLS. The owner agreed to this plan on 29 December 2026. What is left is in the issues for [the clients](https://github.com/davidfowl/wirelab/issues/404), [the servers](https://github.com/davidfowl/wirelab/issues/410) and [the test data](https://github.com/davidfowl/wirelab/issues/409).

```csharp
await using var pool = new ClientPool("api.test", ClientTls.To("api.test", 443));
var reply = await pool.SendAsync(new("GET", "/"));
```

We do not write TLS or cryptography ourselves.

## What do we choose?

| | Client | Server |
|---|---|---|
| **C#** | rustls with aws-lc, called from C# through [a small library of ours](../src/tls). `SslStream`, with our own stream below it, where native code of ours cannot load | The same |
| **Blood** | [rustls](https://github.com/rustls/rustls) with aws-lc, in the process, through [the same library](../src/tls) | The same |
| **Rattle** | rustls with aws-lc, in the process, as an option you turn on | The same. Without the option a proxy ends TLS, as today |

**Why a library of ours and not rustls-ffi?** We measured with rustls-ffi and planned to use it. Its interface is wide, may change, and had [an advisory](https://rustsec.org/advisories/RUSTSEC-2026-0413.html) of its own. We need thirteen functions, and written in Rust they can hold our policy once for every language.

The reasons for rustls, in the order of their weight:

1. **Memory safety where the peer's bytes arrive.** rustls parses records, handshakes and certificates in Rust. Its cryptography is still C and assembly.
2. **A cut connection is an error.** See [the next section](#can-it-tell-an-end-from-a-cut).
3. **Someone else fixes it fast.** `SslStream` uses the system's OpenSSL, so the system's updates fix it. rustls is part of our build, so we must release when it does.
4. **Cost.** With aws-lc, rustls was the cheapest at a handshake and at small messages. At 64 KiB it and OpenSSL were alike. See [the numbers](#what-does-it-cost).

**Why not `SslStream` first in C#?** We proposed that at first, and [it is slow](#why-is-sslstream-slow). For a new connection it costs a server twice the CPU of rustls, and an idle one holds about nine times the memory. The price of rustls is a native library of ours for each platform, and a release of ours when it has a fix. The system's updates do not reach it.

**Why is Rattle an option and not the default?** Its executable carries a proof. A program that calls foreign code gets [a weaker one](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/THREAT_MODEL.md#L43-L45): it covers the compiler's intermediate form and takes the library's contracts as axioms. A caller should choose that, and not get it from an update. So TLS is [a crate of its own](../src/rattle/tls), which `http11` does not know. Our crate gives no contracts for the library, and a program that uses it has no verdict at all. The verdict of every program without it stays what it was.

## Can it tell an end from a cut?

A reply with no length ends when the connection ends. Anyone on the path can cut a TCP connection. So such a reply is complete [only if the TLS close message came](https://www.rfc-editor.org/rfc/rfc9112#section-9.8). We cut a connection below each library:

| | With the close message | Cut |
|---|---|---|
| rustls | End | Error |
| OpenSSL 4.1 | End | Error |
| `TlsBufferSession` (.NET 11) | `Closed` | `NeedMoreData` |
| **`SslStream`** | A read of 0 bytes | **A read of 0 bytes** |

`SslStream` gives both the same answer. But our stream sits below it and knows whether the transport ended first. If `SslStream` reports an end and our stream has not seen one, the close message came. The [test program](../bench/tls/csharp/Program.cs) shows the difference, and [the fallback in C#](#what-if-our-library-cannot-load) does this. With rustls a cut is an error by itself.

## Which policy?

One policy for every language and both roles. It starts from [RFC 9325](https://www.rfc-editor.org/rfc/rfc9325).

| Rule | Value | Default of `SslStream` | Default of rustls |
|---|---|---|---|
| Versions | 1.3 and 1.2, never less ([§3.1.1](https://www.rfc-editor.org/rfc/rfc9325#section-3.1.1)) | The system's | The same |
| Suites for 1.2 | ECDHE with AES-GCM or ChaCha20 only ([§4.2](https://www.rfc-editor.org/rfc/rfc9325#section-4.2)) | The system's | The same |
| Key exchange | X25519MLKEM768 first where the library has it, then X25519 and P-256 | The system's. OpenSSL has the first from 3.5 | The same with aws-lc |
| Certificate | Chain and name are checked. Turning this off is not an option of ours. Tests bring their own root | Checked | Checked |
| Name | Subject alternative names only ([RFC 9110 §4.3.4](https://www.rfc-editor.org/rfc/rfc9110#section-4.3.4)) | [Takes the subject](https://docs.openssl.org/3.0/man3/X509_check_host/) if there is no other name | The same |
| Roots | The system's store, so that its updates count | The same | The caller chooses. We take the system's |
| Revocation | Not checked unless the caller asks, and then a failure to find out is a failure | Not checked | Not checked |
| ALPN | `http/1.1` only. A server refuses a client that offers only other protocols | None | None |
| Resumption | On. A client resumes only with the same host and settings, because each `ClientTls` keeps its own sessions, and [a client for many hosts](CLIENT-HOSTS.md#can-it-speak-https) keeps those of each name apart. Tickets live a day at most | On | On in memory |
| Early data | Off. It can be [replayed](https://www.rfc-editor.org/rfc/rfc8470) | Not offered | Off |
| Renegotiation | Off | **On for a client** | Does not exist |
| Certificate compression | Off. It had [an advisory](https://rustsec.org/advisories/RUSTSEC-2026-0348.html) | Not offered | Off |
| The close message | Always sent before we close ([RFC 9112 §9.8](https://www.rfc-editor.org/rfc/rfc9112#section-9.8)) | Only if we call `ShutdownAsync` | Only if we send it |

Rules of ours that TLS adds to:

- **The handshake has a deadline.** For a client it is a part of the connect timeout. For a server it is the time for the first request, and the connection counts against the limits from its first byte.
- **Two connections are the same only if their TLS settings are.** A pool never hands a connection made with one set of roots, name or client certificate to a request that asks for another. That matters for [a proxy](PROXY.md).
- **Idle bytes are looked for above TLS.** A ticket or new keys may arrive on an idle connection and are not a reply. Content, a close message and part of a record are reasons not to use it again. `ClientTls` does this. For cleartext the pools ask the socket.
- **The time limits stay outside.** A library never waits by itself. It gets bytes and gives bytes, so our deadlines and shutdown stay what they are.

## What if our library cannot load?

Then the C# client uses `SslStream`, with the same policy. It does so by itself if `libhttp11_tls` is not beside the program. `UseSslStream = true` asks for it, for example where the system's own cryptography is required, and `ClientTls.UsesSslStream` says which one it is. A library that is there and fails is an error, and no reason to change.

[A stream below `SslStream`](../src/csharp/SystemTls.cs) adds what it does not say: that the connection was cut, and that an idle connection brought content or part of a record. The client also refuses a name that is only in the subject and an RSA key below 2048 bits, and downloads no certificates.

Three things are different:

- **It resumes no sessions.** `SslStream` keeps them for the process and not for one client, so an equal client could get them.
- **Its alert says less.** A server learns that the client refuses the certificate, and not why.
- **It is slower.** See [the numbers](#why-is-sslstream-slow). The system's updates fix it, though, and not a release of ours.

On Windows the cipher suites are the system's, because .NET cannot choose them there. We have tried it on Linux only.

## What does it cost?

CPU microseconds, and KiB held by one idle connection. The median of five rounds. A P-256 certificate below a root, TLS 1.3, and both ends in one process with no network between them. .NET measures both ends together and uses the system's OpenSSL 3.0.13.

| | Key exchange | Full handshake, client / server | Resumed | 150 bytes there and back | 64 KiB | Idle, client / server |
|---|---|---|---|---|---|---|
| rustls, aws-lc | X25519MLKEM768 | 225 / 108 | 110 / 105 | 0.8 | 18 | 8.4 / 11.6 KiB |
| rustls, aws-lc | X25519 | 161 / 75 | 64 / 72 | 0.7 | 16 | 8.4 / 8.7 KiB |
| OpenSSL 4.1 | X25519MLKEM768 | 478 / 251 | 264 / 231 | 1.9 | 18 | 35.2 / 32.3 KiB |
| OpenSSL 4.1 | X25519 | 361 / 186 | 159 / 167 | 1.9 | 18 | 27.2 / 23.6 KiB |
| rustls, ring | X25519 | 219 / 110 | 93 / 101 | 0.9 | 24 | 8.2 / 8.6 KiB |
| `SslStream` | Its default, OpenSSL 3.0.13 | 1339 together | 639 together | 5.0 | 38 | 123.6 together KiB |
| `TlsBufferSession` | Its default, OpenSSL 3.0.13 | 984 together | 923 together | 3.7 | 63 | 97.7 together KiB |

Two rows are unfair to .NET in one way: they turn resumption off, and then .NET builds a new OpenSSL context for each connection. [The next section](#why-is-sslstream-slow) has it without that.

TLS inside the server or beside it, on loopback, with a processor for each process. The CPU is the server's and the helper's together:

| | Reply | Time for one request | CPU |
|---|---|---|---|
| No TLS | 150 bytes | 32 µs | 16 µs |
| TLS inside the server | 150 bytes | 35 µs | 18 µs |
| TLS in a helper process | 150 bytes | 67 µs | 53 µs |
| No TLS | 64 KiB | 41 µs | 22 µs |
| TLS inside the server | 64 KiB | 70 µs | 41 µs |
| TLS in a helper process | 64 KiB | 131 µs | 108 µs |

- **A helper process costs as much as a proxy, because it is one.** It would keep the key and the parser out of the server, and Rattle's proof whole. So does the proxy you can already use, and that one is widely deployed. We do not write a helper.
- **`TlsBufferSession` may be the better base for C# later.** It takes and gives bytes, tells a cut from an end, and holds no pending read. It is [marked experimental](https://aka.ms/dotnet-warnings/SYSLIB5007) in .NET 11, so an update may break it.

[bench/tls](../bench/tls) has the programs.

## Why is `SslStream` slow?

First, what a small C# server pays over loopback. Its CPU for one request, the median of three rounds:

| | Reused connection, 150 bytes | Reused, 64 KiB | New connection | New, resumed |
|---|---|---|---|---|
| No TLS | 13 µs | 20 µs | 56 µs | 55 µs |
| `SslStream` | 22 µs | 41 µs | 581 µs | 488 µs |
| `TlsBufferSession` | 20 µs | 50 µs | 542 µs | 468 µs |
| rustls from C# | 15 µs | 37 µs | 273 µs | 232 µs |

Then the same work in memory with one thing changed at a time. Both ends together, three rounds:

| | Full handshake | 150 bytes there and back | 64 KiB | Idle |
|---|---|---|---|---|
| `SslStream` | 1405 µs | 7.0 µs | 47 µs | 124 KiB |
| The server keeps its OpenSSL context, as it does by default | 1344 µs | 7.2 µs | 48 µs | 111 KiB |
| And no read has to wait | 1103 µs | 4.5 µs | 32 µs | 111 KiB |
| `SslStream` on OpenSSL 4.1 | 1501 µs | 7.1 µs | 48 µs | 164 KiB |
| The same OpenSSL 3.0.13 without .NET | 675 µs | 2.3 µs | 20 µs | 34 KiB |
| rustls from C# | 353 µs | 1.1 µs | 22 µs | 14 KiB |
| rustls without .NET | 302 µs | 0.9 µs | 20 µs | 17 KiB |
| Blood's `pkg/tls` | 276 µs | 0.6 µs | 30 µs | Not measured |

[`SslStream`](https://github.com/dotnet/runtime/tree/v11.0.1/src/libraries/System.Net.Security/src/System/Net/Security) waits for one whole record, decrypts it with one call to OpenSSL and copies nothing it can avoid. It writes in the same way, with one call and one write below it for each 16 KiB. So little is left to win there.

- **A handshake is mostly OpenSSL.** In a sampled profile of both ends, 57% was its handshake, 15% its check of the certificate chain and 11% the making of a context, which the client did for each connection. About a sixth was code of .NET. A newer OpenSSL did not help.
- **Small messages are mostly .NET.** Plain OpenSSL takes 2.3 µs, and the layers above it add two to five more.
- **We cannot tune this away in our code.** Neither part is ours.

## What does the record say?

Counted on 29 December 2026 from [OSV](https://osv.dev), [RustSec](https://rustsec.org) and [OpenSSL's list](https://openssl-library.org/news/vulnerabilities/).

| | Published advisories | Audit | Support |
|---|---|---|---|
| **rustls** | 7 in RustSec. Five were in autumn 2026. None is about memory corruption | [Cure53, 2020](https://cure53.de/pentest-report_rustls.pdf), with four findings, none above minor. We found no later one | [Two years for each release line](https://github.com/rustls/rustls/blob/main/SECURITY.md) |
| **rustls-webpki** | 6 in RustSec, on revocation lists, name constraints, distrusted intermediates and CPU use | In the same audit | With rustls |
| **aws-lc** | 5 in RustSec for its Rust package, on other formats, revocation lists, name constraints and AES-CCM timing | Not looked for | A release every few weeks |
| **rustls-ffi** | [1](https://rustsec.org/advisories/RUSTSEC-2026-0413.html), a use after free of the caller's server name | None found | Follows rustls. Its interface is not promised to be stable |
| **OpenSSL** | 82 in 2026, 3 of them high and 14 moderate. Those rated high are in DTLS, PKCS#7 and CMS, which HTTP/1.1 does not use | Several | [3.5 to April 2030](https://openssl-library.org/policies/releasestrat/). **3.0 ended in September 2026**, so a system that ships it must fix it alone |

More advisories in 2026 than before is true of every library here, since many people now search with AI. A count says who looks, not only what is wrong.

**One to act on:** [RUSTSEC-2026-0349](https://rustsec.org/advisories/RUSTSEC-2026-0349.html) lets a forged first reply push later connections down to a classical key exchange. Our lowest version of rustls is the one that fixes it, and [the shared tests](https://github.com/davidfowl/wirelab/issues/409) get a row for it.

## What did we turn down?

- **OpenSSL for Blood and Rattle.** C code would parse the peer's bytes. It took about twice the CPU of rustls for a handshake and three to four times the memory. It is the second choice, and the one to use where a certified module of it is required.
- **BoringSSL.** [Its own page](https://github.com/google/boringssl/blob/main/README.md) advises others not to depend on it.
- **ring below rustls.** It has no post-quantum key exchange.
- **Linux kernel TLS.** It could send a file without copying it. But the kernel had a run of memory bugs in this code, among them [CVE-2025-38471](https://nvd.nist.gov/vuln/detail/CVE-2025-38471) and [CVE-2026-31533](https://nvd.nist.gov/vuln/detail/CVE-2026-31533), and a program must still handle tickets and key updates [itself](https://docs.kernel.org/networking/tls.html). The kernel we test on does not have it, so we have no numbers.
- **Blood's `pkg/tls`, for now.** It has TLS 1.3 for both ends in Blood alone, and it is as fast as rustls at a handshake and at small messages. But [its notes](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/pkg/tls/README.md) call it an unaudited early pre-alpha, not for production. It has no resumption, no client certificates and no TLS 1.2. We put TLS behind an interface that it could fill after an audit.
- **s2n-tls and LibreSSL.** Not measured. Both are C, like OpenSSL.

## What did we try, and what not?

- **The Rattle client** passes the 43 cases, 54 more and [with many hosts](CLIENT-HOSTS.md#can-it-speak-https) 18. [Eleven altered builds](../evidence/check-client-tls.py) are caught. [How it links rustls](../src/tls/README.md#how-does-rattle-use-it). `AsyncClientPool` and `AsyncClientHosts` open TCP connections only, so they have no TLS yet.
- **The C# client** passes [the 43 cases](../conformance/tls), also as a Native AOT program, and [60 more](../tests/library/client_tls.py): every case of the [pool](CLIENT-POOL.md) again over TLS, and what may arrive on an idle connection, straight and through a CONNECT tunnel, with TLS 1.2 and 1.3. [With many hosts](CLIENT-HOSTS.md#can-it-speak-https) it passes 18 more. [Twenty altered builds](../evidence/check-client-tls.py) are each caught. Not tried: macOS, Windows, Arm, client certificates, and how long a ticket is kept.
- **The Blood client** passes the same 43 cases. Its two pools pass 55 and 47 more, and [with many hosts](CLIENT-HOSTS.md#can-it-speak-https) 19 and 21. [Sixteen altered builds](../evidence/check-client-tls.py) are caught. TLS is [a layer below the client](../src/tls/README.md#how-does-blood-use-it). The pool that holds no thread for a request cannot go through a tunnel, with or without TLS.
- What TLS costs these clients is not measured. [The numbers above](#what-does-it-cost) are for the libraries alone.
- **The same client on `SslStream`** passes the 43 cases, also as a Native AOT program, 58 more and 18 with many hosts. [Eleven altered builds](../evidence/check-client-tls.py) are caught.
- To measure, C# called rustls through [a small C file](../bench/tls/csharp/rustls.c) on Linux x64. It is not a library.
- `SslStream` on macOS or Windows, client certificates and OpenSSL 3.5 below .NET are not tried.
- [43 cases for a client](../conformance/tls) try bad certificates, old versions, slow handshakes and cut connections. Small clients on rustls, OpenSSL, `SslStream` and Go pass them. The cases for a server are still to come ([#409](https://github.com/davidfowl/wirelab/issues/409)).
