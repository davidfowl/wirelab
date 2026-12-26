# Which Kestrel and h11 CVEs would our servers have met?

Part of [#73](https://github.com/davidfowl/wirelab/issues/73) and [#7](https://github.com/davidfowl/wirelab/issues/7). The [case ledger](../CASES.md) holds the 24 records we track. This file is a wider list. It adds nothing to the 24.

The list has **7 records**: 6 for Kestrel and 1 for h11. **5 apply** to a server like ours, fully or partly. 1 does not. 1 cannot be judged, because I do not know its cause. 3 are already among the 24. **None of the rows that apply is without a test**, so this screen opened no issue.

The list is short for two reasons. Most ASP.NET Core records concern HTTP/2, HTTP/3, IIS or application code. And I kept only the Kestrel ids I was sure of.

## What was checked and what was not

- Our servers have no proxying, no HTTP/2 and no TLS. Records about those are left out.
- Kestrel has no CVE list in its source tree. Every Kestrel id, year and description here is **from memory, not confirmed**. Microsoft's advisories often give no cause. Where I say what went wrong, that is my recollection of the advisory or of the fix.
- The h11 record is named in [`docs/source/changes.rst`](https://github.com/python-hyper/h11/blob/db194cfc436a6f803cc5f0640029f5453d025f0e/docs/source/changes.rst) at the pinned commit, by its GitHub advisory id. I read every entry in that file. It names no other security fix.
- cve.org, NVD and MSRC could not be reached from here. No record text was read there. The GitHub API for the two upstream projects was not available either, so I read no commit history and no advisory page.
- "Read" means I read that code or test at the pinned commit. I ran no upstream test.
- I read our tests to find coverage. I did not run them for this file. A test named here shows a related rule on our servers. It does not show that we reproduced the original bug.
- The aspnetcore tree was checked out in part: `src/Servers/Kestrel/Core`, `src/Servers/Kestrel/shared` and `src/Servers/Kestrel/test/InMemory.FunctionalTests`. h11 was checked out whole.
- The Kestrel list is probably incomplete. Several ASP.NET Core denial of service records have advisories too vague for me to place, and I left those out.

## Kestrel

Pinned at [`68976ed`](https://github.com/dotnet/aspnetcore/tree/68976ed62489d225a03ed0e267f56ad306d1e267).

| CVE | Year | What went wrong | Applies to our servers | Rule and test here | Upstream fix at the pin |
|---|---|---|---|---|---|
| [CVE-2018-0787](https://www.cve.org/CVERecord?id=CVE-2018-0787) | 2018 | Kestrel passed a malformed `Host` value on to the application. An application that built links from it, such as a password reset link, could be made to send a link to the wrong site. From memory, not confirmed. | Partly. Our servers check `Host`. They build no links from it. | A missing, repeated or malformed `Host` is a 400 and the connection closes. [authority](../../tests/framing/authority.py), described in [TARGETS](../../spec/TARGETS.md). | [Http1Connection.cs L711-L744](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1Connection.cs#L711-L744) and [HttpUtilities.cs L491](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Infrastructure/HttpUtilities.cs#L491). Tests at [BadHttpRequestTests.cs L129-L156](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/BadHttpRequestTests.cs#L129-L156) and [HttpUtilitiesTest.cs L193-L244](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpUtilitiesTest.cs#L193-L244). Read, not run. I cannot confirm this is the code the fix added. |
| [CVE-2018-8409](https://www.cve.org/CVERecord?id=CVE-2018-8409) | 2018 | A denial of service in `System.IO.Pipelines`, the buffer library under Kestrel. The advisory gave no cause that I recall. From memory, not confirmed. | No. None of our servers uses that library. The general rule, bounded buffers, is covered by the head and body limits. | Not needed. | Not located. The library is outside the folders I checked out. |
| [CVE-2021-31957](https://www.cve.org/CVERecord?id=CVE-2021-31957) | 2021 | A denial of service when a client disconnected at a bad moment. The advisory said only that client disconnects were handled wrongly. I do not know which protocol or which code. From memory, not confirmed. | Partly. Our servers must release everything when a client leaves early. The cause is not known, so the match is loose. | A cut at every byte of a request head gets silence or a 400, never a hang: [head_eof_checks](../../tests/server/head_eof_checks.py). A cut at every byte of a chunked upload is a 400 and close: [interrupted_checks](../../tests/streaming/interrupted_checks.py). After many clients come and go the process holds no extra descriptors: [idle_slots](../../tests/library/idle_slots.py). | Not located. |
| [CVE-2023-38180](https://www.cve.org/CVERecord?id=CVE-2023-38180) | 2023 | When Kestrel decided a client was hostile and tried to drop it, the connection sometimes stayed open. The client could keep using server resources. From memory, not confirmed. I do not know whether the path was HTTP/1.1 or HTTP/2. | Yes, as a rule. When a server decides to close, the client must not be able to keep the connection open. | After a reply with `Connection: close`, the server closes even if the client keeps sending. The wait is 100 ms and more input does not extend it: [teardown](../../tests/library/teardown.py). Head and body deadlines are absolute: [deadlines](../../tests/library/deadlines.py). A client that stops reading does not hold the others: [pipeline_pressure](../../tests/library/pipeline_pressure.py). | Not located. |
| [CVE-2025-55315](https://www.cve.org/CVERecord?id=CVE-2025-55315) | 2025 | Request smuggling. As I recall the fix, Kestrel skipped a chunk extension by searching for CR LF and accepted a lone LF inside it. A proxy that ends the line at the lone LF sees a different message. From memory, not confirmed. | Yes. | Already one of the 24, with no test linked in [CVE-TESTS](../CVE-TESTS.md). If my recollection is right, the rule is covered: every byte value inside an extension is checked against the RFC grammar, and a lone CR or LF is a 400. [extension_checks](../../tests/framing/extension_checks.py) and [line_checks](../../tests/framing/line_checks.py). | [ChunkedExtensionParser.cs L61-L245](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/ChunkedExtensionParser.cs#L61-L245) now parses extensions byte by byte and accepts only CR LF at the end, at [L226-L236](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/ChunkedExtensionParser.cs#L226-L236). The test is [RejectsInvalidChunkExtensions](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/ChunkedRequestTests.cs#L23-L59). Read, not run. This parser is stricter than the fix I remember, so it may be later work. |
| [CVE-2026-88092](https://www.cve.org/CVERecord?id=CVE-2026-88092) | 2026 | Not known. The ledger says only "inconsistent interpretation". I have no recollection of this record and could not read the advisory. | Cannot tell. | Already one of the 24, with no test linked. Nothing to add. See the note below for two recent Kestrel changes that may or may not be related. | Not located. |

### Two recent changes in the pinned Kestrel

The pinned source has two strict checks that I did not know before reading it. I cannot tie either to a CVE. They are recorded here because they are the kind of change a smuggling fix makes.

- **Chunk extensions are refused by default.** A chunk size line with an extension is a 400 unless the switch `Microsoft.AspNetCore.Server.Kestrel.EnableChunkedExtensions` is set. See [Http1ChunkedEncodingMessageBody.cs L343-L364](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1ChunkedEncodingMessageBody.cs#L343-L364) and [KestrelServerOptions.cs L51](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerOptions.cs#L51). The test is [Http1Connection_ChunkedExtensionRejected_LogsDetails](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/KestrelMetricsTests.cs#L620-L650). Read, not run. Our servers accept a well-formed extension and ignore it. That is a deliberate difference today. [extension_checks](../../tests/framing/extension_checks.py) shows which extensions we accept.
- **A `#` in the request target is refused.** See [Http1Connection.cs L429-L432](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1Connection.cs#L429-L432). The test data is at [HttpParsingData.cs L557-L558](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/shared/test/HttpParsingData.cs#L557-L558). Read, not run. All three of our servers refuse it too. [authority](../../tests/framing/authority.py) sends `/a#b` and expects a 400.

## h11

Pinned at [`db194cf`](https://github.com/python-hyper/h11/tree/db194cfc436a6f803cc5f0640029f5453d025f0e).

| CVE | Year | What went wrong | Applies to our servers | Rule and test here | Upstream fix at the pin |
|---|---|---|---|---|---|
| [CVE-2025-43859](https://www.cve.org/CVERecord?id=CVE-2025-43859) | 2025 | After the data of a chunk, h11 dropped the next two bytes without checking that they were CR LF. A proxy that reads to the next line break instead of counting bytes sees a different body. The changelog names the advisory GHSA-vqfr-h8mv-ghfj. The CVE id is from the ledger. | Yes. | Already one of the 24. See [CVE-TESTS](../CVE-TESTS.md). | [_readers.py L162-L172](https://github.com/python-hyper/h11/blob/db194cfc436a6f803cc5f0640029f5453d025f0e/h11/_readers.py#L162-L172) compares the two bytes with CR LF, also when they arrive one at a time. The test is at [test_io.py L462-L473](https://github.com/python-hyper/h11/blob/db194cfc436a6f803cc5f0640029f5453d025f0e/h11/tests/test_io.py#L462-L473). Read, not run. |

What this adds to the ledger row: the fix and its test are now cited, and the changelog confirms the cause. Kestrel has the same check at [Http1ChunkedEncodingMessageBody.cs L450-L476](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1ChunkedEncodingMessageBody.cs#L450-L476). Read, not run.

## Left out

These are named so the next reader does not search for them again. All ids are from memory and not confirmed.

- **Kestrel, HTTP/2 or HTTP/3:** CVE-2022-21986, CVE-2023-44487, CVE-2024-35264, CVE-2024-38229.
- **IIS, the ASP.NET Core Module or HTTP.sys:** CVE-2018-0808, CVE-2023-36038, CVE-2024-38168.
- **Cookie parsing and WebSocket frames, above the HTTP/1.1 server:** CVE-2020-1045, CVE-2021-26423.
- **h11:** the changelog has two hardening entries with no CVE. Version 0.9.0 began to check request targets for invalid bytes. Version 0.15.0 refuses a `Content-Length` of 21 digits or more before parsing it. On our servers a `Content-Length` of 18446744073709551616, one more than 64 bits hold, is refused in [length_checks](../../tests/framing/length_checks.py).

## What the screen found

No new gap. The rows that apply map to tests we already have: the `Host` checks, the byte-by-byte chunk extension test, the chunk delimiter test and the close and deadline tests.

**Since this screen (#74):** the pinned Kestrel source shows the fix for CVE-2025-55315. It refuses every chunk extension unless a switch is set, and parses them strictly with it. All three of our servers now refuse every extension too, and [cve_public.py](../../tests/library/cve_public.py) sends the 19 inputs of Kestrel's own tests. For CVE-2026-88092 we found no stated cause. The pinned source has one more smuggling fix behind a switch, closing after a request with both a length and `chunked`, and we tied that rule to the record as our reading. We refuse such a request. What follows was written before that.

Two things remain open, and neither is a missing test. The causes of CVE-2025-55315 and CVE-2026-88092 are still unconfirmed. Someone with access to the Microsoft advisories and the aspnetcore commit history should check my recollection of the first and find the cause of the second. Until then the ledger rows should stay as they are.

The pinned Kestrel now refuses all chunk extensions by default, and we accept valid ones. That is a difference in policy to decide on, not a bug.

No record here may join the 24 until its test exists and fails on an altered build.
