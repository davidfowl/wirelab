# Caddy as an HTTP/1.1 reference

[Production sources](../comparison/README.md#production-server-sources) · [Advisory inventory](#advisory-inventory) · [Pinned revision](https://github.com/caddyserver/caddy/tree/5d7ae8cad6598afddddab8fe68dcae058d67b0d6)

Caddy [constructs a Go `http.Server`](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/app.go#L485-L497) and supplies the handler and limits. Count Go once when comparing parsers. Review Caddy separately for the policies it adds around reads, reverse proxying and shutdown. [W3Techs](https://w3techs.com/technologies/details/ws-caddy) reported Caddy on **1.2% of websites whose web server it could identify** on 25 December 2026. This survey cannot measure private deployments or reliably identify origins behind proxies.

We read the source and tests at `5d7ae8cad659`. We did not run the upstream tests or add Caddy to the [live conformance results](../comparison/kit). The examples below suggest checks for our own servers.

## How long should a progressing upload get?

A fixed 30-second budget for 16 MiB requires about 4.47 Mbit/s of body data. [Issue #101](https://github.com/davidfowl/wirelab/issues/101) asks how to support slower clients while bounding the time a request can occupy a slot.

Caddy [installs a reader around the request body](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/server.go#L644-L672). Its [deadline calculation](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/idletimeout.go#L67-L82) and [byte counter](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/idletimeout.go#L244-L266) distinguish three policies.

| Configuration | Next read deadline | Example to compare |
|---|---|---|
| Idle timeout | Current time plus the idle allowance | [A steady upload can outlast one idle interval](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/idletimeout_test.go#L93-L133) |
| Positive minimum rate | Original start plus the allowance plus time earned by bytes already read | [A sustained transfer at the configured rate](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/idletimeout_test.go#L608-L642) |
| Optional hard deadline | Earlier of the calculated deadline and the cap | [Short gaps still run into the total cap](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/idletimeout_test.go#L532-L566) |

For example, with a 2-second allowance and 1,000 bytes/s, reading 3,000 bytes earns a deadline 5 seconds after the start. A 4-second cap cuts it back to 4 seconds. Splitting the same 3,000 bytes into more reads earns no extra credit. These are illustrative values. Our servers now use [a rate of the second kind](../spec/TEARDOWN.md#how-long-may-an-upload-take), with the body size limit as the cap. The [phase clock](../lean/PhaseClock.lean) proves that splitting a read preserves the credit and that no body exceeds the cap.

## What survives a reload?

Caddy [creates a grace context](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/app.go#L756-L772) and [tracks prior configurations still shutting down](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/app.go#L870-L902). The [first test](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/app_test.go#L34-L72) pauses a response, reloads and starts final shutdown. Releasing the old handler lets the client finish reading. The [bounded variant](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/app_test.go#L74-L100) allows shutdown to return when grace expires, before releasing that handler.

For [our shutdown checks](../conformance#graceful-shutdown-adapter), keep three observations separate. Did the old handler finish? Did its client receive the complete response? Did the host drain before the deadline? [The Kestrel comparison](../comparison/kit#what-happened-on-the-active-connection) illustrates why one answer cannot stand in for another. Caddy adds a useful future case for [#10](https://github.com/davidfowl/wirelab/issues/10) where a request belongs to a previous configuration.

## When can a proxy publish trailers?

The [request wrapper](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/reverseproxy/reverseproxy.go#L1824-L1841) copies trailer values once when the body reader returns clean EOF. Closing the stream alone does not publish them. The [read error test](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/reverseproxy/request_trailers_test.go#L130-L155) checks cancellation and unexpected EOF. The [snapshot test](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/modules/caddyhttp/reverseproxy/request_trailers_test.go#L76-L127) checks that a later outbound mutation cannot change the original fields. Its fixture sets the request version to HTTP/2, so it supplies an API-level idea only. For HTTP/1.1 the corresponding wire check must parse the end of the chunked body and its complete trailer section ([RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1)).

## Advisory inventory

On 25 December 2026, the [project’s GitHub advisory feed](https://github.com/caddyserver/caddy/security/advisories) listed **30 published advisories**. Fifteen had distinct CVE IDs and 15 had no CVE ID in the feed. The table lists the assigned IDs, using the advisory publication date in UTC. Refresh from the [repository API](https://api.github.com/repos/caddyserver/caddy/security-advisories?per_page=100), following any pagination and retaining entries without CVE IDs when counting advisories.

| CVE record | Caddy advisory | Published |
|---|---|---|
| [CVE-2026-27585](https://www.cve.org/CVERecord?id=CVE-2026-27585) | [GHSA-4xrr-hq4w-6vf4](https://github.com/caddyserver/caddy/security/advisories/GHSA-4xrr-hq4w-6vf4) | 2026-02-23 |
| [CVE-2026-27586](https://www.cve.org/CVERecord?id=CVE-2026-27586) | [GHSA-hffm-g8v7-wrv7](https://github.com/caddyserver/caddy/security/advisories/GHSA-hffm-g8v7-wrv7) | 2026-02-23 |
| [CVE-2026-27587](https://www.cve.org/CVERecord?id=CVE-2026-27587) | [GHSA-g7pc-pc7g-h8jh](https://github.com/caddyserver/caddy/security/advisories/GHSA-g7pc-pc7g-h8jh) | 2026-02-23 |
| [CVE-2026-27588](https://www.cve.org/CVERecord?id=CVE-2026-27588) | [GHSA-x76f-jf84-rqj8](https://github.com/caddyserver/caddy/security/advisories/GHSA-x76f-jf84-rqj8) | 2026-02-23 |
| [CVE-2026-27589](https://www.cve.org/CVERecord?id=CVE-2026-27589) | [GHSA-879p-475x-rqh2](https://github.com/caddyserver/caddy/security/advisories/GHSA-879p-475x-rqh2) | 2026-02-23 |
| [CVE-2026-27590](https://www.cve.org/CVERecord?id=CVE-2026-27590) | [GHSA-5r3v-vc8m-m96g](https://github.com/caddyserver/caddy/security/advisories/GHSA-5r3v-vc8m-m96g) | 2026-02-23 |
| [CVE-2026-30851](https://www.cve.org/CVERecord?id=CVE-2026-30851) | [GHSA-7r4p-vjf4-gxv4](https://github.com/caddyserver/caddy/security/advisories/GHSA-7r4p-vjf4-gxv4) | 2026-03-06 |
| [CVE-2026-30852](https://www.cve.org/CVERecord?id=CVE-2026-30852) | [GHSA-m2w3-8f23-hxxf](https://github.com/caddyserver/caddy/security/advisories/GHSA-m2w3-8f23-hxxf) | 2026-03-06 |
| [CVE-2026-45135](https://www.cve.org/CVERecord?id=CVE-2026-45135) | [GHSA-m675-2p33-xv9g](https://github.com/caddyserver/caddy/security/advisories/GHSA-m675-2p33-xv9g) | 2026-05-13 |
| [CVE-2026-45692](https://www.cve.org/CVERecord?id=CVE-2026-45692) | [GHSA-x5w9-xh9r-mvfc](https://github.com/caddyserver/caddy/security/advisories/GHSA-x5w9-xh9r-mvfc) | 2026-05-13 |
| [CVE-2026-52844](https://www.cve.org/CVERecord?id=CVE-2026-52844) | [GHSA-qrp7-cvwr-j2c6](https://github.com/caddyserver/caddy/security/advisories/GHSA-qrp7-cvwr-j2c6) | 2026-06-08 |
| [CVE-2026-52845](https://www.cve.org/CVERecord?id=CVE-2026-52845) | [GHSA-f59h-q822-g45g](https://github.com/caddyserver/caddy/security/advisories/GHSA-f59h-q822-g45g) | 2026-06-08 |
| [CVE-2026-52846](https://www.cve.org/CVERecord?id=CVE-2026-52846) | [GHSA-vcc4-2c75-vc9v](https://github.com/caddyserver/caddy/security/advisories/GHSA-vcc4-2c75-vc9v) | 2026-06-08 |
| [CVE-2026-55458](https://www.cve.org/CVERecord?id=CVE-2026-55458) | [GHSA-8qx7-j2v2-x6q5](https://github.com/caddyserver/caddy/security/advisories/GHSA-8qx7-j2v2-x6q5) | 2026-10-13 |
| [CVE-2026-77281](https://www.cve.org/CVERecord?id=CVE-2026-77281) | [GHSA-j8px-rmrx-76h9](https://github.com/caddyserver/caddy/security/advisories/GHSA-j8px-rmrx-76h9) | 2026-07-10 |

This is a repository inventory. Applicability to HTTP/1.1, affected build versions, regression coverage and proofs remain unassessed. It does not increase the [selected case ledger](CASES.md). For a specific build, also check its Go toolchain and included modules against the [Go vulnerability database](https://pkg.go.dev/vuln/). Count shared dependencies only once.
