[Vigil](../README.md) / **Logic, proofs and vectors**

# Logic, proofs and vectors

## Can a spec hold real logic?

Yes. An implementation is somebody else's to write, in whatever language they choose. The spec is where the hard decisions are written down once and held to more invariants than a test suite would think to check.

[framing.vigil](../models/framing.vigil) writes two requests with bodies on one connection and delivers the bytes in two pieces, cut at every one of the 112 places: inside a header name, inside the blank line, inside a body, exactly between the requests. Where a message ends ([RFC 9112 §6](https://www.rfc-editor.org/rfc/rfc9112#section-6)) is written as functions:

```
fn after(text, marker) = slice(text, find(text, marker) + len(marker), len(text))
fn line(text) = slice(text, 0, find(text, "\r\n"))
fn head_len(buf) = if find(buf, "\r\n\r\n") < 0 then -1 else find(buf, "\r\n\r\n") + 4
fn body_len(head) = if find(head, "\r\ncontent-length: ") < 0 then 0 else if find(after(head, "\r\ncontent-length: "), "\r\ncontent-length: ") >= 0 then -1 else num(line(after(head, "\r\ncontent-length: ")))
fn whole(buf, head) = if not well_formed(head) then len(head) else if len(buf) < len(head) + body_len(head) then -1 else len(head) + body_len(head)
```

and the same run is held to five invariants at once:

```
order    replies_in_request_order: from sent to answered
finally  both_answered:            count(answered) == 2
finally  every_byte_accounted_for: consumed == len(request("/a", "hello")) + len(request("/b", "second body"))
finally  nothing_left_in_the_buffer: seen(left_over, 1, 0)
always   each_request_seen_whole:  forall n in answered_with: len(item(answered_with[n], 1)) == (if n == 1 then 5 else 11)
```

plus an assertion in the client that each reply carries its own request's target and body.

| Broken parser | Invariants it breaks |
| --- | --- |
| Throws away bytes read past the end of a request | Five: the second reply, both answered, every byte accounted for, nothing left over, replies in order |
| Uses the first request's body length for the next | Two: the reply's content, each request seen whole |
| Takes a body to be one byte short | Two: the reply's content, each request seen whole |

The first of those passes whenever the cut falls inside the first request, since nothing has been read ahead. Only the cuts beyond it show the mistake, which is why the spec tries them all.

What the language has for this:

| | |
| --- | --- |
| `fn NAME(params) = expr` | A function. It sees its parameters and shared state, changes nothing, and may call itself. |
| `if C then A else B` | A choice between two values |
| `forall x in M: expr`, `exists x in M: expr` | Every or some key of a map, item of a tuple, or number in `lo..hi` |
| `len`, `slice`, `find`, `num`, `str`, `item`, `+` | Text and tuples |
| `order NAME: from a to b` | For each first argument, the `b` marks come in the order of the `a` marks |

If a run reaches something that cannot be computed, such as a slice past the end of its text, that is a violation named `error` with its timeline, and the other runs go on.

## Can it prove a fact for every input?

For two kinds of fact, yes, and it says `proved` only for those.

A scenario covers the schedules it lists. A `prove` covers a whole domain. [lines.vigil](../models/lines.vigil) is about where a line ends: one byte at a time, deciding from the byte and whether a CR came before it. Nothing waits, so the file has no scenario.

**Every case.** A fact under `forall`s over finite domains is evaluated for each combination. Here the rule is written twice, once as the reader's decision and once as what any action must satisfy, and the two are shown to agree for each of 256 bytes, in both states, for each of four actions.

```
prove one_action_for_every_byte: forall b in 0..255: forall after in (false, true): forall action in 0..3: permitted(b, after, action) == (action == decide(b, after))
```

**By induction.** A machine has a start state and a step. The tool runs it from the start under every input until no new state appears. Every state that input of any length can reach has then been seen, so what they all keep holds for input of every length. Here the reader and a recogniser written from the grammar are fed the same bytes:

```
prove reader_matches_the_grammar by induction
  start  (("scan", 0), ("content", 0))
  input  b in 0..255
  step   (read(item(state, 0), b, line_limit), parse(item(state, 1), b, line_limit))
  keeps  same_place(item(state, 0), item(state, 1)) and held(item(state, 0)) == held(item(state, 1)) and held(item(state, 0)) <= line_limit
```

```
$ vigil check models/lines.vigil
ok   one_action_for_every_byte
     proved: every one of 2048 cases
ok   reader_matches_the_grammar
     proved by induction, for input of every length: 196 states, each under 256 inputs
ok   an_empty_line_is_cr_lf
     proved by induction, for input of every length: 4 states, each under 256 inputs
```

A mistake is a `mutant`, as in a scenario, and a proof that fails gives the input. For induction it is the shortest one:

```
$ vigil mutants models/lines.vigil
  one_too_many: a line may hold one byte more than its limit
    PASSES      proof one_action_for_every_byte
    caught by   proof reader_matches_the_grammar: after input 9 ×65 the state is (("scan", 65), ("no", 0)), and `keeps` is false
```

No test of a few short lines finds that one. It takes 65 bytes of content against a limit of 64, and the search reaches it because it does not stop until the states run out.

**What `proved` means, and what it does not.**

| It says | It does not say |
| --- | --- |
| The fact holds for every value of the domains written in the file | Anything for a value outside them. `line_limit` is 64 here. Another limit is another proof. |
| By induction: for input of every length, because the search closed | Anything when the states do not run out. Past its limit the result is `FAIL … not proved`, with how far it checked. |
| The functions in this file behave so | That a server's code does. A build is tied to a function by [its vectors](#can-an-implementations-tests-ask-the-spec), which for a finite domain can list every case. |

This covers a decision over a finite domain and a finite machine over unbounded input. It does not cover a fact about unbounded data, such as a sum over any history or a length of any size. A proof assistant does that with symbols where this tool counts. It also has a kernel that checks each step of a proof, and this tool's only check on itself is its tests.

## Can an implementation's tests ask the spec?

Yes, for a function that depends only on its arguments and policies. The file lists inputs, and `vectors` prints what the function returns for each.

```
vector body_len("POST /a HTTP/1.1\r\nhost: a\r\ncontent-length: 5x\r\n\r\n")
```

```
$ bin/vigil vectors models/framing.vigil --fn body_len
{"fn":"body_len","in":["POST /a HTTP/1.1\u000d\u000ahost: a\u000d\u000acontent-length: 5x\u000d\u000a\u000d\u000a"],"out":-1}
```

Each line is one JSON object, and the same file always gives the same bytes. A function that reads marks, pools, maps, variables or the clock is refused, because it has no one answer. Policies have the values of the first scenario, or of `--scenario N`.

[A test](https://github.com/davidfowl/wirelab/blob/main/tests/framing/vectors/run.py) sends the 12 heads for `body_len` to WireLab's C#, Blood and Rattle servers, and each reads the body the spec says or answers 400. It then alters every expected value, and each altered one fails. This checks 12 inputs. It proves nothing about others.
