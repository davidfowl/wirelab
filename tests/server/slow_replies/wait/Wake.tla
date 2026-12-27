------------------------------ MODULE Wake ------------------------------
EXTENDS Naturals, Sequences
CONSTANTS Linger, Fault

\* One connection, a two-part reply and its pipelined successor. Each
\* client read makes room for one part. A writable edge can be delayed,
\* coalesced with the next one or delivered after the space was used.
\* The reply fits the parking budget. No close, eviction or deadline.
Reply == <<"first", "last", "next">>
VARIABLES pc, writable, edge, recorded, offset, wire
vars == <<pc, writable, edge, recorded, offset, wire>>

Init == /\ pc = "send" /\ writable = FALSE /\ edge = FALSE /\ recorded = FALSE
        /\ offset = 0 /\ wire = <<>>

Read == /\ pc # "done" /\ ~writable
        /\ writable' = TRUE /\ edge' = TRUE
        /\ UNCHANGED <<pc, recorded, offset, wire>>

\* room.blood call: the table lock orders Report against Forget and
\* PutBack. A waiting guest leaves its seat. Otherwise remember space.
Report == /\ pc # "done" /\ edge
          /\ edge' = FALSE
          /\ pc' = IF pc = "parked" THEN "queued" ELSE pc
          /\ recorded' = (pc # "parked" /\ Fault # "drop")
          /\ UNCHANGED <<writable, offset, wire>>

\* idle.blood deliver: only a positive send moves the saved offset.
Write == /\ pc \in {"send", "retry"} /\ writable
         /\ wire' = Append(wire, Reply[offset + 1])
         /\ offset' = offset + 1 /\ writable' = FALSE
         /\ pc' = IF offset' = Len(Reply) THEN "done" ELSE "send"
         /\ UNCHANGED <<edge, recorded>>

Blocked == /\ pc = "send" /\ ~writable
           /\ pc' = "forget"
           /\ UNCHANGED <<writable, edge, recorded, offset, wire>>

\* Model both extremes, and allow a different choice after each retry.
AfterRetry == CASE Linger = "none" -> {"return"}
                [] Linger = "once" -> {"linger"}
                [] Linger = "either" -> {"return", "linger"}
Forget == /\ pc = "forget" /\ recorded' = FALSE
          /\ pc' \in (IF Fault = "skip" THEN AfterRetry ELSE {"retry"})
          /\ UNCHANGED <<writable, edge, offset, wire>>

BlockedAgain == /\ pc = "retry" /\ ~writable
                /\ pc' \in AfterRetry
                /\ UNCHANGED <<writable, edge, recorded, offset, wire>>

\* An optional finite local poll is separate from the shared watch.
\* The read may race with expiry, including after expiry before PutBack.
Poll == /\ pc = "linger"
        /\ pc' = IF writable THEN "retry" ELSE "return"
        /\ UNCHANGED <<writable, edge, recorded, offset, wire>>

PutBack == /\ pc = "return"
           /\ pc' = IF recorded THEN "queued" ELSE "parked"
           /\ recorded' = FALSE
           /\ UNCHANGED <<writable, edge, offset, wire>>

Dispatch == /\ pc = "queued" /\ pc' = "send"
            /\ offset' = IF Fault = "rewind" /\ offset > 0 THEN offset - 1 ELSE offset
            /\ UNCHANGED <<writable, edge, recorded, wire>>

Worker == Write \/ Blocked \/ Forget \/ BlockedAgain \/ Poll \/ PutBack \/ Dispatch
Next == Worker \/ Read \/ Report \/ (pc = "done" /\ UNCHANGED vars)
\* A willing reader, an eventual watch report and eventual service of
\* a queued or active worker. No scheduling or wall-clock bound follows.
Spec == Init /\ [][Next]_vars /\ WF_vars(Read) /\ WF_vars(Report) /\ WF_vars(Worker)

NoLostWake == (pc = "parked" /\ writable) => edge
Order == /\ Len(wire) <= Len(Reply)
         /\ wire = SubSeq(Reply, 1, Len(wire))
Progress == <>(pc = "done" /\ wire = Reply)
==========================================================================
