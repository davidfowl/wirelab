--------------------------- MODULE DrainScratch ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES pc, owner, waited, reads, result, length, capacity, mismatch
vars == <<pc, owner, waited, reads, result, length, capacity, mismatch>>

\* RFC 9112 §9.6, local sweep policy. One worker (put_back) and one
\* watch (event or clock) each have one closing guest in the same room.
\* Model only the sweep portion of the table critical section. "again"
\* means park AND request another turn, not that the turn will run.
Callers == 1..2
Block == 8192
Quota == 16
Active == {i \in Callers: pc[i] \in {"recv", "clear", "decide"}}
Init == /\ pc = <<"ready", "ready">> /\ owner = 0 /\ waited = 0
        /\ length = 0 /\ capacity = 0 /\ reads = 0
        /\ result = "none" /\ mismatch = FALSE

\* Remember a contended attempt while the other caller has live bytes.
Wait(i) ==
    /\ pc[i] = "ready" /\ length > 0 /\ owner # 0
    /\ pc' = [pc EXCEPT ![i] = "waiting"] /\ waited' = i
    /\ UNCHANGED <<owner, reads, result, length, capacity, mismatch>>

Enter(i) ==
    /\ pc[i] \in {"ready", "waiting"}
    /\ owner = 0 \/ (Mode = "outside" /\ pc[i] = "waiting")
    /\ pc' = [pc EXCEPT ![i] = "recv"]
    /\ owner' = IF owner = 0 THEN i ELSE owner
    /\ reads' = 0 /\ result' = "none"
    /\ UNCHANGED <<waited, length, capacity, mismatch>>

\* Short or full positive read, zero (EOF), WouldBlock or other error.
\* A growth allocation may exceed the block. Only retained capacity is
\* bounded. The two lengths and two growth sizes represent classes,
\* not an allocator, connection contents, timeouts or the socket itself.
Receive(i) ==
    /\ pc[i] = "recv"
    /\ result' \in {"data", "EOF", "WouldBlock", "error"}
    /\ IF result' = "data" THEN length' \in {1, Block} ELSE length' = 0
    \* recv_upto can grow an empty buffer before discovering EOF.
    /\ capacity' \in IF result' = "data" THEN {Block, Block + 1}
                     ELSE {capacity, Block, Block + 1}
    /\ reads' = reads + 1 /\ pc' = [pc EXCEPT ![i] = "clear"]
    /\ UNCHANGED <<owner, waited, mismatch>>

\* drain_scratch.reuse clears AFTER each receive, before inspecting the
\* outcome. With lazy empty initialization this covers the next entry.
Clear(i) ==
    /\ pc[i] = "clear"
    /\ length' = IF Mode = "dirty" THEN length ELSE 0
    /\ capacity' = IF capacity > Block /\ Mode # "retain" THEN 0 ELSE capacity
    /\ pc' = [pc EXCEPT ![i] = "decide"]
    /\ UNCHANGED <<owner, waited, reads, result, mismatch>>

Expected ==
    CASE result = "WouldBlock" -> "park"
      [] result = "data" -> IF reads = Quota THEN "again" ELSE "recv"
      [] OTHER -> "vacate"

Decide(i) ==
    LET next == IF result = "WouldBlock" /\ Mode # "early" THEN "park"
                ELSE IF result # "data" THEN "vacate"
                ELSE IF reads < Quota \/ Mode = "overread" THEN "recv"
                ELSE IF Mode = "lost" THEN "park" ELSE "again"
    IN /\ pc[i] = "decide"
       /\ pc' = [pc EXCEPT ![i] = next]
       /\ owner' = IF next = "recv" THEN owner ELSE 0
       /\ mismatch' = (next # Expected)
       /\ UNCHANGED <<waited, reads, result, length, capacity>>

Next == (\E i \in Callers: Wait(i) \/ Enter(i) \/ Receive(i) \/ Clear(i) \/ Decide(i))
        \/ (owner = 0 /\ (\A i \in Callers: pc[i] \in {"again", "park", "vacate"})
            /\ UNCHANGED vars)

Goal ==
    /\ Active = (IF owner = 0 THEN {} ELSE {owner})
    /\ reads <= Quota /\ length <= Block /\ length <= capacity /\ ~mismatch
    /\ ("clear" \notin {pc[1], pc[2]} => length = 0 /\ capacity <= Block)
    \* Witness contention, then a second call reusing the retained block.
    /\ (Mode = "reuse" => ~(waited = 2 /\ pc = <<"again", "park">>
                            /\ reads = 1 /\ capacity = Block))
    /\ (Mode = "reverse" => ~(waited = 1 /\ pc = <<"vacate", "again">>
                              /\ reads = 1 /\ result = "EOF"))
    \* A terminal result on the last read still takes priority over quota.
    /\ (Mode = "last" => ~(owner = 0 /\ result = "error" /\ reads = Quota))
===========================================================================
