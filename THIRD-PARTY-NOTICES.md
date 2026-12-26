# Third-party notices

The [wire replay](comparison/replay/README.md) includes requests and expectations from five upstream test suites. Each case links to the source lines at the [pinned revision](evidence/sources.lock). The `adapted` field records changes to the request.

## Go

[Go replay data](comparison/replay/go/cases.json) and the [extractor](comparison/replay/go/extract.py) use tests from [golang/go at e580d345](https://github.com/golang/go/tree/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http). Of 202 cases, 133 use the original request bytes and 69 adapt the target, add a Host field or wrap a chunked body in a request.

| Source under `src/net/http` | Copyright notice |
|---|---|
| `http1_server_test.go` | Copyright 2026 The Go Authors. All rights reserved. |
| `internal/chunked_test.go` | Copyright 2011 The Go Authors. All rights reserved. |
| `readrequest_test.go` | Copyright 2010 The Go Authors. All rights reserved. |
| `request_test.go` | Copyright 2009 The Go Authors. All rights reserved. |
| `serve_test.go` | Copyright 2010 The Go Authors. All rights reserved. |

[Go license](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/LICENSE)

```text
Copyright 2009 The Go Authors.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are
met:

   * Redistributions of source code must retain the above copyright
notice, this list of conditions and the following disclaimer.
   * Redistributions in binary form must reproduce the above
copyright notice, this list of conditions and the following disclaimer
in the documentation and/or other materials provided with the
distribution.
   * Neither the name of Google LLC nor the names of its
contributors may be used to endorse or promote products derived from
this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## nginx-tests

[nginx replay data](comparison/replay/nginx/cases.json) and the [extractor](comparison/replay/nginx/extract.py) use 211 requests from the Perl tests in [nginx/nginx-tests at a4a6bbd1](https://github.com/nginx/nginx-tests/tree/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b). Another 172 entries adapt the target, line endings or both.

[nginx-tests license](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/LICENSE)

```text
/*
 * Copyright (C) 2008-2011 Maxim Dounin
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions
 * are met:
 * 1. Redistributions of source code must retain the above copyright
 *    notice, this list of conditions and the following disclaimer.
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 *
 * THIS SOFTWARE IS PROVIDED BY AUTHOR AND CONTRIBUTORS ``AS IS'' AND
 * ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
 * IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
 * ARE DISCLAIMED.  IN NO EVENT SHALL AUTHOR OR CONTRIBUTORS BE LIABLE
 * FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
 * DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS
 * OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
 * HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
 * LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
 * OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
 * SUCH DAMAGE.
 */
```

## ASP.NET Core

[Kestrel replay data](comparison/replay/kestrel/cases.json) and the [extractor](comparison/replay/kestrel/extract.py) use tests from [dotnet/aspnetcore at 68976ed6](https://github.com/dotnet/aspnetcore/tree/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel). Of 729 cases, 384 use the original request bytes and 345 adapt them.

[ASP.NET Core license](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/LICENSE.txt)

```text
The MIT License (MIT)

Copyright (c) .NET Foundation and Contributors

All rights reserved.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## llhttp

[llhttp replay data](comparison/replay/llhttp/cases.json) and the [extractor](comparison/replay/llhttp/extract.py) use tests from [nodejs/llhttp at 485eb19e](https://github.com/nodejs/llhttp/tree/485eb19ecd469c37e40e3d5ae444415c7c4b2eae/test/request). Of 262 cases, 164 use the original request bytes and 98 add a Host field.

[llhttp license](https://github.com/nodejs/llhttp/blob/485eb19ecd469c37e40e3d5ae444415c7c4b2eae/LICENSE)

```text
MIT License

Copyright © 2018 Fedor Indutny

Permission is hereby granted, free of charge, to any person obtaining a
copy of this software and associated documentation files (the
"Software"), to deal in the Software without restriction, including
without limitation the rights to use, copy, modify, merge, publish,
distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the
following conditions:

The above copyright notice and this permission notice shall be included
in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN
NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE
USE OR OTHER DEALINGS IN THE SOFTWARE.
```

## h11

[h11 replay data](comparison/replay/h11/cases.json) and the [extractor](comparison/replay/h11/extract.py) use tests from [python-hyper/h11 at db194cfc](https://github.com/python-hyper/h11/tree/db194cfc436a6f803cc5f0640029f5453d025f0e/h11/tests). Of 63 cases, 32 use the original request bytes and 31 adapt them.

[h11 license](https://github.com/python-hyper/h11/blob/db194cfc436a6f803cc5f0640029f5453d025f0e/LICENSE.txt)

```text
The MIT License (MIT)

Copyright (c) 2016 Nathaniel J. Smith <njs@pobox.com> and other contributors

Permission is hereby granted, free of charge, to any person obtaining
a copy of this software and associated documentation files (the
"Software"), to deal in the Software without restriction, including
without limitation the rights to use, copy, modify, merge, publish,
distribute, sublicense, and/or sell copies of the Software, and to
permit persons to whom the Software is furnished to do so, subject to
the following conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE
LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION
OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION
WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```

## IETF standards

The [requirements matrix](evidence/RFC9112.md#how-this-is-checked) quotes [RFC 9110, HTTP Semantics](https://www.rfc-editor.org/rfc/rfc9110) and [RFC 9112, HTTP/1.1](https://www.rfc-editor.org/rfc/rfc9112), both published in June 2022. It records the XML source hashes and how to check the quotations. The project supplies the implementation decisions and test references.

Copyright (c) 2022 IETF Trust and the persons identified as the document authors. All rights reserved.

See each RFC's copyright notice and the [IETF Trust Legal Provisions](https://trustee.ietf.org/license-info/) in effect on its publication date.
