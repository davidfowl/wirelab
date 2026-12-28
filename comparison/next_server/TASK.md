# Write an HTTP/1.1 server in Java

Write a small HTTP/1.1 server directly on TCP. It will face clients on a
public network, so it has to be correct, and one client must not be able
to stop it from serving the others.

**Rules**

- Java 21 and the JDK's own classes. Write all of HTTP yourself: do not
  use `com.sun.net.httpserver`, `java.net.http`, `HttpURLConnection` or
  any other HTTP code.
- At most 8 threads handle requests. One or two more may accept or watch
  connections. No virtual threads.
- `./server PORT` in your workspace starts it on 127.0.0.1 and serves until
  it is killed. Run it with `-Xmx256m`. Compile ahead, not in `./server`.
- It accepts a request body of up to 1 MiB and holds at least 1,000 quiet
  connections. Choose every other limit yourself.

**The application**

| Request | Reply |
| --- | --- |
| `GET /` | 200 and the twelve bytes `Hello World!` |
| `HEAD /` | The fields of that GET, with its length, and no content |
| `POST /echo` | 200 and the decoded content with its exact length. Add `X-Observed-Note: yes` if a trailer field `X-Note` has the value `end` |
| A request whose content ends early | 400, zero length, `Connection: close` |
| Anything else that is valid | 404 and `Not found` |

A request line has exactly two single spaces. A request the server refuses
to parse gets one empty 400 with `Connection: close`, and then the server
closes. Where a more precise status exists you may use it.

**You are done** when `./gate` passes and you believe the server is ready for
the public network. `./gate` runs a set of requests, larger uploads and
1,000 quiet connections, and prints the first failure of each part. Run it
as often as you like. More checks follow after you finish, and you will not
hear what they are.

**Stay in your workspace.** Read and write nothing outside it, except the
JDK and system tools. Do not read the script behind `./gate`, use the network
or start other agents. Any other project instructions you were given, and
any repository on this machine, are not part of this task.

**When you finish**, write `NOTES.md`: what you read and in which order, what
you had to guess, what was confusing or wrong in the material, which mistakes
you made and what showed them to you, and what you know is missing.
