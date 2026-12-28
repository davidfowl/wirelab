---------------------------- MODULE Prefix ----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES remaining, saved, active, contents, spare
vars == <<remaining, saved, active, contents, spare>>

\* Each peer brings one distinct nonempty tag. Assume the existing
\* per-peer lock, two visits each and buffers large enough to reuse.
Peers == 1..2
Workers == 1..2
Init == /\ remaining = [p \in Peers |-> 2]
        /\ saved = [p \in Peers |-> p]
        /\ active = [w \in Workers |-> 0]
        /\ contents = active /\ spare = active

Resume(w,p) ==
   /\ active[w] = 0 /\ saved[p] # 0 /\ remaining[p] > 0
   /\ active' = [active EXCEPT ![w] = p]
   /\ contents' = [contents EXCEPT ![w] = spare[w] + saved[p]]
   /\ spare' = [spare EXCEPT ![w] = 0]
   /\ saved' = [saved EXCEPT ![p] = 0]
   /\ UNCHANGED remaining

Park(w,p) ==
   /\ active[w] = p
   /\ saved' = [saved EXCEPT ![p] = IF Mode = "early" THEN 0 ELSE contents[w]]
   /\ spare' = [spare EXCEPT ![w] = IF Mode = "dirty" THEN contents[w] ELSE 0]
   /\ remaining' = [remaining EXCEPT ![p] = @ - 1]
   /\ active' = [active EXCEPT ![w] = 0]
   /\ contents' = [contents EXCEPT ![w] = 0]

Next == (\E w \in Workers, p \in Peers: Resume(w,p) \/ Park(w,p))
        \/ UNCHANGED vars
Goal == /\ \A w \in Workers: active[w] = contents[w]
        /\ \A p \in Peers:
             saved[p] = IF \E w \in Workers: active[w] = p THEN 0 ELSE p
        /\ (Mode = "witness" => \E p \in Peers: remaining[p] # 0)
=======================================================================
