------------------------------ MODULE Narrow ------------------------------
EXTENDS Active
\* In the gate mutex after dropping this worker's previous registration.
Limit == IF busy = 0 THEN 2 ELSE busy + 1
Try(i) ==
    /\ phase[i] = "check" /\ ~ring
    /\ phase' = [phase EXCEPT ![i] =
          IF i < Limit \/ (i \in pending /\ Fault # "strand") THEN "poll" ELSE "sleep"]
    /\ UNCHANGED <<busy, full, ring, pending>>

\* Publish one registration before taking or looking up a guest.
\* The first one does not increase the quiet prefix of two.
Register(i) ==
    /\ phase[i] = "taken"
    /\ busy' = busy + 1
    /\ phase' = [j \in Workers |->
         IF i = j THEN "work" ELSE
         IF phase[j] = "sleep" /\ busy' > 1 /\
            (Fault = "extra" \/ j = busy' + (IF Fault = "late" THEN 1 ELSE 0))
         THEN "check" ELSE phase[j]]
    /\ full' = (full \/ busy' = N)
    /\ UNCHANGED <<ring, pending>>

Act(i) ==
    \/ Try(i) \/ Back(i) \/ Elapsed(i) \/ Register(i)
    \/ ((Event(i) \/ Exit(i)) /\ UNCHANGED pending)
Change == Stop \/ (\E i \in Workers : Act(i)) \/ (Done /\ UNCHANGED allVars)
Schedule == /\ Start /\ [][Change]_allVars /\ WF_allVars(Stop)
            /\ \A i \in Workers : WF_allVars(Act(i))

Eligible == \A i \in Workers : phase[i] = "sleep" => (i >= Limit /\ ~ring)
Exact == [][(busy' = busy + 1) =>
    (\A i \in Workers : phase[i] = "sleep" => (phase'[i] = "check" <=> i = busy'))]_allVars
NeverDeferred == ~(busy = 1 /\ phase[2] = "sleep")
===========================================================================
