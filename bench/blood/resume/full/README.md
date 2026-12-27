# Does a full partial head need a second block to wait?

[#291](https://github.com/davidfowl/wirelab/issues/291) · [Previous listener](../lazy/)

## Expected behavior

RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines message syntax and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires ordered replies. Keep the exact bytes, line start, one
head deadline, slot and handoff limits from §648. A partial head
filling a 4 or 8 KiB block should keep that block if no more bytes
have arrived. On progress append every received byte once. On EOF
use the original truncated-head path. Count extra receives, heap
charges and peak retained capacity separately. Keep the strict
one-second prompt check. Disposable builds only.
