# Which response can change the protocol?

Give the client the same two fields in four situations. Hold the protocol
name, version and connection option constant. Change only the request
intent and status. The table describes the direct client's local API.

| Client path | 200 with Upgrade | 101 with Upgrade |
|---|---|---|
| Ordinary HEAD or GET | Process the HTTP response, preserve the next reply | Reject the unsolicited switch and close |
| Requested fixture/1 | Report refusal to the handoff caller | Transfer the suffix after the final LF |

This assumes valid fields, a matching protocol, no close signal and
successful earlier checks. [CONNECT is separate](../spec/HANDOFF.md).
The ordinary path can receive a 200 advertisement on a persistent
connection. An application expecting a switch could expose the ordinary
response through its API. Our handoff command closes instead.

## Two historical distinctions

* [Envoy's advisory for CVE-2024-23326](https://github.com/envoyproxy/envoy/security/advisories/GHSA-vcf8-7238-v74c)
  describes a 200 response being treated as an upgrade. [RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8)
  expressly allows advertisements on other responses. The implementation
  obligation is to check the status before changing ownership. The
  [C# branch proof](../lean/SwitchIL.lean) already included status in
  the exact success condition. A separate changed build broadens the
  status tests for both field interpretation and commitment.
* [The Erlang Ecosystem Foundation record for CVE-2026-43974](https://cna.erlef.org/cves/CVE-2026-43974.html)
  describes Gun accepting an unsolicited switch. [§15.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2.2)
  describes agreement to a client request. This is a different missing
  precondition in a local model. A correct check inside AcceptSwitch says
  nothing about an ordinary call to Head. We added [OrdinaryIL](../lean/OrdinaryIL.lean)
  for the latter. Given normal return from the status parser it checks
  that the Release C# code stores and reloads the same status and throws
  at this guard exactly on 101. [Reflection](../verification/ordinary_path.py)
  supplies the instruction boundaries and tokens. Correct parsing,
  dispatch to this method, exception handling and socket closure remain
  assumptions or live checks.

These are implementation obligations derived from existing protocol
semantics. The extra local policy is how to report refusal and discard
pending work. Neither case establishes a missing RFC rule, a patch
verification, or a measured change in security. We have no proxy proof.

## Reproduce

Run the following after building the three direct targets and the .NET
inspector. The listener uses port 18093 exclusively.

```sh
source env.sh
python -m tests.client.switch_intent
python evidence/check-intent.py
bash evidence/check-antt.sh
python evidence/case_index.py --check
python evidence/check-switch-screen.py
```

[Socket tests](../tests/client/switch_intent.py) include HEAD, GET, an optional 103,
a matching-looking 101 and a valid successor. A changed ordinary guard
compares with 102. This tests accidental treatment of 101 as an interim
response. It does not reproduce Gun's behavior. [AnTT](../antt/src/Lib.antt)
models arbitrary prefixes of notices, a well-formed nomination, classified
layers and a completed 200 or 101. Its remainHTTP result describes the
protocol, independently of whether an API keeps that connection open.
[Results](intent.log) cover the local proofs and deliberate changes.
Native Rattle program verification remains open.

## How the sample changed

[The supplemental screen](switch_screen.py) reread the pinned CVE Program
archive with `python evidence/switch_screen.py ../scratch/cves.zip`.
It examines titles and English CNA descriptions separately. CONNECT
uses uppercase to reduce unrelated matches. The three other expressions
ignore case. The [raw index](switch-screen.json) pins each matching
record by digest. [Counts](switch-screen.log) audit overlap with the
original 1,306 candidates. Of 115 matches, 19 overlapped and 96 were
additional. The union is 1,402. The four overlapping signals matched
8, 11, 56 and 46 records respectively.

We selected two records from the eight that mention a switch or 101.
Envoy was in the earlier screen. Gun was missed. The selection criterion
was direct relevance to the status and intent axes above. The remaining
matches include different protocols, application extensions, resource
limits and unrelated uses of the terms. They await individual review.
This second screen is also incomplete. A description can omit the
handshake, use other terminology or discuss a product without naming HTTP.

The [fresh Release build](intent-compiled.log) ran the prefix of
`verification/prove.sh` through the empty-stream control in an isolated copy.
All 443 staged inputs retained their original digests. The [full AnTT
log](antt-intent.log) records 185 declarations without holes and 28
rejected changes. The [walkthrough check](walkthrough.log) exercises the
four cells on page 32 at desktop and mobile widths.
