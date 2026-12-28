# Who pays for the reader after a visit?

[The one-neighbor build](../follow/) discards an empty BufReader at
every handoff. A returning bare socket allocates another 8 KiB reader.
[Keeping 512 bytes for every connection](../../scale/rattle_watches/)
raised idle memory and had mixed large-body results. Try 2 KiB only
when a previous request has been served and a bare socket returns.

Preserve every unread byte on its original socket. Only the small
reader can stay at an empty boundary. Keep the default capacity for
first use and preserve both room and worker handoffs. Expect less
work on frequent reuses at a higher memory floor on previously active
connections. Check both costs and include large bodies. No change to
shipping code, diagnostics, scheduling, admission or timeouts.
