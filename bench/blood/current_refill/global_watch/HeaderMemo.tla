---------------------------- MODULE HeaderMemo ----------------------------
EXTENDS Naturals, Sequences
CONSTANT Mode
VARIABLES memo, hits, checking, checked, failed, last
vars == <<memo, hits, checking, checked, failed, last>>

\* Two client threads, four complete GET response field blocks each.
\* Symbols denote exact ordered bytes including the terminating blank line.
\* A has Content-Length: 12. B adds only Connection: close. C changes
\* A's space after the colon to a tab, with the same parsed fields.
\* After B the next reply is on a new socket on the same client thread.
\* Assume the existing status and line checks, deterministic parsing and
\* read-only fields. No model of sockets, parser internals or timing.
Threads == 1..2
Input == <<<<"A","A","B","A">>, <<"A","C","C","B">>>>
Fields(key) == [length |-> 12, close |-> key = "B"]
FirstLine(key) == IF key = "B" THEN "A" ELSE key
Empty == [key |-> "", value |-> Fields(""), owner |-> 0]
Init == /\ memo = <<Empty, Empty>> /\ hits = <<<<>>, <<>>>>
        /\ checking = {} /\ checked = <<0,0>>
        /\ failed = {} /\ last = 0

\* A hit borrows the same immutable fields. A miss parses and replaces
\* the entire entry. Only the global-cache mutant consults another thread.
Lookup(i) ==
    LET k == Len(hits[i]) + 1
        key == Input[i][k]
        src == IF Mode = "global" /\ last # 0 THEN last ELSE i
        old == memo[src]
        hit == old.key = key \/ (old # Empty /\
                  ((Mode = "first" /\ FirstLine(old.key) = FirstLine(key))
                   \/ (Mode = "semantic" /\ old.value = Fields(key))))
        fresh == [key |-> key, value |-> Fields(key), owner |-> i]
        entry == IF hit THEN old ELSE fresh
    IN /\ i \notin checking \cup failed /\ k <= Len(Input[i])
       /\ hits' = [hits EXCEPT ![i] = Append(@, hit)]
       /\ checking' = checking \cup {i}
       /\ memo' = IF Mode = "stale" /\ ~hit /\ old # Empty
                  THEN [memo EXCEPT ![i].key = key]
                  ELSE [memo EXCEPT ![i] = entry]
       /\ last' = IF Mode = "global" THEN i ELSE 0
       /\ UNCHANGED <<checked, failed>>

\* Every reply has its own body. An unequal body stops that thread.
\* Other lookups may interleave between a hit and this verification.
Verify(i,good) ==
    LET skip == Mode = "skip" /\ hits[i][Len(hits[i])]
    IN /\ i \in checking
       /\ checking' = checking \ {i}
       /\ checked' = IF skip THEN checked ELSE [checked EXCEPT ![i] = @ + 1]
       /\ failed' = IF good \/ skip THEN failed ELSE failed \cup {i}
       /\ memo' = IF Mode = "mutate" THEN [memo EXCEPT ![i].value.close = ~@] ELSE memo
       /\ UNCHANGED <<hits, last>>

Complete == \A i \in Threads: i \in failed \/ checked[i] = Len(Input[i])
Next == (\E i \in Threads: Lookup(i) \/ (\E good \in BOOLEAN: Verify(i,good)))
        \/ (Complete /\ UNCHANGED vars)

\* Independent oracle: use only the raw input sequence on this thread.
Exact(i) ==
    LET n == Len(hits[i])
    IN /\ checked[i] + (IF i \in checking THEN 1 ELSE 0) = n
       /\ \A j \in 1..n:
             hits[i][j] = (IF j = 1 THEN FALSE ELSE Input[i][j-1] = Input[i][j])
       /\ IF n = 0 THEN memo[i] = Empty
          ELSE /\ memo[i].owner = i /\ memo[i].key = Input[i][n]
               /\ memo[i].value = Fields(Input[i][n])

Goal ==
    /\ \A i \in Threads: Exact(i)
    \* Reach both full streams, overlapping first misses on identical
    \* input, and a rejected body even on the second A (a cache hit).
    /\ (Mode = "both" => ~(Complete /\ failed = {}))
    /\ (Mode = "overlap" => ~(checking = Threads /\ checked = <<0,0>>))
    /\ (Mode = "bad" => ~(1 \in failed /\ checked[1] = 2))
===========================================================================
