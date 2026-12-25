------------------------- MODULE IdleSlots -------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS Slots, Clients, Fault
Workers == 1..Slots
VARIABLES phase, mark, taken, released, queued, closes, seen, pos, longer
vars == <<phase, mark, taken, released, queued, closes, seen, pos, longer>>

\* Every slot starts with an idle connection that has waited long enough.
\* Worker 1 has waited longest. Each worker decides only for its own
\* connection, and another worker can run between any two of its steps.
Init == /\ phase = [i \in Workers |-> "waiting"]
        /\ mark = [i \in Workers |-> "waiting"]
        /\ taken = Slots /\ released = 0
        /\ queued = Clients /\ closes = 0
        /\ seen = [i \in Workers |-> 0]
        /\ pos = [i \in Workers |-> 1]
        /\ longer = [i \in Workers |-> 0]

Go(i, from, to) == phase[i] = from /\ phase' = [phase EXCEPT ![i] = to]

\* should_give_up in src/blood/idle.blood, one shared access per step.
Start(i) == /\ Go(i, "waiting", "full")
            /\ seen' = [seen EXCEPT ![i] = released]
            /\ pos' = [pos EXCEPT ![i] = 1]
            /\ longer' = [longer EXCEPT ![i] = 0]
            /\ UNCHANGED <<mark, taken, released, queued, closes>>
Full(i) == /\ Go(i, "full", IF taken = Slots THEN "scan" ELSE "waiting")
           /\ UNCHANGED <<mark, taken, released, queued, closes, seen, pos, longer>>
Ahead(j, i) == mark[j] = "closing" \/ (mark[j] = "waiting" /\ j < i)
Scan(i) == /\ phase[i] = "scan"
           /\ IF pos[i] <= Slots
              THEN /\ longer' = [longer EXCEPT ![i] = @ + (IF Ahead(pos[i], i) THEN 1 ELSE 0)]
                   /\ pos' = [pos EXCEPT ![i] = @ + 1]
                   /\ UNCHANGED phase
              ELSE /\ phase' = [phase EXCEPT ![i] = IF longer[i] = 0 THEN "queue" ELSE "waiting"]
                   /\ UNCHANGED <<pos, longer>>
           /\ UNCHANGED <<mark, taken, released, queued, closes, seen>>
Queue(i) == /\ Go(i, "queue", IF queued > 0 THEN "decide" ELSE "waiting")
            /\ UNCHANGED <<mark, taken, released, queued, closes, seen, pos, longer>>
Decide(i) == LET yes == released = seen[i] \/ Fault = "noRecheck" IN
             /\ Go(i, "decide", IF yes THEN "chosen" ELSE "waiting")
             /\ closes' = closes + (IF yes THEN 1 ELSE 0)
             /\ UNCHANGED <<mark, taken, released, queued, seen, pos, longer>>
Mark(i) == /\ Go(i, "chosen", "leave1")
           /\ mark' = [mark EXCEPT ![i] = IF Fault = "forgetClosing" THEN "none" ELSE "closing"]
           /\ UNCHANGED <<taken, released, queued, closes, seen, pos, longer>>

\* leave_slot. A neighbor that no longer sees the mark must notice either
\* the free slot or the new count.
Order == IF Fault = "freeLast" THEN <<"count", "clear", "free">> ELSE <<"free", "count", "clear">>
Leave(i, n, from, to) ==
    /\ Go(i, from, to)
    /\ taken' = IF Order[n] = "free" THEN taken - 1 ELSE taken
    /\ released' = IF Order[n] = "count" THEN released + 1 ELSE released
    /\ mark' = IF Order[n] = "clear" THEN [mark EXCEPT ![i] = "none"] ELSE mark
    /\ UNCHANGED <<queued, closes, seen, pos, longer>>
Accept(i) == /\ queued > 0 /\ Go(i, "accepting", "take")
             /\ queued' = queued - 1
             /\ UNCHANGED <<mark, taken, released, closes, seen, pos, longer>>
Take(i) == /\ Go(i, "take", "busy") /\ taken' = taken + 1
           /\ UNCHANGED <<mark, released, queued, closes, seen, pos, longer>>

\* A client can send its next request, or leave, while its worker looks.
Request(i) == /\ Go(i, "waiting", "busy")
              /\ mark' = [mark EXCEPT ![i] = "none"]
              /\ UNCHANGED <<taken, released, queued, closes, seen, pos, longer>>
Hangup(i) == /\ Go(i, "waiting", "leave1")
             /\ mark' = [mark EXCEPT ![i] = "none"]
             /\ UNCHANGED <<taken, released, queued, closes, seen, pos, longer>>

Work(i) == \/ Start(i) \/ Full(i) \/ Scan(i) \/ Queue(i) \/ Decide(i) \/ Mark(i)
           \/ Leave(i, 1, "leave1", "leave2") \/ Leave(i, 2, "leave2", "leave3")
           \/ Leave(i, 3, "leave3", "accepting") \/ Accept(i) \/ Take(i)
Next == \/ \E i \in Workers : Work(i) \/ Request(i) \/ Hangup(i)
        \/ (UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ \A i \in Workers : WF_vars(Work(i))

OnePerClient == closes <= Clients
Capacity == taken <= Slots
\* Only a listener full of busy clients may keep a client waiting.
Progress == <>[](queued = 0 \/ \A i \in Workers : phase[i] = "busy")
=====================================================================
