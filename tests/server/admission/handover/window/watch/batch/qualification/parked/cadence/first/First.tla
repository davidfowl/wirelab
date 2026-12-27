--------------------------- MODULE First ---------------------------
EXTENDS Naturals, Sequences
CONSTANTS Mode, Arrivals, Fault
VARIABLES path, old, close
vars == <<path, old, close>>
\* A and B are the two inline admissions. P ends the only long
\* pause. H is the first arrival's handover check. Other workers
\* cannot acquire the claim, no input arrives and the queue only
\* changes by these admissions in this bounded witness.
Init == /\ path = <<>> /\ old = FALSE /\ close = FALSE
Seen(event) == \E i \in 1..Len(path): path[i] = event
Add(event) == /\ ~Seen(event) /\ path' = Append(path, event)
Accept == /\ Add("A") /\ (Mode # "before" \/ Seen("P"))
          /\ UNCHANGED <<old, close>>
Pause == /\ Add("P") /\ (Mode = "before" \/ Seen("A"))
         /\ old' = Seen("A") /\ UNCHANGED close
Second == /\ Add("B") /\ Seen("A") /\ Seen("P")
          /\ UNCHANGED <<old, close>>
Waiting == ~Seen("B") \/ Arrivals = 3
Hand == /\ Add("H") /\ Seen("A") /\ (Mode = "dispatch" \/ Seen("B"))
        /\ close' = ((old \/ Fault = "early") /\ (Waiting \/ Fault = "empty"))
        /\ UNCHANGED old
Next == Accept \/ Pause \/ Second \/ Hand \/ (Len(path) = 4 /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars
Before(a,b) == \E i,j \in 1..Len(path): i < j /\ path[i] = a /\ path[j] = b
Safe == Seen("H") => (close = (Before("A","P") /\ Before("P","H") /\
                              (Arrivals = 3 \/ ~Before("B","H"))))
Reusable == close = FALSE
=====================================================================
