------------------------------- MODULE Gate -------------------------------
EXTENDS Naturals, FiniteSets
CONSTANT N, Hold, Fault
Workers == 0..(N-1)
VARIABLES phase, busy, full, ring
vars == <<phase, busy, full, ring>>

Init == /\ phase = [i \in Workers |-> "check"]
        /\ busy = 0 /\ full = FALSE /\ ring = FALSE

\* The mutex covers deciding to sleep as well as notifying a waiter.
Enter(i) ==
    /\ phase[i] = "check" /\ ~ring
    /\ phase' = [phase EXCEPT ![i] = IF i < busy+2 THEN "poll" ELSE "sleep"]
    /\ UNCHANGED <<busy, full, ring>>

\* A real event, excluding interrupts and the final bell. A polling
\* worker stays eligible even when a colleague finishes in the meantime.
Event(i) ==
    /\ phase[i] = "poll" /\ ~ring
    /\ phase' = [phase EXCEPT ![i] = "taken"]
    /\ UNCHANGED <<busy, full, ring>>

Book(i) ==
    /\ phase[i] = "taken"
    /\ busy' = busy + 1
    /\ phase' = [j \in Workers |->
          IF i = j THEN "work" ELSE
          IF phase[j] = "sleep" /\ j = busy' + (IF Fault = "late" THEN 2 ELSE 1)
          THEN "check" ELSE phase[j]]
    /\ full' = (full \/ busy' = N)
    /\ UNCHANGED ring

\* A held guest passed directly to this worker keeps the same charge.
\* Return here only on the next trip to the poll loop.
Return(i) ==
    /\ phase[i] = "work" /\ (~Hold \/ full \/ ring)
    /\ phase' = [phase EXCEPT ![i] = "check"]
    /\ busy' = IF Fault = "leak" THEN busy ELSE busy - 1
    /\ UNCHANGED <<full, ring>>

Ring ==
    /\ ~ring /\ (~Hold \/ full)
    /\ ring' = TRUE
    /\ phase' = [j \in Workers |->
          IF phase[j] = "sleep" /\ Fault # "mute" THEN "check" ELSE phase[j]]
    /\ UNCHANGED <<busy, full>>

Exit(i) ==
    /\ ring /\ phase[i] \in {"poll", "check"}
    /\ phase' = [phase EXCEPT ![i] = "end"]
    /\ UNCHANGED <<busy, full, ring>>

Done == \A i \in Workers : phase[i] = "end"
Step(i) == Enter(i) \/ Event(i) \/ Book(i) \/ Return(i) \/ Exit(i)
Next == Ring \/ (\E i \in Workers : Step(i)) \/ (Done /\ UNCHANGED vars)
Spec == /\ Init /\ [][Next]_vars /\ WF_vars(Ring)
        /\ \A i \in Workers : WF_vars(Step(i))

Ledger == busy = Cardinality({i \in Workers : phase[i] = "work"})
Enabled == \A i \in Workers : phase[i] = "sleep" => (i >= busy+2 /\ ~ring)
Progress == <>Done /\ (Hold => <>full)
TwoPollers == Cardinality({i \in Workers : phase[i] = "poll"}) <= 2
=============================================================================
