[Production comparison](../README.md) / **Forward proxies**

# Do our clients work behind a company proxy?

Yes, with Squid, Apache httpd and Tinyproxy, open or with a login. The first run said no: our clients could not open a tunnel through Apache or Tinyproxy.

Each client connects to the proxy through a recorder, which keeps what the client sent. Two scripted origins keep what the proxy sent on. The client asks for something from each origin on **one connection to the proxy**.

| Checked | C#, Blood and Rattle |
| --- | --- |
| GET, HEAD, POST | The proxy gets the whole `http://` target. Each origin gets a plain path with its own `Host`, and the body as sent. |
| No login, or a wrong one | The caller sees the refusal and its `Proxy-Authenticate`. Nothing reaches the origin. The connection stays usable where the proxy keeps it. |
| `Proxy-Authorization` | The proxy lets the request through and the origin never sees the password. |
| `Authorization` for the origin | It reaches the origin. |
| CONNECT, open and with a login | The tunnel opens and carries bytes both ways. A 407 comes back with its fields. |

All three clients gave the same result in all 13 cases with every proxy. [All 117 rows](results.csv), the same in three runs with rustc builds and once with the native Rattle build. Squid 6.14, Apache 2.4.58 and Tinyproxy 1.11.1, as Ubuntu 24.04 packages them.

## What did it find?

**Our clients refused HTTP/1.0 replies.** Apache answers CONNECT with [`HTTP/1.0 200 Connection Established`](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/proxy/mod_proxy_connect.c#L359), and so does Tinyproxy, which also sends its 407 that way. All three clients gave up. They now [read such a reply and then close](../../spec/START-LINES.md#http10-replies) ([#398](https://github.com/davidfowl/wirelab/issues/398)).

## What do the proxies do differently?

- **`OPTIONS *`** reaches the origin as `OPTIONS /` through all three. [RFC 9112 §3.2.4](https://www.rfc-editor.org/rfc/rfc9112#section-3.2.4) asks the last proxy to send the asterisk. Do not rely on it.
- **Tinyproxy closes after every reply** without saying `Connection: close`. A second request on that connection fails, so open one for each request or set `Close`.
- **Tinyproxy answers a wrong password with 401**, not 407.
- **Tinyproxy refuses an upload without reading it.** Its close then arrives as a reset. The 407 has no length, so nothing shows that it is complete, and the clients report a failed request instead. Send the login with the first upload.

## Run it

```sh
source env.sh
apt-get install --no-install-recommends squid tinyproxy-bin apache2-bin
# Build tests/library for all three first. Set RATTLE_CHECKS to use a rustc build.
python -m comparison.forward_proxies.run | diff comparison/forward_proxies/results.csv -
```

`verify.sh` does not run this, because it needs the proxies installed. The rules it led to have [wire tests](../../tests/library/client_shared.py) and [altered builds](../../evidence/check-client-reuse.py) that it does run.

**What this does not show.** Each proxy ran with one configuration over loopback, with small bodies and Basic logins. TLS to the proxy, Digest, Negotiate, chains of proxies and caching were not used.
