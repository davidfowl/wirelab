[Conformance](../README.md) / **TLS**

# What should an HTTP/1.1 client do with TLS?

[cases.py](cases.py) has 43 answers. Each case is a server: which certificate it shows, what it speaks, how its bytes arrive and how it ends. Each says whether the client must get the **whole** reply, **refuse** before it sends a request, or see that the reply was **cut**, and which rule says so. The policy is [ours](../../spec/TLS.md#which-policy), from [RFC 9325](https://www.rfc-editor.org/rfc/rfc9325).

```sh
python3 -m conformance.tls.run -- YOUR-CLIENT      # about 3 seconds
python3 -m conformance.tls.check                   # the kit checks itself
```

It needs Python 3 and the `openssl` program. The client is started once for each case with a port, a host name, a file of trusted certificates and the seconds it has for the handshake. Its last line says `whole N`, `cut` or `refused`. [run.py](run.py) has the details.

**We do not take the client's word.** When it must refuse, the server also checks that no request came. It checks the server name and the protocol that the client asked for, too.

| Client | Library | Cases passed |
| --- | --- | --- |
| [client.py](client.py) | Python with OpenSSL | 43 |
| [go](go/main.go) | `crypto/tls` of Go 1.27 | 43 |
| [csharp](csharp/Program.cs) | `SslStream` of .NET 11 | 43 |
| [rust](rust/src/main.rs) | rustls 0.23 with aws-lc, [the library we chose](../../spec/TLS.md) | 43 |
| [Our C# client](../../src/csharp/ClientTls.cs) | The same rustls, or [`SslStream`](../../src/csharp/SystemTls.cs) | 43 |
| [Our Blood client](../../src/tls/blood/tls.blood) | The same rustls | 43 |
| [Our Rattle client](../../src/rattle/tls/src/lib.rs), with the option | The same rustls | 43 |

The first four are small clients made for the kit.

## What did each library need from us?

rustls needed only a deadline and the protocol name. The others also needed this:

- **OpenSSL, through Python:** say that a cut is an error (`suppress_ragged_eofs`), choose the cipher suites and ignore a name that is only in the subject.
- **`SslStream`:** the same three. It [reports a cut as an end](../../spec/TLS.md#can-it-tell-an-end-from-a-cut), so a stream below it has to look. The client looks at the size of an RSA key itself. On Linux it lets OpenSSL compare the name, and [that falls back to the subject](https://docs.openssl.org/3.0/man3/X509_check_host/) if the certificate has no other name.
- **Go:** [RSA keys from 1024 bits](https://go.dev/pkg/crypto/rsa#hdr-Minimum_key_size) are allowed, so the client looks at the size. A cut between two records [counts as an end](https://github.com/golang/go/blob/go1.27.5/src/crypto/tls/conn.go#L627-L632), on purpose. A connection below it has to look.

## Does it notice a mistake?

`verify.sh` runs the kit. [check.py](check.py) runs nine careless clients, and each must fail exactly the cases that are there for it. One takes any certificate and fails 16. One takes a cut for an end and fails 2. That also shows that a case is not refused because our server is wrong: apart from the four where the server falls silent or resets, some careless client gets its request through every case that must be refused.

[certificates.py](certificates.py) makes new certificates and keys for each run. None is in Git.

## What is missing?

- What a server must do with a client.
- Resumption, client certificates and renegotiation.
- Our HTTP/1.1 cases over TLS, and each of our clients with each of our servers.
- The published vulnerabilities that apply.
- `verify.sh` runs our own client and those on Python and .NET. The ones on Go and Rust were run by hand.

[#409](https://github.com/davidfowl/wirelab/issues/409) has the list.
