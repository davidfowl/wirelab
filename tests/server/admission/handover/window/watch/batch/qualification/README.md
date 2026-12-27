# Can the refill watcher pass the public Blood checks?

## Expected behavior before the run

RFC 9112 §9.5 permits asynchronous close. Our stricter [local policy](../../../../../../../../spec/CONNECTIONS.md)
requires progress without cutting a busy request. Preserve the existing
one-second admission and no-loss checks. The [candidate](../build.py)
changes retirement and refill on a full listener. Its 600 ms protection
after a handover and its 64-attempt ceiling must coexist with all ordinary
public listener behavior.

Check the actual example, store and public adapter in a disposable
copy. Require the whole portable servers-only run to pass. Keep
capacity tests with eight explicit places, then separately test
the default 512 connections with eight workers. A complete response
and another request on the same socket establish progress and reuse.
A completed handshake alone says nothing about availability.
Keep every failure and separate an unchanged-policy failure from a
failure introduced by the candidate. Keep deliberately altered builds
out of the ordinary results.
