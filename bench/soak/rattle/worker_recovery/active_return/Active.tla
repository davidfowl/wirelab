------------------------------- MODULE Active -------------------------------
EXTENDS Gate
VARIABLE pending
allVars == <<phase, busy, full, ring, pending>>
Start == Init /\ pending = {}

\* A completed guest arms the finite wait. A stale event can return
\* without a guest, but cannot cancel an existing return.
Back(i) ==
    /\ Return(i)
    /\ pending' \in {pending, pending \cup {i}}

Check(i) ==
    /\ phase[i] = "check" /\ ~ring
    /\ phase' = [phase EXCEPT ![i] =
          IF i < busy+2 \/ (i \in pending /\ Fault # "strand")
          THEN "poll" ELSE "sleep"]
    /\ UNCHANGED <<busy, full, ring, pending>>

\* Abstract the guarded decision. Successful cleanup leads to a new
\* gate check. Denial stays in the poll. In either case disarm.
Elapsed(i) ==
    /\ phase[i] = "poll" /\ i \in pending /\ ~ring
    /\ pending' = pending \ {i}
    /\ phase' \in {phase, [phase EXCEPT ![i] = "check"]}
    /\ UNCHANGED <<busy, full, ring>>

Worker(i) ==
    \/ Check(i) \/ Back(i) \/ Elapsed(i)
    \/ ((Event(i) \/ Book(i) \/ Exit(i)) /\ UNCHANGED pending)
Stop == Ring /\ UNCHANGED pending
Move == Stop \/ (\E i \in Workers : Worker(i)) \/ (Done /\ UNCHANGED allVars)
Run == /\ Start /\ [][Move]_allVars /\ WF_allVars(Stop)
       /\ \A i \in Workers : WF_allVars(Worker(i))

Ready == \A i \in pending : phase[i] # "sleep"
AllCleared == Done => pending = {}
=============================================================================
