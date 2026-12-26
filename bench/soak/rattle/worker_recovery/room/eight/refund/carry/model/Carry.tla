------------------------------ MODULE Carry ------------------------------
EXTENDS Naturals
CONSTANT Mode
Workers == 1..2
Capacity == 3
VARIABLES raw, held, next, history, owed, event
vars == <<raw, held, next, history, owed, event>>
Charged == held[1] + held[2]
Init == /\ raw = 2 * Capacity /\ held = <<0,0>> /\ next = <<"idle","idle">>
        /\ history = FALSE /\ owed = {} /\ event = "none"

\* One successful checked_sub per grant. A refusal changes nothing.
Reserve(i) ==
    /\ held[i] = 0 /\ next[i] = "idle"
    /\ \E n \in 1..2 :
         /\ raw >= 2*n /\ raw' = raw - 2*n /\ held' = [held EXCEPT ![i] = n]
    /\ event' = "none" /\ UNCHANGED <<next, history, owed>>

\* One successful update. The winning worker keeps its decision locally.
\* Two units may cover either a full body or a tiny chunked one.
Refund(i) ==
    /\ held[i] > 0
    /\ \E full \in BOOLEAN :
         LET n == held[i]
             free == raw \div 2 + n
             last == free = Capacity
             large == IF Mode = "charge" THEN n = 2 ELSE full
             any == large \/ raw % 2 = 1
             select == CASE Mode = "load" /\ any -> "load"
                         [] OTHER -> IF last /\ (IF Mode = "last" THEN full ELSE any)
                                     THEN "call" ELSE "skip"
         IN /\ full => n = 2
            /\ raw' = 2*free + (IF ~last /\ any THEN 1 ELSE 0)
            /\ held' = [held EXCEPT ![i] = 0]
            /\ next' = [next EXCEPT ![i] = select]
            \* Independent specification from outstanding charges and decoded bodies.
            /\ history' = (Charged > n /\ (history \/ full))
            /\ owed' = IF Charged = n /\ (history \/ full) THEN owed \cup {i} ELSE owed
    /\ event' = "none"

Finish(i) ==
    /\ next[i] # "idle"
    /\ LET call == next[i] = "call" \/ (next[i] = "load" /\ raw \div 2 = Capacity)
       IN event' = IF call THEN
                     IF i \notin owed THEN "extra" ELSE IF Charged > 0 THEN "busy" ELSE "clean"
                   ELSE IF i \in owed THEN "miss" ELSE "none"
    /\ next' = [next EXCEPT ![i] = "idle"] /\ owed' = owed \ {i}
    /\ UNCHANGED <<raw, held, history>>

Step == \E i \in Workers : Reserve(i) \/ Refund(i) \/ Finish(i)
Spec == Init /\ [][Step]_vars /\ (\A i \in Workers : WF_vars(Refund(i)) /\ WF_vars(Finish(i)))
Ledger == raw \div 2 + Charged = Capacity /\ (raw % 2 = 1) = history
Exact == event \notin {"extra", "miss"}
Progress == \A i \in Workers :
    /\ ((held[i] > 0) ~> (held[i] = 0))
    /\ ((i \in owed) ~> (i \notin owed))
IdleAtCall == event # "busy"
AlwaysClean == history ~> (event \in {"clean", "busy"})
==========================================================================
