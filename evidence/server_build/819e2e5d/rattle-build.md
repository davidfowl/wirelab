# Native Rattle build inputs

Use checkout 819e2e5d66ccda912ffbd5668a054c409a16862b on Linux x86-64 with
Bazel 9.3.1, the repository's module lock and the local override for Rattle
at 3237c1496bb7566637d2bacf51c67d8c984d4e56. Native compiler SHA-256
f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0.
The lock file SHA-256 is d27c0baad0207070a6e24a86d7eca7ea514d02cc7938c37bd2981ca037b10665.

Two fresh archives used distinct Bazel output roots and cached repository
downloads. Each used this query from src/rattle.

```bash
bazel --output_user_root="$tmp/bazel" --batch aquery \
  --lockfile_mode=error --repository_cache="$cache/cache/repos" \
  --repository_disable_download --output=jsonproto --include_artifacts=true \
  ':proxied + :wire + :hello + :activation + :store + :client_example + :handler_checks + :duplex_progress + //declaration:declaration + //outbound:outbound + :http11 + //grant:grant + //lines:lines + //framing:framing + //chain:chain + //upgrade:upgrade + //reset:reset + //clock:clock'
```

The two query results passed evidence/check-rattle-plan.py. The only
differences were 16 SourceSymlinkManifest and SymlinkTree action keys.
Filtering actions in returned order to mnemonics beginning with Rattle
gave 206 identical records. Their SHA-256 after
`json.dumps(actions, sort_keys=True, separators=(',', ':')).encode()` was
7229b2fa1ddf97edbe514264904c14f4106ca50f75c8d749b44ee8d58c3b965a.

Two separate build directories used the first graph's argument vectors and
environment entries. Both used a cached compiler, standard library and
checked logic. For clock, lines, upgrade, framing, declaration, chain, reset,
grant and outbound, the first build used cached outputs after comparing source,
module and lock. The second rebuilt these from the archive by replaying
Interface, Bodies, Contracts, Theorem and Typing. Ten files per component
were compared (rti, rtc, rtb, rtg, contracts, theorem, typing, contracts.below,
contracts.layouts and contracts.records). All 90 of 90 matched byte-for-byte.
Both builds replayed the five
stages for http11 then Bodies, Theorem, Verdict and Publish for hello, store,
handler_checks and client_example. Only the first build published proxied and wire.
The second was deliberately stopped after the fourth target to free CPU for
server testing. No Rust fallback.

For an independent source build use the pinned module and run
`bazel build --lockfile_mode=error :hello :store :handler_checks :client_example :proxied :wire`
in each clean archive. Compare all six executables to their respective verdicts
and to one another across roots. Then run the project server build checker
against those roots. This separate full Bazel build is outside the local replay.
